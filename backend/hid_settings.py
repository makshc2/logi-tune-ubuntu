import struct
from itertools import pairwise

from . import hid
from .i18n import t
from .settings import Change, Option, Setting, validate


def dpi_values(device, index):
    data = device.request(index, 1, bytes(3))[1:]
    values = []
    words = iter(int.from_bytes(data[pos : pos + 2], "big") for pos in range(0, len(data) - 1, 2))
    for word in words:
        if not word:
            break
        if word >> 13 == 7:
            step = word & 0x1FFF
            last = next(words, 0)
            if not values or not step or not values[-1] < last <= 65535:
                raise hid.HidError(t("device.hid.error.dpi_range"))
            values.extend(range(values[-1] + step, last + 1, step))
        else:
            values.append(word)
    return values


def mouse_controls(device, features):
    controls = []
    if index := features.get(0x2201):
        values = dpi_values(device, index)
        actual = hid.decode_dpi(device.request(index, 2))
        if len(values) >= 2:
            step = values[1] - values[0]
            if step > 0 and all(b - a == step for a, b in pairwise(values)):
                controls.append(
                    Setting(
                        key="dpi",
                        label=t("device.hid.setting.dpi"),
                        kind="range",
                        value=actual,
                        minimum=values[0],
                        maximum=values[-1],
                        step=step,
                        unit="DPI",
                    )
                )
            else:
                controls.append(
                    Setting(
                        key="dpi",
                        label=t("device.hid.setting.dpi"),
                        kind="choice",
                        value=actual,
                        options=[Option(value=v, label=str(v)) for v in values],
                    )
                )
    if index := features.get(0x2110):
        mode, threshold = device.request(index)[:2]
        controls.append(
            Setting(
                key="ratchet",
                label=t("device.hid.setting.wheel_mode"),
                kind="choice",
                value=mode,
                options=[
                    Option(value=2, label=t("device.hid.scroll.ratchet")),
                    Option(value=1, label=t("device.hid.scroll.free")),
                ],
            )
        )
        controls.append(
            Setting(
                key="threshold",
                label=t("device.hid.setting.threshold"),
                kind="range",
                minimum=1,
                maximum=50,
                value=min(threshold, 50),
            )
        )
    if index := features.get(0x2121):
        caps = device.request(index)[1]
        flags = device.request(index, 1)[0]
        if caps & 8:
            controls.append(
                Setting(
                    key="wheel_reverse",
                    label=t("device.hid.setting.wheel_reverse"),
                    kind="switch",
                    value=int(bool(flags & 4)),
                )
            )
        controls.append(
            Setting(
                key="wheel_high",
                label=t("device.hid.setting.wheel_high"),
                kind="switch",
                value=int(bool(flags & 2)),
            )
        )
    if index := features.get(0x2150):
        controls.append(
            Setting(
                key="thumb_reverse",
                label=t("device.hid.setting.thumb_reverse"),
                kind="switch",
                value=device.request(index, 1)[1] & 1,
            )
        )
    return controls


DELAYS = ("backlight_hands_out", "backlight_hands_in", "backlight_power")


def keyboard_controls(device, features):
    controls = []
    if (index := features.get(0x40A3)) and 0x1815 in features:
        host = device.request(features[0x1815])[3:4]
        controls.append(
            Setting(
                key="fn_swap",
                label=t("device.hid.setting.fn_swap"),
                kind="switch",
                value=device.request(index, 0, host)[1] & 1,
            )
        )
    if index := features.get(0x1982):
        enabled, options, supported, _, level, hands_out, hands_in, power = struct.unpack_from(
            "<BBBHBHHH", device.request(index)
        )
        labels = [Option(value=255, label=t("device.hid.option.off"))]
        if supported & 8:
            labels.append(Option(value=1, label=t("device.hid.option.auto")))
        if supported & 32:
            labels.append(Option(value=3, label=t("device.hid.option.manual")))
        mode = (options >> 3) & 3 if enabled else 255
        if len(labels) > 1 and mode in {item.value for item in labels}:
            controls.append(
                Setting(
                    key="backlight",
                    label=t("device.hid.setting.backlight"),
                    kind="choice",
                    value=mode,
                    options=labels,
                )
            )
        levels = device.request(index, 2)[0]
        if levels > 1 and supported & 32:
            controls.append(
                Setting(
                    key="light_level",
                    label=t("device.hid.setting.light_level"),
                    kind="range",
                    value=level,
                    maximum=levels - 1,
                    disabled=mode != 3,
                )
            )
        controls.extend(
            Setting(
                key=key,
                label=label,
                kind="range",
                value=min(seconds * 5, 600),  # the device counts in 5-second units
                minimum=5,
                maximum=600,
                step=5,
                unit=t("device.hid.unit.seconds"),
                disabled=mode == 255,
            )
            for key, label, seconds in (
                ("backlight_hands_out", t("device.hid.setting.hands_out"), hands_out),
                ("backlight_hands_in", t("device.hid.setting.hands_in"), hands_in),
                ("backlight_power", t("device.hid.setting.power"), power),
            )
        )
    return controls


def apply(device, features, change):
    key, value = change.key, change.value
    if key == "dpi":
        device.request(features[0x2201], 3, struct.pack(">BH", 0, value))
    elif key in {"ratchet", "threshold"}:
        data = (value, 0) if key == "ratchet" else (0, 255 if value == 50 else value)
        device.request(features[0x2110], 1, bytes(data))
    elif key in {"wheel_reverse", "wheel_high", "thumb_reverse"}:
        thumb = key == "thumb_reverse"
        index = features[0x2150 if thumb else 0x2121]
        mode = bytearray(device.request(index, 1)[: 2 if thumb else 1])
        mask = {"wheel_reverse": 4, "wheel_high": 2, "thumb_reverse": 1}[key]
        pos = int(thumb)
        mode[pos] = (mode[pos] & ~mask) | (mask if value else 0)
        device.request(index, 2, bytes(mode))
    elif key == "fn_swap":
        host = device.request(features[0x1815])[3]
        device.request(features[0x40A3], 1, bytes((host, value)))
    elif key in {"backlight", "light_level", *DELAYS}:
        index = features[0x1982]
        enabled, options, _, _, level, hands_out, hands_in, power = struct.unpack_from(
            "<BBBHBHHH", device.request(index)
        )
        if key == "backlight":
            enabled = int(value != 255)
            if enabled:
                options = (options & ~0x18) | (value << 3)
        elif key in DELAYS:
            hands_out, hands_in, power = (
                -(-value // 5) if name == key else old
                for name, old in zip(DELAYS, (hands_out, hands_in, power), strict=True)
            )
        else:
            level = value
        data = struct.pack(
            "<BBBBHHH",
            enabled,
            options,
            255,
            level if (options >> 3) & 3 == 3 else 0,
            hands_out,
            hands_in,
            power,
        )
        device.request(index, 1, data)
    else:
        raise ValueError(t("device.hid.error.unknown_setting"))


def settings(kind: str, change: Change | None):
    build = mouse_controls if kind == "mouse" else keyboard_controls
    with hid._scan_lock:
        for (receiver, slot, serial, expected), (_, features, _) in hid._capabilities.items():
            if hid.MODELS[expected][0] != kind:
                continue
            with hid.open_receiver(receiver) as fd:
                pair = hid.transact(fd, hid.encode_request(255, 0x83B5, bytes([80 + slot])))
                model = int.from_bytes(pair[2:4], "little")
                if pair[4:8].hex().upper() != serial or model != expected:
                    continue
                device = hid.Peripheral(fd, slot)
                try:
                    controls = build(device, features)
                    if change:
                        validate(controls, change)
                        apply(device, features, change)
                        controls = build(device, features)
                except (IndexError, struct.error) as error:
                    raise hid.HidError(t("device.hid.error.incomplete_reply")) from error
                return controls
    raise hid.HidError(t("api.button.bolt_unavailable"))
