import errno
import os
import select
import struct
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from .readings import field

SOFTWARE_ID = 0x06
EVENT_FEATURES = {0x1004, 0x0020, 0x1D4B}
REPORT_LENGTHS = {0x10: 7, 0x11: 20}
MODELS = {
    0xB034: ("mouse", "MX Master 3S"),
    0xB378: ("keyboard", "MX Keys S"),
}
KEYS = {
    0x0A: "Калькулятор",
    0x52: "Середня кнопка",
    0x53: "Назад",
    0x56: "Вперед",
    0x6F: "Блокування екрана",
    0xC3: "Кнопка жестів",
    0xC4: "SmartShift",
    0xC7: "Зменшення яскравості",
    0xC8: "Збільшення яскравості",
    0xE2: "Зменшення підсвічування",
    0xE3: "Збільшення підсвічування",
    0xE4: "Попередня композиція",
    0xE5: "Відтворення / пауза",
    0xE6: "Наступна композиція",
    0xE7: "Вимкнення звуку",
    0xE8: "Тихіше",
    0xE9: "Гучніше",
    0xEA: "Контекстне меню",
    0x103: "Диктування",
    0x108: "Емодзі",
    0x10A: "Знімок екрана",
    0x11C: "Вимкнення мікрофона",
}
FEATURE_NAMES = {
    0x1004: "Батарея",
    0x1814: "Easy-Switch",
    0x1815: "Імена хостів",
    0x1982: "Підсвічування",
    0x1B04: "Програмовані кнопки",
    0x2110: "SmartShift",
    0x2121: "Режим коліщатка",
    0x2150: "Бічне коліщатко",
    0x2201: "Чутливість сенсора",
    0x40A3: "Режим Fn",
    0x4220: "Стан клавіш блокування",
    0x4521: "Вимкнення окремих клавіш",
    0x4531: "Платформа",
    0x4540: "Розкладка клавіатури",
}
BATTERY_STATE = {
    0: "Розряджається",
    1: "Заряджається",
    2: "Майже заряджено",
    3: "Заряджено",
    4: "Повільно заряджається",
    5: "Помилка батареї",
    6: "Температурна помилка",
}


class HidError(Exception):
    pass


class Asleep(HidError):
    pass


class ProtocolError(HidError):
    def __init__(self, family, code):
        self.family = family
        self.code = code
        self.busy = (family, code) in {(0x8F, 7), (0xFF, 8)}
        super().__init__("Пристрій зайнятий." if self.busy else "Пристрій відхилив запит HID++.")


def encode_request(slot, command, params=b"", long=False):
    if len(params) > 16:
        raise ValueError("Завеликий запит HID++.")
    long = long or len(params) > 3
    header = bytes((0x11 if long else 0x10, slot)) + command.to_bytes(2, "big")
    return (header + params).ljust(20 if long else 7, b"\x00")


def parse_reply(packet, request):
    if not packet or len(packet) != REPORT_LENGTHS.get(packet[0]):
        return None
    if packet[1] != request[1]:
        return None
    if packet[2] in (0x8F, 0xFF) and packet[3:5] == request[2:4]:
        if request[1] != 0xFF and packet[2] == 0x8F and packet[5] in {4, 8, 9}:
            raise Asleep(
                "Немає зв’язку з пристроєм. Пробудіть його або виберіть цей хост Easy-Switch."
            )
        raise ProtocolError(packet[2], packet[5])
    if packet[2:4] != request[2:4]:
        return None
    if request[1:4] == b"\xff\x83\xb5" and packet[4] != request[4]:
        return None
    return packet[4:]


def transact(fd, request):
    for attempt in range(2):
        try:
            if os.write(fd, request) != len(request):
                raise HidError("Приймач не прийняв запит HID++.")
            timeout = 0.9 if request[1] == 0xFF else 4.0
            until = time.monotonic() + timeout
            while (wait := until - time.monotonic()) > 0:
                if not select.select([fd], [], [], wait)[0]:
                    break
                packet = os.read(fd, 64)
                if not packet:
                    raise HidError("Приймач від’єднано.")
                payload = parse_reply(packet, request)
                if payload is not None:
                    return payload
            raise Asleep(
                "Пристрій не відповідає. Можливо, він спить або підключений до іншого хоста."
            )
        except ProtocolError as exc:
            if not exc.busy or attempt:
                raise
        except OSError as exc:
            if exc.errno not in (errno.EBUSY, errno.EAGAIN) or attempt:
                raise
        time.sleep(0.07)


@dataclass(frozen=True)
class Receiver:
    node: Path
    sys_device: Path
    port: str


def receivers():
    for raw in Path("/sys/class/hidraw").glob("hidraw*"):
        try:
            hid = (raw / "device").resolve(strict=True)
            interface = hid.parent
            usb = interface.parent
            if (usb / "idVendor").read_text().strip() != "046d":
                continue
            if (usb / "idProduct").read_text().strip() != "c548":
                continue
            if (interface / "bInterfaceNumber").read_text().strip() != "02":
                continue
            yield Receiver(Path("/dev") / raw.name, hid, usb.name)
        except (FileNotFoundError, NotADirectoryError):
            continue


@contextmanager
def open_receiver(receiver, mode=os.O_RDWR):
    fd = os.open(receiver.node, mode | os.O_NONBLOCK | os.O_CLOEXEC)
    try:
        dev = os.fstat(fd).st_rdev
        identity = Path(f"/sys/dev/char/{os.major(dev)}:{os.minor(dev)}/device")
        if identity.resolve(strict=True) != receiver.sys_device:
            raise HidError("Приймач було перепідключено.")
        yield fd
    finally:
        os.close(fd)


@dataclass(frozen=True)
class Peripheral:
    fd: int
    slot: int

    def request(self, index, function=0, params=b""):
        command = (index << 8) | (function << 4) | SOFTWARE_ID
        return transact(self.fd, encode_request(self.slot, command, params, long=True))


def device_features(device):
    index = device.request(0, 0, b"\x00\x01")[0]
    if not index:
        raise HidError("Прошивка не повернула список функцій.")
    count = device.request(index)[0]
    result = {}
    for number in range(1, count + 1):
        descriptor = device.request(index, 1, bytes((number,)))
        feature = int.from_bytes(descriptor[:2], "big")
        if (
            feature in FEATURE_NAMES or feature in EVENT_FEATURES or feature == 0x0005
        ) and not descriptor[2] & 0x60:
            result[feature] = number
    return count + 1, result


def device_name(device, index):
    length = device.request(index)[0]
    name = bytearray()
    while len(name) < length:
        chunk = device.request(index, 1, bytes((len(name),)))
        name.extend(chunk[: length - len(name)])
    return name.decode("utf-8", errors="replace").strip("\0 ")


def control_records(device, index):
    records = {}
    for number in range(device.request(index)[0]):
        descriptor = device.request(index, 1, bytes((number,)))
        if len(descriptor) < 9:
            raise HidError("Неповний опис програмованої кнопки.")
        record = control_record(descriptor)
        records[record.cid] = record
    return records


def programmable_keys(records):
    return [
        KEYS.get(cid, f"Кнопка {cid:04X}")
        for cid, record in records.items()
        if record.flags1 & 0x10
    ]


@dataclass(frozen=True)
class ControlRecord:
    cid: int
    task: int
    flags1: int
    pos: int
    group: int
    gmask: int
    flags2: int

    @property
    def divertable(self):
        return bool(self.flags1 & 0x20)


def control_record(buffer):
    if len(buffer) < 9:
        raise HidError("Неповний опис контролю.")
    return ControlRecord(*struct.unpack("!HHBBBBB", buffer[:9]))


def divert_params(cid, enabled):
    if cid in (0x50, 0x51):
        raise ValueError("Первинні кнопки миші не перехоплюються.")
    return struct.pack("!HBH", cid, 0x03 if enabled else 0x02, 0)


def pressed_controls(previous, payload):
    return [cid for cid in struct.unpack("!HHHH", payload[:8]) if cid and cid not in previous]


def host_fields(device, index):
    info = device.request(index)
    if len(info) < 4:
        raise HidError("Неповні дані Easy-Switch.")
    fields = []
    for host in range(info[2]):
        current = host == info[3]
        label = "Поточний хост" if current else f"Хост {host + 1}"
        key = "current_host" if current else None
        if not info[0] & 1:
            fields.append(field(label, f"№ {host + 1} · Ім’я недоступне", "Easy-Switch", key=key))
            continue
        host_info = device.request(index, 1, bytes((host,)))
        if len(host_info) < 6:
            raise HidError("Неповні дані хоста.")
        name = bytearray()
        if host_info[1]:
            while len(name) < host_info[4]:
                offset = len(name)
                piece = device.request(index, 3, bytes((host, offset)))
                if piece[:2] != bytes((host, offset)) or len(piece) < 3:
                    raise HidError("Неповне ім’я хоста.")
                name.extend(piece[2 : 2 + host_info[4] - offset])
        value = name.decode("utf-8", errors="replace") or ("Спарено" if host_info[1] else "Вільний")
        fields.append(
            field(label, f"№ {host + 1} · {value}" if current else value, "Easy-Switch", key=key)
        )
    return fields


def decode_dpi(data):
    if len(data) < 3:
        raise HidError("Неповне значення DPI.")
    current = int.from_bytes(data[1:3], "big")
    if not current and len(data) < 5:
        raise HidError("Неповне значення DPI.")
    return current or int.from_bytes(data[3:5], "big")


def active_fields(device, features):
    result = []
    if 0x1004 in features:
        battery = device.request(features[0x1004], 1)
        result.extend(
            (
                field(
                    "Батарея",
                    f"{battery[0]} %",
                    "Живлення",
                    key="battery",
                    numeric_value=battery[0],
                ),
                field(
                    "Стан батареї",
                    BATTERY_STATE.get(battery[2], "Невідомий"),
                    "Живлення",
                    key="battery_state",
                    numeric_value=battery[2],
                ),
            )
        )
    if 0x2201 in features:
        result.append(
            field("DPI", decode_dpi(device.request(features[0x2201], 2)), "Сенсор", key="dpi")
        )
    if 0x2110 in features:
        mode, sensitivity = device.request(features[0x2110])[:2]
        result.extend(
            (
                field(
                    "SmartShift",
                    {1: "Вільне обертання", 2: "Тріскачка"}.get(mode, "Невідомий режим"),
                    "Прокручування",
                ),
                field("Поріг SmartShift", sensitivity, "Прокручування"),
            )
        )
    if 0x2121 in features:
        mode = device.request(features[0x2121], 1)[0]
        result.extend(
            (
                field(
                    "Напрямок коліщатка", "Зворотний" if mode & 4 else "Звичайний", "Прокручування"
                ),
                field(
                    "Роздільність коліщатка", "Висока" if mode & 2 else "Низька", "Прокручування"
                ),
            )
        )
    if 0x2150 in features:
        mode = device.request(features[0x2150], 1)[1]
        result.append(
            field(
                "Напрямок бічного коліщатка",
                "Зворотний" if mode & 1 else "Звичайний",
                "Прокручування",
            )
        )
    if 0x1815 in features:
        result.extend(host_fields(device, features[0x1815]))
    return result


def device_status(exc):
    if isinstance(exc, (Asleep, FileNotFoundError)):
        return "offline"
    if isinstance(exc, PermissionError):
        return "denied"
    if getattr(exc, "busy", False) or getattr(exc, "errno", None) in (errno.EBUSY, errno.EAGAIN):
        return "busy"
    return "error"


def device_error(exc):
    if isinstance(exc, PermissionError):
        return "Бракує дозволу на hidraw. Перевірте правило uaccess."
    if isinstance(exc, HidError):
        return str(exc)
    if getattr(exc, "errno", None) in (errno.EBUSY, errno.EAGAIN):
        return "Приймач зайнятий іншою програмою."
    return "Втрачено доступ до приймача Bolt."


_scan_lock = threading.Lock()
_capabilities = {}
_records = {}


def inspect_slot(device, receiver, receiver_id, pair, result):
    model = int.from_bytes(pair[2:4], "little")
    if model not in MODELS:
        return
    kind, name = MODELS[model]
    serial = pair[4:8].hex().upper()
    fields = [
        field("Серійний номер", serial, key="serial"),
        field("Номер приймача", receiver_id, key="receiver_serial"),
        field("Пристрій Bolt", f"USB {receiver.port} · слот {device.slot}"),
    ]
    page = {"name": name, "status": "ready", "unavailable": None, "fields": fields}
    result[kind] = page
    key = (receiver, device.slot, serial, model)
    try:
        if key not in _capabilities:
            from . import button_map

            count, features = device_features(device)
            reported_name = device_name(device, features[0x0005]) if 0x0005 in features else name
            static = [field("Функцій HID++", count, "Можливості прошивки")]
            if 0x1B04 in features:
                records = control_records(device, features[0x1B04])
                keys = programmable_keys(records)
                if keys:
                    static.append(
                        field("Програмовані кнопки", ", ".join(keys), "Можливості прошивки")
                    )
                button_map.sync_diverts(device, serial, features[0x1B04], records)
                _records[key] = records
            static.append(
                field(
                    "Функції пристрою",
                    ", ".join(FEATURE_NAMES[f] for f in features if f in FEATURE_NAMES),
                    "Можливості прошивки",
                )
            )
            _capabilities[key] = reported_name or name, features, static
        page["name"], features, static = _capabilities[key]
        fields.extend(active_fields(device, features))
        fields.extend(static)
        return key
    except (HidError, OSError) as exc:
        page["status"] = device_status(exc)
        page["unavailable"] = device_error(exc)
        _capabilities.pop(key, None)
        _records.pop(key, None)


def read_inputs(subscribe=None, subscribe_buttons=None):
    with _scan_lock:
        result = {}
        errors = []
        seen = set()
        for receiver in receivers():
            try:
                with open_receiver(receiver) as fd:
                    receiver_id = transact(fd, encode_request(0xFF, 0x83FB)).hex().upper()
                    for slot in range(1, 7):
                        query = encode_request(0xFF, 0x83B5, bytes((0x50 + slot,)))
                        try:
                            pair = transact(fd, query)
                        except ProtocolError as exc:
                            if exc.family == 0x8F and exc.code in (2, 8):
                                continue
                            raise
                        if len(pair) >= 8:
                            key = inspect_slot(
                                Peripheral(fd, slot), receiver, receiver_id, pair, result
                            )
                            if key:
                                seen.add(key)
            except (HidError, OSError) as exc:
                errors.append((device_status(exc), device_error(exc)))
        for key in set(_capabilities) - seen:
            del _capabilities[key]
            _records.pop(key, None)
        if subscribe is not None:
            routes = {}
            for (receiver, slot, _, _), (_, features, _) in _capabilities.items():
                routes.setdefault(receiver, set()).update(
                    (slot, features[feature]) for feature in EVENT_FEATURES if feature in features
                )
            subscribe(routes)
        if subscribe_buttons is not None:
            subscribe_buttons(
                {
                    (receiver, slot): (features[0x1B04], serial)
                    for (receiver, slot, serial, _), (_, features, _) in _capabilities.items()
                    if 0x1B04 in features
                }
            )
        for kind, name in MODELS.values():
            if kind not in result:
                status, reason = (
                    errors[0] if errors else ("offline", "Парний пристрій не знайдено.")
                )
                result[kind] = {
                    "name": name,
                    "status": status,
                    "unavailable": reason,
                    "fields": [],
                }
        return result
