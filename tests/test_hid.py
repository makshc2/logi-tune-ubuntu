import re

import pytest

from backend import hid, i18n
from backend.notifications import matches_notification

BATTERY_REQUEST = bytes.fromhex("11 02 08 16") + bytes(16)
BATTERY_REPLY = bytes.fromhex("11 02 08 16 5f 08 00") + bytes(13)
DPI_REQUEST = bytes.fromhex("11 02 0d 26") + bytes(16)
DPI_REPLY = bytes.fromhex("11 02 0d 26 00 03 e8 03 e8") + bytes(11)
PAIR_REQUEST = bytes.fromhex("10 ff 83 b5 52 00 00")
PAIR_REPLY = bytes.fromhex("11 ff 83 b5 52 02 34 b0 e2 32 0d 5c") + bytes(8)


def test_bolt_pairing_and_slot():
    assert hid.encode_request(0xFF, 0x83B5, b"\x52") == PAIR_REQUEST
    data = hid.parse_reply(PAIR_REPLY, PAIR_REQUEST)
    assert int.from_bytes(data[2:4], "little") == 0xB034
    assert data[4:8].hex().upper() == "E2320D5C"
    assert hid.parse_reply(PAIR_REPLY, hid.encode_request(0xFF, 0x83B5, b"\x51")) is None


def test_dpi_and_battery_reports():
    assert hid.encode_request(2, 0x0D26, long=True) == DPI_REQUEST
    assert hid.decode_dpi(hid.parse_reply(DPI_REPLY, DPI_REQUEST)) == 1000
    assert hid.decode_dpi(bytes.fromhex("00 00 00 03 20")) == 800
    with pytest.raises(hid.HidError):
        hid.decode_dpi(b"\x00\x03")
    battery = hid.parse_reply(BATTERY_REPLY, BATTERY_REQUEST)
    assert battery[0] == 95
    assert hid.battery_states()[battery[2]] == "Розряджається"


@pytest.mark.parametrize(
    ("state_code", "state_label"),
    [(1, "Заряджається"), (0xFF, "Невідомий")],
)
def test_battery_fields_keep_percentage_and_raw_state(monkeypatch, state_code, state_label):
    reply = bytes.fromhex("11 02 08 16") + bytes((72, 8, state_code)) + bytes(13)

    def transact(fd, request):
        assert fd == 3
        assert request == BATTERY_REQUEST
        return hid.parse_reply(reply, request)

    monkeypatch.setattr(hid, "transact", transact)

    fields = hid.active_fields(hid.Peripheral(3, 2), {0x1004: 8})

    assert fields == [
        {
            "group": "Живлення",
            "key": "battery",
            "label": "Батарея",
            "numeric_value": 72,
            "value": "72 %",
        },
        {
            "group": "Живлення",
            "key": "battery_state",
            "label": "Стан батареї",
            "numeric_value": state_code,
            "value": state_label,
        },
    ]


def test_battery_fields_are_english_with_same_numbers(monkeypatch):
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.reset_cache()
    reply = bytes.fromhex("11 02 08 16") + bytes((72, 8, 1)) + bytes(13)
    monkeypatch.setattr(hid, "transact", lambda fd, request: hid.parse_reply(reply, request))

    fields = hid.active_fields(hid.Peripheral(3, 2), {0x1004: 8})

    assert [(f["key"], f["numeric_value"]) for f in fields] == [
        ("battery", 72),
        ("battery_state", 1),
    ]
    assert fields[1]["value"] == "Charging"
    assert not [f for f in fields for v in f.values() if re.search("[А-Яа-яІіЇїЄє]", str(v))]


@pytest.mark.parametrize(
    "data",
    [
        bytes.fromhex("10 01 08 16 5f 08 00"),
        bytes.fromhex("10 02 08 1b 5f 08 00"),
        bytes.fromhex("10 02 08 00 5f 08 00"),
        BATTERY_REPLY[:-1],
        b"",
    ],
)
def test_skip_foreign_or_incomplete_reports(data):
    assert hid.parse_reply(data, BATTERY_REQUEST) is None


def test_passive_events_require_discovered_slot_and_index():
    event = bytes.fromhex("10 02 08 00 5f 08 00")
    assert matches_notification(event, {(2, 8)})
    assert not matches_notification(event, {(1, 8)})
    assert not matches_notification(event, {(2, 5)})
    assert not matches_notification(BATTERY_REPLY, {(2, 8)})


def test_busy_retries_only_the_same_read(monkeypatch):
    replies = iter((bytes.fromhex("10 02 ff 08 16 08 00"), BATTERY_REPLY))
    sent = []

    def write(_fd, packet):
        sent.append(packet)
        return len(packet)

    monkeypatch.setattr(hid.os, "write", write)
    monkeypatch.setattr(hid.os, "read", lambda *_: next(replies))
    monkeypatch.setattr(hid.select, "select", lambda *args: ([3], [], []))
    monkeypatch.setattr(hid.time, "sleep", lambda _: None)
    assert hid.transact(3, BATTERY_REQUEST) == BATTERY_REPLY[4:]
    assert sent == [BATTERY_REQUEST, BATTERY_REQUEST]


def test_control_record_and_divert_params():
    record = hid.control_record(bytes.fromhex("005300533000000000"))
    assert (record.cid, record.task, record.flags1) == (0x53, 0x53, 0x30) and record.divertable
    assert not hid.control_record(bytes.fromhex("005300531000000000")).divertable
    with pytest.raises(hid.HidError):
        hid.control_record(bytes.fromhex("0053005330"))
    assert hid.divert_params(0x53, True) == bytes.fromhex("0053030000")
    assert hid.divert_params(0x53, False) == bytes.fromhex("0053020000")
    for cid in (0x50, 0x51):
        for enabled in (True, False):
            with pytest.raises(ValueError):
                hid.divert_params(cid, enabled)
    assert 0x1B04 not in hid.EVENT_FEATURES


def test_pressed_controls_reports_new_edges():
    payload = bytes.fromhex("0053005600000000")
    assert hid.pressed_controls({0x53}, payload) == [0x56]
    assert hid.pressed_controls(set(), payload) == [0x53, 0x56]
    assert hid.pressed_controls({0x53, 0x56}, payload) == []
    assert hid.pressed_controls(set(), bytes(8)) == []
