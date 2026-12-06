import errno
import fcntl
import os
import struct
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from .i18n import t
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
LABEL_KEYS = {
    USER_BASE: "device.camera.control.brightness",
    USER_BASE + 1: "device.camera.control.contrast",
    USER_BASE + 2: "device.camera.control.saturation",
    USER_BASE + 12: "device.camera.control.auto_white_balance",
    USER_BASE + 19: "device.camera.control.gain",
    USER_BASE + 24: "device.camera.control.power_line",
    USER_BASE + 26: "device.camera.control.white_temperature",
    USER_BASE + 27: "device.camera.control.sharpness",
    USER_BASE + 28: "device.camera.control.backlight_comp",
    CAMERA_BASE + 1: "device.camera.control.exposure_mode",
    CAMERA_BASE + 2: "device.camera.control.exposure_time",
    CAMERA_BASE + 3: "device.camera.control.dynamic_framerate",
    CAMERA_BASE + 8: "device.camera.control.pan",
    CAMERA_BASE + 9: "device.camera.control.tilt",
    CAMERA_BASE + 10: "device.camera.control.focus",
    CAMERA_BASE + 12: "device.camera.control.autofocus",
    CAMERA_BASE + 13: "device.camera.control.zoom",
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
    raise FileNotFoundError(t("device.camera.error.capture_node"))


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
            value = t("device.camera.value.unavailable")
        elif self.menu_label is not None:
            value = self.menu_label
        elif self.kind == 2:
            value = t("device.camera.value.on" if self.value else "device.camera.value.off")
        else:
            value = str(self.value)
        if self.kind not in {2, 3, 9}:
            value += t(
                "device.camera.value.range",
                minimum=self.minimum,
                maximum=self.maximum,
                step=self.step,
            )
        if self.flags & 0x10:
            value += t("device.camera.value.manual_inactive")
        return value


MENU_LABEL_KEYS = {
    "Disabled": "device.camera.menu.disabled",
    "Auto": "device.camera.menu.auto",
    "50 Hz": "device.camera.menu.hz50",
    "60 Hz": "device.camera.menu.hz60",
    "Auto Mode": "device.camera.menu.auto_mode",
    "Manual Mode": "device.camera.menu.manual_mode",
    "Shutter Priority Mode": "device.camera.menu.shutter",
    "Aperture Priority Mode": "device.camera.menu.aperture",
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
    key = MENU_LABEL_KEYS.get(name)
    return t(key) if key else name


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
            raise ValueError(t("device.camera.error.v4l2_reply"))
        last = ident
        if kind not in {1, 2, 3, 9} or flags & (0x01 | 0x40):
            continue
        try:
            _, value = CONTROL.unpack(ioctl(fd, 27, CONTROL.pack(ident, 0)))
        except OSError as error:
            if error.errno not in (errno.EACCES, errno.EINVAL):
                raise
            value = None
        label = (
            t(LABEL_KEYS[ident])
            if ident in LABEL_KEYS
            else name.split(b"\0", 1)[0].decode(errors="replace")
        )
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
            raise ValueError(t("device.camera.error.usb_descriptor"))
        desc = descriptors[offset : offset + size]
        offset += size
        if desc[1] == 4:
            video_control = desc[5:7] == b"\x0e\x01"
        elif video_control and desc[1:3] == b"\x24\x06" and len(desc) >= 22:
            guid = UUID(bytes_le=desc[4:20])
            result.append(t("device.camera.value.unit", n=desc[3], guid=guid))
    return result


def read_camera() -> dict:
    page = {"name": "C920 PRO", "status": "ready", "unavailable": None, "fields": []}
    devices = usb_devices("08e5")
    if not devices:
        page["status"] = "offline"
        page["unavailable"] = t("device.camera.offline")
        return page
    usb = devices[0]
    fields = page["fields"]
    fields.append(field(t("device.field.usb_port"), usb.name))
    try:
        with capture_node(usb) as (fd, path):
            fields.append(
                field(
                    t("device.camera.field.v4l2_name"),
                    attribute(Path("/sys/class/video4linux") / path.name, "name"),
                )
            )
            fields.append(field(t("device.camera.field.capture_node"), path, key="capture_node"))
            values = controls(fd)
            fields.append(
                field(t("device.camera.field.control_count"), len(values), key="control_count")
            )
            fields.extend(
                field(
                    control.name,
                    control.display(),
                    t("device.camera.group.image"),
                    key=f"v4l2_{control.id:08x}",
                    numeric_value=control.value,
                )
                for control in values
            )
        units = extension_units((usb / "descriptors").read_bytes())
        if units:
            fields.append(
                field(
                    t("device.camera.field.extension_units"),
                    "\n".join(units),
                    t("device.camera.group.usb_descriptors"),
                )
            )
    except PermissionError:
        page["status"] = "denied"
        page["unavailable"] = t("device.camera.error.denied")
    except FileNotFoundError:
        page["status"] = "offline"
        page["unavailable"] = t("device.camera.error.node_unavailable")
    except OSError as error:
        page["status"] = "busy" if error.errno == errno.EBUSY else "error"
        page["unavailable"] = (
            t("device.camera.error.busy")
            if error.errno == errno.EBUSY
            else t("device.camera.error.read_failed")
        )
    except ValueError:
        page["status"] = "error"
        page["unavailable"] = t("device.camera.error.bad_reply")
    return page
