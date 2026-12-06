import socket
import threading
from contextlib import contextmanager
from pathlib import Path

import pytest

from backend import dock_hid, dock_protocol, dock_settings, eq_store
from backend import dock_protocol as protocol
from backend.settings import Change, Option, Setting


def frame(text: str) -> bytes:
    return bytes.fromhex(text).ljust(64, b"\0")


@pytest.mark.parametrize(
    ("feature", "wire"),
    [
        (0x0100, "01 11 05 00 00 0d 01 00"),
        (0x0101, "01 11 05 00 00 0d 01 01"),
        (0x0201, "01 11 05 00 00 0d 02 01"),
    ],
)
def test_feature_lookup_matches_capture(feature, wire):
    assert protocol.encode_feature_lookup(feature) == frame(wire)


@pytest.mark.parametrize(
    ("wire", "index"),
    [
        ("01 11 06 00 00 0d 02 00 04", 2),
        ("01 11 06 00 00 0d 03 00 02", 3),
        ("01 11 06 00 00 0d 08 00 03", 8),
    ],
)
def test_feature_index_from_root_reply(wire, index):
    reply = protocol.decode_frame(frame(wire))
    assert protocol.is_reply(reply, protocol.ROOT_INDEX, protocol.FUNCTION_GET)
    assert protocol.decode_feature_index(reply.params) == index


def test_unsupported_feature_is_rejected():
    with pytest.raises(protocol.DockProtocolError):
        protocol.decode_feature_index(bytes((0, 0, 0)))


def test_name_write_matches_capture():
    assert protocol.encode_name_write(3, "Logi Dock Z") == frame(
        "01 11 10 00 03 1d 0b 4c 6f 67 69 20 44 6f 63 6b 20 5a"
    )
    assert protocol.encode_name_write(3, "Logi Dock") == frame(
        "01 11 0e 00 03 1d 09 4c 6f 67 69 20 44 6f 63 6b"
    )


def test_name_read_reply_from_capture():
    reply = protocol.decode_frame(frame("01 11 0e 00 03 0d 30 09 4c 6f 67 69 20 44 6f 63 6b"))
    assert protocol.decode_name(reply.params) == "Logi Dock"


@pytest.mark.parametrize("name", ["", " Dock", "Dock ", "Док", "a\nb", "x" * 32])
def test_invalid_names_are_rejected(name):
    with pytest.raises(protocol.DockProtocolError):
        protocol.encode_name_write(3, name)


@pytest.mark.parametrize(
    ("preset", "bands", "wire"),
    [
        (3, (0, 0, 0, 0, 0), "01 11 09 00 08 1d 03"),
        (8, (-85, 0, 21, 0, 0), "01 11 09 00 08 1d 08 ab 00 15"),
        (5, (106, 0, 0, 0, 0), "01 11 09 00 08 1d 05 6a"),
        (4, (31, 15, 34, -25, -32), "01 11 09 00 08 1d 04 1f 0f 22 e7 e0"),
        (4, (30, 13, 33, -26, 127), "01 11 09 00 08 1d 04 1e 0d 21 e6 7f"),
        (4, (30, 13, 33, -26, -128), "01 11 09 00 08 1d 04 1e 0d 21 e6 80"),
        (4, (30, 13, 33, -26, -31), "01 11 09 00 08 1d 04 1e 0d 21 e6 e1"),
    ],
)
def test_equalizer_writes_match_capture(preset, bands, wire):
    assert protocol.encode_equalizer_write(8, preset, bands) == frame(wire)


def test_preset_bands_are_fixed_by_the_dock_presets():
    assert protocol.encode_equalizer_write(8, 3, (9, 9, 9, 9, 9)) == frame("01 11 09 00 08 1d 03")


@pytest.mark.parametrize(
    ("preset", "bands"),
    [(4, (0, 0, 0, 0, 128)), (4, (0, 0, 0, 0, -129)), (4, (0, 0, 0, 0)), (9, (0, 0, 0, 0, 0))],
)
def test_invalid_equalizer_is_rejected(preset, bands):
    with pytest.raises(protocol.DockProtocolError):
        protocol.encode_equalizer_write(8, preset, bands)


def test_equalizer_read_reply_from_capture():
    reply = protocol.decode_frame(frame("01 11 09 00 08 0d 04 1f 0f 22 e7 e0"))
    assert protocol.decode_equalizer(reply.params) == protocol.Equalizer(4, (31, 15, 34, -25, -32))


def test_serial_and_firmware_replies_from_capture():
    serial = protocol.decode_frame(
        frame("01 11 10 00 02 2d 0c 53 4e 30 30 30 30 30 30 30 30 30 31")
    )
    assert protocol.decode_serial(serial.params) == "SN0000000001"
    firmware = protocol.decode_frame(frame("01 11 09 00 02 1d 01 06 00 1c 01"))
    assert protocol.decode_firmware(firmware.params) == "1.6.28"


def test_notifications_are_not_replies():
    note = protocol.decode_frame(frame("01 11 05 00 0a 00 53 01"))
    assert note.software_id == 0
    assert not protocol.is_reply(note, 10, 0)


@pytest.mark.parametrize(
    "wire", ["02 01 02", "01 12 03 00 00 0d", "01 11 02 00 00", "01 11 09 01 08"]
)
def test_foreign_reports_are_rejected(wire):
    with pytest.raises(protocol.DockProtocolError):
        protocol.decode_frame(frame(wire))


@pytest.mark.parametrize(
    ("wire", "state"),
    [
        ("03 0d 00", (True, True, True)),
        ("03 05 00", (True, True, False)),
        ("03 04 00", (False, True, False)),
        ("03 00 00", (False, False, False)),
    ],
)
def test_telephony_input_from_capture(wire, state):
    assert tuple(protocol.decode_telephony(bytes.fromhex(wire))) == state


@pytest.mark.parametrize(
    ("wire", "event"),
    [
        ("04 02 01 01", "video_short"),
        ("04 02 01 00", "video_long"),
        ("04 02 01 02", "camera_state_request"),
    ],
)
def test_vendor_button_events_from_isolated_presses(wire, event):
    assert protocol.decode_vendor_button(bytes.fromhex(wire)) == event


@pytest.mark.parametrize("wire", ["04 02 01 07", "04 02 02 01"])
def test_unconfirmed_vendor_button_codes_are_rejected(wire):
    with pytest.raises(protocol.DockProtocolError):
        protocol.decode_vendor_button(bytes.fromhex(wire))


class Emulator:
    def __init__(self, serial="SN0000000001"):
        self.serial = serial
        self.name = "Logi Dock"
        self.equalizer = bytes.fromhex("04 1f 0f 22 e7 e0")
        self.writes = []
        self.noise = True
        self.silent = False
        self.honest = True
        self.client, self.device = socket.socketpair(socket.AF_UNIX, socket.SOCK_SEQPACKET)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def reply(self, request, params=b""):
        out = bytes((0, request.index, request.function << 4 | request.software_id)) + params
        self.device.send((bytes((1, 0x11, len(out))) + out).ljust(64, b"\0"))

    def serve(self):
        features = {
            (0x0100).to_bytes(2, "big"): 2,
            (0x0101).to_bytes(2, "big"): 3,
            (0x0201).to_bytes(2, "big"): 8,
            (0x010F).to_bytes(2, "big"): 12,
        }
        while True:
            try:
                data = self.device.recv(256)
            except OSError:
                return
            if not data:
                return
            request = protocol.decode_frame(data)
            if self.silent:
                continue
            if self.noise:
                self.device.send(bytes.fromhex("03 0d 00"))
                self.device.send(frame("01 11 05 00 0a 00 53 01"))
            key = (request.index, request.function)
            if key == (0, 0):
                self.reply(request, bytes((features[request.params[:2]], 0, 3)))
            elif key == (2, 2):
                self.reply(request, bytes((len(self.serial),)) + self.serial.encode())
            elif key == (2, 1):
                self.reply(request, bytes.fromhex("01 06 00 1c 01"))
            elif key == (3, 0):
                raw = self.name.encode()
                self.reply(request, bytes((0x30, len(raw))) + raw)
            elif key == (3, 1):
                self.writes.append(("name", request.params))
                if self.honest:
                    self.name = request.params[1 : 1 + request.params[0]].decode()
                self.reply(request)
            elif key == (8, 0):
                self.reply(request, self.equalizer)
            elif key == (8, 1):
                self.writes.append(("eq", request.params))
                if self.honest:
                    self.equalizer = request.params[:6]
                self.reply(request)
            elif key == (12, 1):
                self.writes.append(("call", request.params))
                self.reply(request)
            else:
                raise AssertionError(key)

    def close(self):
        self.client.close()
        self.device.close()


@pytest.fixture
def dock(monkeypatch):
    emulator = Emulator()

    @contextmanager
    def open_dock(_):
        with dock_hid._hid_lock:
            yield emulator.client.fileno()

    monkeypatch.setattr(dock_hid, "open_dock", open_dock)
    monkeypatch.setattr(dock_hid, "attribute", lambda *_: "SN0000000001")
    monkeypatch.setattr(dock_hid, "REPLY_TIMEOUT", 0.3)
    yield emulator
    emulator.close()


def test_read_info_skips_foreign_reports_and_notifications(dock):
    info = dock_hid.read_info(Path("/sys/usb"))
    assert info == dock_hid.DockInfo(
        "Logi Dock", "SN0000000001", "1.6.28", protocol.Equalizer(4, (31, 15, 34, -25, -32))
    )
    assert not dock.writes


def test_foreign_serial_blocks_every_write(dock, monkeypatch):
    monkeypatch.setattr(dock_hid, "attribute", lambda *_: "OTHER")
    with pytest.raises(dock_hid.DockHidError, match="Серійний"):
        dock_hid.write_name(Path("/sys/usb"), "Desk")
    with pytest.raises(dock_hid.DockHidError, match="Серійний"):
        dock_hid.write_equalizer(Path("/sys/usb"), 3, (0, 0, 0, 0, 0))
    assert not dock.writes


def test_write_name_is_confirmed_by_reading_back(dock):
    assert dock_hid.write_name(Path("/sys/usb"), "Desk") == "Desk"
    assert dock.writes == [("name", b"\x04Desk\0")]


def test_unconfirmed_name_is_an_error(dock):
    dock.honest = False
    with pytest.raises(dock_hid.DockHidError, match="не підтвердив"):
        dock_hid.write_name(Path("/sys/usb"), "Desk")


def test_equalizer_write_is_confirmed_by_reading_back(dock):
    actual = dock_hid.write_equalizer(Path("/sys/usb"), 8, (1, 2, 3, 4, 5))
    assert actual.preset == 8
    assert dock.writes == [("eq", bytes.fromhex("08 ab 00 15 00 00"))]
    actual = dock_hid.write_equalizer(Path("/sys/usb"), 4, (1, 2, 3, -4, -5))
    assert actual == protocol.Equalizer(4, (1, 2, 3, -4, -5))


def test_unconfirmed_equalizer_is_an_error(dock):
    dock.honest = False
    with pytest.raises(dock_hid.DockHidError, match="не підтвердив"):
        dock_hid.write_equalizer(Path("/sys/usb"), 4, (1, 2, 3, 4, 5))


def test_silent_dock_times_out(dock):
    dock.silent = True
    with pytest.raises(dock_hid.DockHidError, match="не відповів"):
        dock_hid.read_info(Path("/sys/usb"))


def test_invalid_input_never_reaches_the_dock(dock):
    with pytest.raises(dock_hid.DockHidError):
        dock_hid.write_name(Path("/sys/usb"), "Док")
    with pytest.raises(dock_hid.DockHidError):
        dock_hid.write_equalizer(Path("/sys/usb"), 4, (0, 0, 0, 0, 200))
    assert not dock.writes


def eq_controls(preset=4, bands=(31, 15, 34, -25, -32)):
    return [
        Setting(
            key="eq_preset",
            label="Еквалайзер",
            kind="choice",
            value=preset,
            options=[Option(value=3, label="Стандартний"), Option(value=4, label="Користувацький")],
        ),
        *(
            Setting(
                key=f"eq_band_{number}",
                label="смуга",
                kind="range",
                value=value,
                minimum=-128,
                maximum=127,
            )
            for number, value in enumerate(bands, 1)
        ),
    ]


def test_band_edit_writes_custom_preset_with_current_bands(monkeypatch):
    written = []
    monkeypatch.setattr(
        dock_hid, "write_equalizer", lambda usb, preset, bands: written.append((preset, bands))
    )
    dock_settings.write_equalizer("usb", eq_controls(3, (0, 0, 0, 0, 0)), "eq_band_5", 40)
    assert written == [(dock_protocol.PRESET_CUSTOM, (0, 0, 0, 0, 40))]


def test_preset_choice_uses_dock_preset_bands(monkeypatch):
    written = []
    monkeypatch.setattr(
        dock_hid, "write_equalizer", lambda usb, preset, bands: written.append((preset, bands))
    )
    dock_settings.write_equalizer("usb", eq_controls(), "eq_preset", 8)
    assert written[0][0] == 8
    with pytest.raises(ValueError):
        dock_settings.write_equalizer("usb", eq_controls(), "eq_preset", 99)


def read_info_with(monkeypatch, preset, bands):
    monkeypatch.setattr(
        dock_hid,
        "read_info",
        lambda _: dock_hid.DockInfo("Dock", "S", "1.6.28", protocol.Equalizer(preset, bands)),
    )
    return dock_settings.equalizer_controls("usb")


def test_equalizer_controls_always_offer_four_presets(monkeypatch):
    music, movie, podcast, custom = (
        protocol.PRESET_MUSIC,
        protocol.PRESET_MOVIE,
        protocol.PRESET_PODCAST,
        protocol.PRESET_CUSTOM,
    )
    controls = read_info_with(monkeypatch, 8, (0,) * 5)
    assert [item.value for item in controls[0].options] == [music, podcast, movie, custom]
    assert [item.key for item in controls[1:]] == [f"eq_band_{n}" for n in range(1, 6)]
    controls = read_info_with(monkeypatch, 3, (0,) * 5)
    assert [item.value for item in controls[0].options] == [music, podcast, movie, custom, 3]
    controls = read_info_with(monkeypatch, 4, protocol.SOFTWARE_PRESET_BANDS[music])
    assert controls[0].value == music
    controls = read_info_with(monkeypatch, 4, protocol.SOFTWARE_PRESET_BANDS[movie])
    assert controls[0].value == movie
    assert read_info_with(monkeypatch, 4, (1, 2, 3, 4, 5))[0].value == custom
    assert read_info_with(monkeypatch, 8, (0,) * 5)[0].value == podcast


def written_to_dock(monkeypatch):
    written = []

    def fake(usb, preset, bands):
        written.append((preset, tuple(bands)))
        return protocol.Equalizer(preset, tuple(bands))

    monkeypatch.setattr(dock_hid, "write_equalizer", fake)
    return written


def test_software_presets_write_custom_with_their_bands(monkeypatch):
    written = written_to_dock(monkeypatch)
    for preset in (protocol.PRESET_MUSIC, protocol.PRESET_MOVIE):
        dock_settings.write_equalizer("usb", eq_controls(8), "eq_preset", preset)
    dock_settings.write_equalizer("usb", eq_controls(3), "eq_preset", 8)
    assert written == [
        (4, protocol.SOFTWARE_PRESET_BANDS[protocol.PRESET_MUSIC]),
        (4, protocol.SOFTWARE_PRESET_BANDS[protocol.PRESET_MOVIE]),
        (8, (31, 15, 34, -25, -32)),
    ]


def test_band_edit_is_saved_as_custom_bands(monkeypatch):
    written = written_to_dock(monkeypatch)
    dock_settings.write_equalizer("usb", eq_controls(3, (0, 0, 0, 0, 0)), "eq_band_5", 40)
    assert written == [(4, (0, 0, 0, 0, 40))]
    assert eq_store.load_custom() == (0, 0, 0, 0, 40)


def test_custom_bands_are_restored_after_switching_presets(monkeypatch):
    written = written_to_dock(monkeypatch)
    eq_store.save_custom((10, 20, 30, 40, 50))
    dock_settings.write_equalizer("usb", eq_controls(8), "eq_preset", 8)
    dock_settings.write_equalizer("usb", eq_controls(8), "eq_preset", 4)
    assert written[-1] == (4, (10, 20, 30, 40, 50))


def test_custom_without_saved_bands_writes_zeros(monkeypatch):
    written = written_to_dock(monkeypatch)
    dock_settings.write_equalizer("usb", eq_controls(8), "eq_preset", 4)
    assert written == [(4, (0, 0, 0, 0, 0))]


def test_leaving_custom_saves_current_bands(monkeypatch):
    written_to_dock(monkeypatch)
    dock_settings.write_equalizer("usb", eq_controls(4, (7,) * 5), "eq_preset", 8)
    assert eq_store.load_custom() == (7,) * 5


def test_unknown_preset_is_rejected(monkeypatch):
    written = written_to_dock(monkeypatch)
    with pytest.raises(ValueError):
        dock_settings.write_equalizer("usb", eq_controls(), "eq_preset", 99)
    assert written == []


def test_save_failure_does_not_cancel_dock_write(monkeypatch):
    written = written_to_dock(monkeypatch)

    def broken(bands):
        raise OSError("disk full")

    monkeypatch.setattr(eq_store, "save_custom", broken)
    dock_settings.write_equalizer("usb", eq_controls(3, (0,) * 5), "eq_band_1", 9)
    dock_settings.write_equalizer("usb", eq_controls(4, (7,) * 5), "eq_preset", 8)
    assert written == [(4, (9, 0, 0, 0, 0)), (8, (7,) * 5)]


def test_unavailable_hid_hides_equalizer_instead_of_breaking_audio(monkeypatch):
    def broken(_):
        raise dock_hid.DockHidError("немає доступу")

    monkeypatch.setattr(dock_hid, "read_info", broken)
    assert dock_settings.equalizer_controls("usb") == []


def test_equalizer_write_reaches_hid_only_after_validation(monkeypatch):
    called = []
    monkeypatch.setattr(dock_settings, "usb_devices", lambda _: ["usb"])
    monkeypatch.setattr(
        dock_settings,
        "snapshot",
        lambda _: ({"info": {"props": {}}}, {}, eq_controls()),
    )
    monkeypatch.setattr(dock_settings, "ensure_pcm", lambda _: 99)
    monkeypatch.setattr(dock_hid, "write_equalizer", lambda *a: called.append(a))
    with pytest.raises(ValueError):
        dock_settings.settings(Change(key="eq_band_1", value=500))
    assert not called
    dock_settings.settings(Change(key="eq_band_1", value=20))
    assert called[0][1:] == (4, (20, 15, 34, -25, -32))


def test_hid_failure_keeps_audio_page_ready(monkeypatch):
    from backend import dock

    def broken(_):
        raise dock_hid.DockHidError("немає доступу")

    monkeypatch.setattr(dock, "usb_devices", lambda _: [Path("/sys/usb")])
    monkeypatch.setattr(dock_hid, "read_info", broken)
    monkeypatch.setattr(dock, "alsa_fields", lambda _: [])
    monkeypatch.setattr(dock, "pipewire_fields", lambda _: [])
    page = dock.read_dock()
    assert page["status"] == "ready"
    assert any(row["label"] == "Керівний інтерфейс" for row in page["fields"])
    assert not any(row["key"] == "dock_name" for row in page["fields"])


def test_hid_fields_expose_name_firmware_serial_and_preset(monkeypatch):
    from backend import dock

    monkeypatch.setattr(
        dock_hid,
        "read_info",
        lambda _: dock_hid.DockInfo("Desk", "S1", "1.6.28", protocol.Equalizer(8, (0,) * 5)),
    )
    rows = {row["label"]: row for row in dock.hid_fields(Path("/sys/usb"))}
    assert rows["Назва дока"]["key"] == "dock_name"
    assert rows["Назва дока"]["value"] == "Desk"
    assert rows["Прошивка"]["value"] == "1.6.28"
    assert rows["Еквалайзер"]["value"] == "Для подкасту"


@pytest.mark.parametrize(
    ("on", "wire"),
    [
        (True, "01 11 06 00 0c 1d 01 02 58"),
        (False, "01 11 06 00 0c 1d 00 00 00"),
    ],
)
def test_call_reminder_frames_match_capture(on, wire):
    assert protocol.encode_call_reminder(12, on) == frame(wire)


def test_call_reminder_is_written_to_the_dock(dock):
    dock_hid.write_call_reminder(Path("/sys/usb"), True)
    dock_hid.write_call_reminder(Path("/sys/usb"), False)
    assert dock.writes == [("call", bytes.fromhex("01 02 58")), ("call", bytes(3))]


def test_call_press_matches_captures():
    press = frame("01 11 04 00 0c 00 00")
    assert protocol.is_call_press(press, 12)
    assert not protocol.is_call_press(press, 10)
    # reply to own request, in-call hang-up (04), foreign notification, Meet camera poll
    for wire in (
        "01 11 04 00 0c 0d 00",
        "01 11 04 00 0c 00 04",
        "01 11 05 00 0a 00 99 01 00",
        "04 02 01 02",
    ):
        assert not protocol.is_call_press(frame(wire), 12)
