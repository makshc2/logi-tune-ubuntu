from contextlib import nullcontext

import pytest

from backend import dock_settings, hid, hid_settings
from backend.settings import Change, Option, Setting


class Mouse:
    def __init__(self, fd, slot):
        self.dpi = 1000
        self.wheel = 3
        self.thumb = bytes((1, 0))
        self.writes = []

    def request(self, index, function, params=b""):
        if (index, function) == (13, 1):
            return bytes.fromhex("00 00 c8 e0 32 1f 40") + bytes(9)
        if (index, function) == (13, 2):
            return b"\0" + self.dpi.to_bytes(2, "big") + bytes(13)
        if (index, function) == (13, 3):
            self.dpi = int.from_bytes(params[1:3], "big")
        elif (index, function) == (15, 1):
            return bytes([self.wheel])
        elif (index, function) == (15, 2):
            self.wheel = params[0]
        elif (index, function) == (16, 1):
            return self.thumb
        elif (index, function) == (16, 2):
            self.thumb = params
        else:
            raise AssertionError((index, function))
        self.writes.append((index, function, params))


def test_write_dpi_confirms_pair_and_reads_firmware(monkeypatch):
    device = Mouse(0, 2)
    caps = {("receiver", 2, "E2320D5C", 0xB034): ("MX Master 3S", {0x2201: 13}, [])}
    monkeypatch.setattr(hid, "_capabilities", caps)
    monkeypatch.setattr(hid, "open_receiver", lambda _: nullcontext(99))
    monkeypatch.setattr(hid, "transact", lambda *args: bytes.fromhex("52 02 34 b0 e2 32 0d 5c"))
    monkeypatch.setattr(hid, "Peripheral", lambda fd, slot: device)
    with pytest.raises(ValueError, match="не підтримує"):
        hid_settings.settings("mouse", Change(key="dpi", value=1024))
    assert not device.writes
    controls = hid_settings.settings("mouse", Change(key="dpi", value=1050))
    assert device.writes == [(13, 3, bytes.fromhex("00 04 1a"))]
    assert (controls[0].minimum, controls[0].maximum, controls[0].step, controls[0].value) == (
        200,
        8000,
        50,
        1050,
    )
    monkeypatch.setattr(hid, "transact", lambda *args: bytes.fromhex("52 02 34 b0 ff ff ff ff"))
    with pytest.raises(hid.HidError):
        hid_settings.settings("mouse", Change(key="dpi", value=1000))
    assert len(device.writes) == 1


def test_wheel_changes_preserve_diversion_and_other_flags():
    device = Mouse(0, 2)
    ids = {0x2121: 15, 0x2150: 16}
    hid_settings.apply(device, ids, Change(key="wheel_reverse", value=1))
    assert device.wheel == 7
    hid_settings.apply(device, ids, Change(key="wheel_high", value=0))
    assert device.wheel == 5
    hid_settings.apply(device, ids, Change(key="thumb_reverse", value=1))
    assert device.thumb == bytes((1, 1))


def test_asleep_is_distinct_from_busy():
    req = hid.encode_request(1, 0x0016)
    with pytest.raises(hid.Asleep) as asleep:
        hid.parse_reply(bytes.fromhex("10 01 8f 00 16 04 00"), req)
    assert hid.device_status(asleep.value) == "offline"


def test_keyboard_backlight_preserves_delays():
    import struct

    state = struct.pack("<BBBHBHHH", 1, 13, 61, 3, 2, 5, 1, 14)
    writes = []

    class Keyboard:
        def request(self, index, fn=0, params=b""):
            if fn == 0:
                return state
            writes.append(params)

    hid_settings.apply(Keyboard(), {0x1982: 12}, Change(key="backlight", value=3))
    assert writes == [struct.pack("<BBBBHHH", 1, 29, 255, 2, 5, 1, 14)]


def test_disabled_and_sparse_controls_are_rejected():
    s = Setting(
        key="mode",
        label="Режим",
        kind="choice",
        value=1,
        options=[Option(value=1, label="Ручний"), Option(value=3, label="Автоматичний")],
    )
    with pytest.raises(ValueError):
        s.validate_write(2)
    s.disabled = True
    with pytest.raises(ValueError):
        s.validate_write(1)


def test_dock_volume_requires_soft_mixer(monkeypatch):
    s = Setting(key="volume_sink", label="Гучність", kind="range", value=45, maximum=100)
    monkeypatch.setattr(dock_settings, "usb_devices", lambda _: ["dock"])
    monkeypatch.setattr(dock_settings, "snapshot", lambda _: ({"info": {"props": {}}}, {}, [s]))

    def no_write(*_):
        pytest.fail("Не можна виконувати запис")

    monkeypatch.setattr(dock_settings, "run", no_write)
    with pytest.raises(ValueError, match="захист PCM"):
        dock_settings.settings(Change(key="volume_sink", value=44))
