import errno
import os
import select
import struct
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from functools import partial
from pathlib import Path

from .i18n import t
from .readings import field

SOFTWARE_ID = 0x06
EVENT_FEATURES = {0x1004, 0x0020, 0x1D4B}
REPORT_LENGTHS = {0x10: 7, 0x11: 20}
MODELS = {
    0xB034: ("mouse", "MX Master 3S"),
    0xB378: ("keyboard", "MX Keys S"),
}


def key_labels():
    return {
        0x0A: t("device.hid.key.calculator"),
        0x52: t("device.hid.key.middle"),
        0x53: t("device.hid.key.back"),
        0x56: t("device.hid.key.forward"),
        0x6F: t("device.hid.key.lock_screen"),
        0xC3: t("device.hid.key.gesture"),
        0xC7: t("device.hid.key.brightness_down"),
        0xC8: t("device.hid.key.brightness_up"),
        0xE2: t("device.hid.key.backlight_down"),
        0xE3: t("device.hid.key.backlight_up"),
        0xE4: t("device.hid.key.previous_track"),
        0xE5: t("device.hid.key.play_pause"),
        0xE6: t("device.hid.key.next_track"),
        0xE7: t("device.hid.key.mute"),
        0xE8: t("device.hid.key.volume_down"),
        0xE9: t("device.hid.key.volume_up"),
        0xEA: t("device.hid.key.context_menu"),
        0x103: t("device.hid.key.dictation"),
        0x108: t("device.hid.key.emoji"),
        0x10A: t("device.hid.key.screenshot"),
        0x11C: t("device.hid.key.mic_mute"),
        0xC4: "SmartShift",
    }


def feature_names():
    return {
        0x1004: t("device.hid.feature.battery"),
        0x1815: t("device.hid.feature.host_names"),
        0x1982: t("device.hid.feature.backlight"),
        0x1B04: t("device.hid.feature.buttons"),
        0x2121: t("device.hid.feature.wheel_mode"),
        0x2150: t("device.hid.feature.thumb_wheel"),
        0x2201: t("device.hid.feature.sensor"),
        0x40A3: t("device.hid.feature.fn_mode"),
        0x4220: t("device.hid.feature.lock_keys"),
        0x4521: t("device.hid.feature.key_disable"),
        0x4531: t("device.hid.feature.platform"),
        0x4540: t("device.hid.feature.layout"),
        0x1814: "Easy-Switch",
        0x2110: "SmartShift",
    }


def battery_states():
    return {
        0: t("device.hid.battery.discharging"),
        1: t("device.hid.battery.charging"),
        2: t("device.hid.battery.almost_full"),
        3: t("device.hid.battery.full"),
        4: t("device.hid.battery.slow_charging"),
        5: t("device.hid.battery.battery_error"),
        6: t("device.hid.battery.temperature_error"),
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
        super().__init__(
            t("device.hid.error.busy") if self.busy else t("device.hid.error.rejected")
        )


def encode_request(slot, command, params=b"", long=False):
    if len(params) > 16:
        raise ValueError(t("device.hid.error.request_too_large"))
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
            raise Asleep(t("device.hid.error.asleep_switch"))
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
                raise HidError(t("device.hid.error.receiver_rejected"))
            timeout = 0.9 if request[1] == 0xFF else 4.0
            until = time.monotonic() + timeout
            while (wait := until - time.monotonic()) > 0:
                if not select.select([fd], [], [], wait)[0]:
                    break
                packet = os.read(fd, 64)
                if not packet:
                    raise HidError(t("device.hid.error.receiver_detached"))
                payload = parse_reply(packet, request)
                if payload is not None:
                    return payload
            raise Asleep(t("device.hid.error.no_reply"))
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
            raise HidError(t("device.hid.error.receiver_replugged"))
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
        raise HidError(t("device.hid.error.no_features"))
    count = device.request(index)[0]
    result = {}
    known = feature_names().keys()
    for number in range(1, count + 1):
        descriptor = device.request(index, 1, bytes((number,)))
        feature = int.from_bytes(descriptor[:2], "big")
        if (feature in known or feature in EVENT_FEATURES or feature == 0x0005) and not descriptor[
            2
        ] & 0x60:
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
            raise HidError(t("device.hid.error.control_incomplete"))
        record = control_record(descriptor)
        records[record.cid] = record
    return records


def programmable_keys(records):
    labels = key_labels()
    return [
        labels.get(cid, t("device.hid.key.fallback", cid=f"{cid:04X}"))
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
        raise HidError(t("device.hid.error.record_incomplete"))
    return ControlRecord(*struct.unpack("!HHBBBBB", buffer[:9]))


def divert_params(cid, enabled):
    if cid in (0x50, 0x51):
        raise ValueError(t("device.hid.error.primary_divert"))
    return struct.pack("!HBH", cid, 0x03 if enabled else 0x02, 0)


def pressed_controls(previous, payload):
    return [cid for cid in struct.unpack("!HHHH", payload[:8]) if cid and cid not in previous]


def host_fields(device, index):
    info = device.request(index)
    if len(info) < 4:
        raise HidError(t("device.hid.error.hosts_incomplete"))
    fields = []
    for host in range(info[2]):
        current = host == info[3]
        label = (
            t("device.hid.host.current") if current else t("device.hid.host.numbered", n=host + 1)
        )
        key = "current_host" if current else None
        if not info[0] & 1:
            fields.append(
                field(
                    label, t("device.hid.host.name_unavailable", n=host + 1), "Easy-Switch", key=key
                )
            )
            continue
        host_info = device.request(index, 1, bytes((host,)))
        if len(host_info) < 6:
            raise HidError(t("device.hid.error.host_incomplete"))
        name = bytearray()
        if host_info[1]:
            while len(name) < host_info[4]:
                offset = len(name)
                piece = device.request(index, 3, bytes((host, offset)))
                if piece[:2] != bytes((host, offset)) or len(piece) < 3:
                    raise HidError(t("device.hid.error.host_name_incomplete"))
                name.extend(piece[2 : 2 + host_info[4] - offset])
        value = name.decode("utf-8", errors="replace") or (
            t("device.hid.host.paired") if host_info[1] else t("device.hid.host.free")
        )
        if current:
            value = t("device.hid.host.current_value", n=host + 1, value=value)
        fields.append(field(label, value, "Easy-Switch", key=key))
    return fields


def decode_dpi(data):
    if len(data) < 3:
        raise HidError(t("device.hid.error.dpi_incomplete"))
    current = int.from_bytes(data[1:3], "big")
    if not current and len(data) < 5:
        raise HidError(t("device.hid.error.dpi_incomplete"))
    return current or int.from_bytes(data[3:5], "big")


def active_fields(device, features):
    result = []
    if 0x1004 in features:
        battery = device.request(features[0x1004], 1)
        result.extend(
            (
                field(
                    t("device.hid.field.battery"),
                    f"{battery[0]} %",
                    t("device.hid.group.power"),
                    key="battery",
                    numeric_value=battery[0],
                ),
                field(
                    t("device.hid.field.battery_state"),
                    battery_states().get(battery[2], t("device.hid.battery.unknown")),
                    t("device.hid.group.power"),
                    key="battery_state",
                    numeric_value=battery[2],
                ),
            )
        )
    if 0x2201 in features:
        result.append(
            field(
                "DPI",
                decode_dpi(device.request(features[0x2201], 2)),
                t("device.hid.group.sensor"),
                key="dpi",
            )
        )
    if 0x2110 in features:
        mode, sensitivity = device.request(features[0x2110])[:2]
        result.extend(
            (
                field(
                    "SmartShift",
                    {1: t("device.hid.scroll.free"), 2: t("device.hid.scroll.ratchet")}.get(
                        mode, t("device.hid.field.smartshift_mode")
                    ),
                    t("device.hid.group.scrolling"),
                ),
                field(
                    t("device.hid.field.smartshift_threshold"),
                    sensitivity,
                    t("device.hid.group.scrolling"),
                ),
            )
        )
    if 0x2121 in features:
        mode = device.request(features[0x2121], 1)[0]
        result.extend(
            (
                field(
                    t("device.hid.field.wheel_direction"),
                    t("device.hid.value.reversed" if mode & 4 else "device.hid.value.normal"),
                    t("device.hid.group.scrolling"),
                ),
                field(
                    t("device.hid.field.wheel_resolution"),
                    t("device.hid.value.high" if mode & 2 else "device.hid.value.low"),
                    t("device.hid.group.scrolling"),
                ),
            )
        )
    if 0x2150 in features:
        mode = device.request(features[0x2150], 1)[1]
        result.append(
            field(
                t("device.hid.field.thumb_direction"),
                t("device.hid.value.reversed" if mode & 1 else "device.hid.value.normal"),
                t("device.hid.group.scrolling"),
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
        return t("device.hid.error.no_permission")
    if isinstance(exc, HidError):
        return str(exc)
    if getattr(exc, "errno", None) in (errno.EBUSY, errno.EAGAIN):
        return t("device.hid.error.receiver_busy")
    return t("device.hid.error.receiver_lost")


_scan_lock = threading.Lock()
_capabilities = {}
_records = {}


def forget_slot(receiver, slot):
    with _scan_lock:
        for key in [k for k in _capabilities if k[0] == receiver and k[1] == slot]:
            del _capabilities[key]
            _records.pop(key, None)


def static_fields(count, records, features):
    group = t("device.hid.group.firmware")
    result = [field(t("device.hid.field.feature_count"), count, group)]
    keys = programmable_keys(records)
    if keys:
        result.append(field(t("device.hid.field.buttons"), ", ".join(keys), group))
    names = feature_names()
    result.append(
        field(
            t("device.hid.field.features"),
            ", ".join(names[f] for f in features if f in names),
            group,
        )
    )
    return result


def inspect_slot(device, receiver, receiver_id, pair, result):
    model = int.from_bytes(pair[2:4], "little")
    if model not in MODELS:
        return
    kind, name = MODELS[model]
    serial = pair[4:8].hex().upper()
    fields = [
        field(t("device.hid.field.serial"), serial, key="serial"),
        field(t("device.hid.field.receiver_serial"), receiver_id, key="receiver_serial"),
        field(
            t("device.hid.field.bolt_device"),
            t("device.hid.value.bolt_slot", port=receiver.port, slot=device.slot),
        ),
    ]
    page = {"name": name, "status": "ready", "unavailable": None, "fields": fields}
    result[kind] = page
    key = (receiver, device.slot, serial, model)
    try:
        if key not in _capabilities:
            from . import button_map

            count, features = device_features(device)
            reported_name = device_name(device, features[0x0005]) if 0x0005 in features else name
            records = {}
            if 0x1B04 in features:
                records = control_records(device, features[0x1B04])
                button_map.sync_diverts(device, serial, features[0x1B04], records)
                _records[key] = records
            static = partial(static_fields, count, records, features)
            _capabilities[key] = reported_name or name, features, static
        else:
            from . import button_map

            index = _capabilities[key][1].get(0x1B04)
            if index is not None:
                button_map.verify_diverts(device, serial, index, _records.get(key, {}))
        page["name"], features, static = _capabilities[key]
        fields.extend(active_fields(device, features))
        fields.extend(static())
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
                    errors[0] if errors else ("offline", t("device.hid.error.pair_missing"))
                )
                result[kind] = {
                    "name": name,
                    "status": status,
                    "unavailable": reason,
                    "fields": [],
                }
        return result
