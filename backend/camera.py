import errno
import fcntl
import os
import struct
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .readings import field
from .usb import attribute, nodes_for, usb_devices

CAPABILITY = struct.Struct("=16s32s32s6I")
QUERY_CONTROL = struct.Struct("=II32s4i3I")
CONTROL = struct.Struct("=Ii")
QUERY_MENU = struct.Struct("=II32sI")
VIDEO_CAPTURE = 0x00000001
DEVICE_CAPS = 0x80000000
NEXT_CTRL = 0x80000000
USER_BASE = 0x00980900
CAMERA_BASE = 0x009A0900
LABELS = {
    USER_BASE: "Яскравість",
    USER_BASE + 1: "Контрастність",
    USER_BASE + 2: "Насиченість",
    USER_BASE + 12: "Автоматичний баланс білого",
    USER_BASE + 19: "Підсилення",
    USER_BASE + 24: "Частота електромережі",
    USER_BASE + 26: "Температура білого",
    USER_BASE + 27: "Різкість",
    USER_BASE + 28: "Компенсація контрового світла",
    CAMERA_BASE + 1: "Режим експозиції",
    CAMERA_BASE + 2: "Час експозиції",
    CAMERA_BASE + 3: "Змінна частота кадрів",
    CAMERA_BASE + 8: "Поворот",
    CAMERA_BASE + 9: "Нахил",
    CAMERA_BASE + 10: "Фокус",
    CAMERA_BASE + 12: "Автофокус",
    CAMERA_BASE + 13: "Масштаб",
}


def ioctl(fd: int, number: int, data: bytes, read_only: bool = False) -> bytes:
    request = ((2 if read_only else 3) << 30) | (len(data) << 16) | (ord("V") << 8) | number
    buffer = bytearray(data)
    fcntl.ioctl(fd, request, buffer, True)
    return bytes(buffer)


@contextmanager
def capture_node(usb: Path, mode=os.O_RDONLY):
    for node in nodes_for("video4linux", usb):
        path = Path("/dev") / node.name
        try:
            fd = os.open(path, mode | os.O_NONBLOCK | os.O_CLOEXEC)
        except FileNotFoundError:
            continue
        try:
            device = os.fstat(fd).st_rdev
            actual = Path(f"/sys/dev/char/{os.major(device)}:{os.minor(device)}").resolve()
            if (
                not actual.is_relative_to(usb)
                or attribute(usb, "idProduct") != "08e5"
                or attribute(usb, "idVendor") != "046d"
            ):
                continue
            cap = CAPABILITY.unpack(ioctl(fd, 0, bytes(CAPABILITY.size), read_only=True))
            caps = cap[5] if cap[4] & DEVICE_CAPS else cap[4]
            if caps & VIDEO_CAPTURE:
                yield fd, path
                return
        finally:
            os.close(fd)
    raise FileNotFoundError("Вузол захоплення C920 недоступний.")


@dataclass(frozen=True)
class Control:
    id: int
    name: str
    kind: int
    value: int | None
    minimum: int
    maximum: int
    step: int
    flags: int
    menu_label: str | None
    default: int | None = None

    def display(self) -> str:
        if self.value is None:
            value = "Значення недоступне"
        elif self.menu_label is not None:
            value = self.menu_label
        elif self.kind == 2:
            value = "Увімкнено" if self.value else "Вимкнено"
        else:
            value = str(self.value)
        if self.kind not in {2, 3, 9}:
            value += f" ({self.minimum}…{self.maximum}, крок {self.step})"
        if self.flags & 0x10:
            value += " · ручне керування неактивне"
        return value


MENU_LABELS = {
    "Disabled": "Вимкнено",
    "Auto": "Автоматично",
    "50 Hz": "50 Гц",
    "60 Hz": "60 Гц",
    "Auto Mode": "Автоматична",
    "Manual Mode": "Ручна",
    "Shutter Priority Mode": "Пріоритет витримки",
    "Aperture Priority Mode": "Пріоритет діафрагми",
}


def menu_value(fd: int, ident: int, index: int, kind: int) -> str | None:
    query = QUERY_MENU.pack(ident, index, b"", 0)
    try:
        _, _, raw, _ = QUERY_MENU.unpack(ioctl(fd, 37, query))
    except OSError as error:
        if error.errno == errno.EINVAL:
            return None
        raise
    if kind == 9:
        return str(struct.unpack_from("=q", raw)[0])
    name = raw.split(b"\0", 1)[0].decode(errors="replace")
    return MENU_LABELS.get(name, name)


def controls(fd: int) -> list[Control]:
    result = []
    last = 0
    while True:
        query = QUERY_CONTROL.pack(last | NEXT_CTRL, 0, b"", 0, 0, 0, 0, 0, 0, 0)
        try:
            entry = QUERY_CONTROL.unpack(ioctl(fd, 36, query))
        except OSError as error:
            if error.errno == errno.EINVAL:
                break
            raise
        ident, kind, name, minimum, maximum, step, default, flags, _, _ = entry
        if ident <= last:
            raise ValueError("Некоректна відповідь V4L2.")
        last = ident
        if kind not in {1, 2, 3, 9} or flags & (0x01 | 0x40):
            continue
        try:
            _, value = CONTROL.unpack(ioctl(fd, 27, CONTROL.pack(ident, 0)))
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EINVAL):
                raise
            value = None
        label = LABELS.get(ident, name.split(b"\0", 1)[0].decode(errors="replace"))
        menu = menu_value(fd, ident, value, kind) if kind in {3, 9} and value is not None else None
        result.append(
            Control(ident, label, kind, value, minimum, maximum, step, flags, menu, default)
        )
    return result


def extension_units(descriptors: bytes) -> list[str]:
    offset = 0
    video_control = False
    result = []
    while offset < len(descriptors):
        size = descriptors[offset]
        if size < 2 or offset + size > len(descriptors):
            raise ValueError("Пошкоджено дескриптор USB.")
        desc = descriptors[offset : offset + size]
        offset += size
        if desc[1] == 4:
            video_control = desc[5:7] == b"\x0e\x01"
        elif video_control and desc[1:3] == b"\x24\x06" and len(desc) >= 22:
            guid = UUID(bytes_le=desc[4:20])
            result.append(f"№ {desc[3]} · {guid}")
    return result


def read_camera() -> dict:
    page = {"name": "C920 PRO", "status": "ready", "unavailable": None, "fields": []}
    devices = usb_devices("08e5")
    if not devices:
        page["status"] = "offline"
        page["unavailable"] = "Вебкамеру від’єднано."
        return page
    usb = devices[0]
    fields = page["fields"]
    fields.append(field("USB-порт", usb.name))
    try:
        with capture_node(usb) as (fd, path):
            fields.append(
                field("Назва V4L2", attribute(Path("/sys/class/video4linux") / path.name, "name"))
            )
            fields.append(field("Вузол захоплення", path, key="capture_node"))
            values = controls(fd)
            fields.append(field("Контроли V4L2", len(values), key="control_count"))
            fields.extend(
                field(
                    control.name,
                    control.display(),
                    "Зображення",
                    key=f"v4l2_{control.id:08x}",
                    numeric_value=control.value,
                )
                for control in values
            )
        units = extension_units((usb / "descriptors").read_bytes())
        if units:
            fields.append(field("Модулі розширення UVC", "\n".join(units), "Дескриптори USB"))
    except PermissionError:
        page["status"] = "denied"
        page["unavailable"] = "Немає доступу до вебкамери. Перевірте права uaccess."
    except FileNotFoundError:
        page["status"] = "offline"
        page["unavailable"] = "Вузол захоплення вебкамери недоступний."
    except OSError as error:
        page["status"] = "busy" if error.errno == errno.EBUSY else "error"
        page["unavailable"] = (
            "Камеру займає інша програма."
            if error.errno == errno.EBUSY
            else "Не вдалося прочитати вебкамеру."
        )
    except ValueError:
        page["status"] = "error"
        page["unavailable"] = "Некоректна відповідь вебкамери."
    return page
