import os
import select
import struct
import subprocess
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path

import pytest

from backend import hid

FEATURE = 0x1B04
SERVICE = "logi-tune-ubuntu.service"
REPORT = Path(__file__).resolve().parents[1] / "docs" / "button-remap-spike.md"
WAIT = 20.0
PRESS = bytes.fromhex("1101050000530000000000000000000000000000")
ECHO = bytes.fromhex("1101053600530300000000000000000000000000")
OTHER_FUNCTION = bytes.fromhex("1101051000530000000000000000000000000000")
OTHER_SLOT = bytes.fromhex("1102050000530000000000000000000000000000")
OTHER_INDEX = bytes.fromhex("1101060000530000000000000000000000000000")
SHORT = bytes.fromhex("10010500005300")


def systemctl(action):
    subprocess.run(("systemctl", "--user", action, SERVICE), check=True)


def choose_target(records):
    for cid in (0x53, 0x56):
        if cid in records and records[cid][4] & 0x20:
            return cid
    return None


def press_events(packet, slot, feature_index):
    if len(packet) != 20 or packet[:4] != bytes((0x11, slot, feature_index, 0x00)):
        return []
    return [cid for cid in struct.unpack("!HHHH", packet[4:12]) if cid]


def divert(attempt, byte):
    device, index, cid = attempt
    return device.request(index, 3, struct.pack("!HBH", cid, byte, 0))


def arriving(fd, seconds):
    until = time.monotonic() + seconds
    while (wait := until - time.monotonic()) > 0:
        if not select.select([fd], [], [], wait)[0]:
            break
        packet = os.read(fd, 64)
        if not packet:
            break
        yield packet


@dataclass
class Outcome:
    controls: list = field(default_factory=list)
    unavailable: dict = field(default_factory=dict)
    attempt: tuple = None
    error: str = None
    packets: list = field(default_factory=list)
    seen: bool = False
    cleared: bool = False


def paired(fd, slot):
    try:
        pair = hid.transact(fd, hid.encode_request(0xFF, 0x83B5, bytes((0x50 + slot,))))
    except hid.ProtocolError as exc:
        if exc.family == 0x8F and exc.code in (2, 8):
            return None
        raise
    return pair if len(pair) >= 8 else None


def describe(fd, slot, outcome):
    pair = paired(fd, slot)
    model = int.from_bytes(pair[2:4], "little") if pair else None
    kind = hid.MODELS.get(model, (None,))[0]
    if kind is None:
        return None
    device = hid.Peripheral(fd, slot)
    try:
        index = hid.device_features(device)[1].get(FEATURE)
        records = {}
        if index is not None:
            for number in range(device.request(index)[0]):
                record = device.request(index, 1, bytes((number,)))
                records[int.from_bytes(record[:2], "big")] = record
    except (hid.HidError, OSError) as exc:
        outcome.unavailable[kind] = hid.device_error(exc)
        return None
    outcome.controls += [(kind, cid, record[4]) for cid, record in records.items()]
    cid = choose_target(records)
    if cid is None:
        return None
    outcome.attempt = kind, cid
    return kind, device, index, cid


def probe(announce):
    outcome = Outcome()
    for receiver in hid.receivers():
        with hid.open_receiver(receiver) as fd:
            for slot in range(1, 7):
                found = describe(fd, slot, outcome)
                if found is None:
                    continue
                kind, device, index, cid = found
                attempt = device, index, cid
                with hid.open_receiver(receiver, os.O_RDONLY) as listener:
                    try:
                        divert(attempt, 0x03)
                    except (hid.HidError, OSError) as exc:
                        outcome.error = hid.device_error(exc)
                    else:
                        announce(
                            f"Перехоплено {kind} cid {cid:04X} ({hid.key_labels().get(cid, '?')}). "
                            f"Натисніть кнопку протягом {WAIT:.0f} с."
                        )
                        for packet in arriving(listener, WAIT):
                            outcome.packets.append(packet.hex())
                            if cid in press_events(packet, device.slot, index):
                                outcome.seen = True
                                break
                    finally:
                        try:
                            reply = divert(attempt, 0x02)[:5]
                        except (hid.HidError, OSError):
                            pass
                        else:
                            outcome.cleared = reply == struct.pack("!HBH", cid, 0x02, 0)
                return outcome
    return outcome


def run_spike(service, announce=lambda text: None):
    service("stop")
    try:
        return probe(announce)
    finally:
        service("start")


def report(outcome):
    lines = ["# Спайк перехоплення кнопок HID++ 0x1B04", ""]
    lines += [
        f"- {kind} cid={cid:04X} flags=0x{flags:02X}" for kind, cid, flags in outcome.controls
    ]
    lines += [f"- {kind} недоступний: {reason}" for kind, reason in outcome.unavailable.items()]
    if outcome.attempt:
        lines.append(f"Ціль: {outcome.attempt[0]} cid={outcome.attempt[1]:04X}")
    if outcome.error:
        lines.append(f"Вмикання: {outcome.error}")
    lines += [f"Звіт: {packet}" for packet in outcome.packets]
    lines += ["", f"result: {'confirmed' if outcome.seen else 'refuted'}"]
    if outcome.cleared:
        lines.append("divert-cleared: yes")
    return "\n".join(lines) + "\n"


def verdict(outcome):
    return [
        line for line in report(outcome).splitlines() if line.startswith(("result:", "divert-"))
    ]


def record(cid, flags):
    return struct.pack("!HHBBBBB", cid, cid, flags, 0, 0, 0, 0)


MOUSE = [record(cid, 0x30) for cid in (0x50, 0x51, 0x52, 0x53, 0x56)] + [record(0xC3, 0x00)]
KEYBOARD = [record(cid, 0x30) for cid in (0xE3, 0xE5, 0x103, 0x108, 0x10A, 0x11C)]


class FakeBolt:
    features = (0x1004, 0x1814, 0x1815, 0x2201, 0x1B04)

    def __init__(self, monkeypatch, records=MOUSE, model=0xB034, arriving=(), replies=None):
        self.records, self.model = records, model
        self.arriving, self.replies = list(arriving), replies or {}
        self.journal, self.pending, self.numbers = [], {}, iter(range(7, 99))
        node = hid.Receiver(Path("/dev/hidraw9"), Path("/sys/devices/fake"), "1-1")
        monkeypatch.setattr(hid, "receivers", lambda: iter([node]))
        monkeypatch.setattr(hid, "open_receiver", self.open)
        monkeypatch.setattr(hid.os, "write", self.write)
        monkeypatch.setattr(hid.os, "read", self.read)
        monkeypatch.setattr(hid.select, "select", self.select)

    def service(self, action):
        self.journal.append(action)

    @contextmanager
    def open(self, receiver, mode=os.O_RDWR):
        fd = next(self.numbers)
        self.pending[fd] = list(self.arriving) if mode == os.O_RDONLY else []
        if mode == os.O_RDONLY:
            self.journal.append("listen")
        try:
            yield fd
        finally:
            del self.pending[fd]

    def write(self, fd, request):
        self.pending[fd] += self.answer(request)
        return len(request)

    def answer(self, request):
        slot, index, function = request[1], request[2], request[3] >> 4
        if slot == 0xFF:
            if request[4] != 0x51:
                return [b"\x10\xff\x8f\x83\xb5\x02\x00"]
            pair = (
                b"\x11\xff\x83\xb5\x51\x02" + self.model.to_bytes(2, "little") + b"\xe2\x32\x0d\x5c"
            )
            return [pair + bytes(8)]
        assert slot == 1
        if function == 3:
            key = request[4:9].hex()
            self.journal.append(key)
            if key in self.replies:
                reply = self.replies[key]
                if isinstance(reply, BaseException):
                    raise reply
                return [] if reply is None else [request[:4] + reply.ljust(16, b"\0")]
            return [request]
        payload = self.payload(index, function, request[4:].rstrip(b"\0"))
        return [request[:4] + payload.ljust(16, b"\0")]

    def payload(self, index, function, params):
        if (index, function) == (0, 0):
            return b"\x01"
        if index == 1 and function == 0:
            return bytes((len(self.features),))
        if index == 1 and function == 1:
            return struct.pack("!HB", self.features[params[0] - 1], 0)
        if (index, function) == (5, 0):
            return bytes((len(self.records),))
        assert (index, function) == (5, 1)
        return self.records[params[0] if params else 0]

    def read(self, fd, _size):
        return self.pending[fd].pop(0)

    def select(self, fds, _w, _x, _timeout):
        return [fd for fd in fds if self.pending.get(fd)], [], []


@pytest.mark.parametrize(
    ("records", "expected"),
    [
        ({0x53: record(0x53, 0x30), 0x56: record(0x56, 0x30)}, 0x53),
        ({0x53: record(0x53, 0x10), 0x56: record(0x56, 0x20)}, 0x56),
        ({0x53: record(0x53, 0x10), 0x56: record(0x56, 0x10)}, None),
        ({0x50: record(0x50, 0x30), 0x51: record(0x51, 0x30)}, None),
        ({}, None),
    ],
)
def test_choose_target_requires_bit_0x20(records, expected):
    assert choose_target(records) == expected


def test_press_filter_rejects_fn3_echo():
    assert press_events(ECHO, 1, 5) == []


def test_press_filter_rejects_other_function():
    assert press_events(OTHER_FUNCTION, 1, 5) == []


def test_press_filter_rejects_other_slot():
    assert press_events(OTHER_SLOT, 1, 5) == []


def test_press_filter_rejects_other_index():
    assert press_events(OTHER_INDEX, 1, 5) == []


def test_press_filter_rejects_short_report():
    assert press_events(SHORT, 1, 5) == []


def test_press_filter_accepts_press_list():
    assert press_events(PRESS, 1, 5) == [0x53]
    assert press_events(bytes.fromhex("1101050000560053000000000000000000000000"), 1, 5) == [
        0x56,
        0x53,
    ]
    assert press_events(b"", 1, 5) == []


@pytest.mark.parametrize(
    ("records", "model", "journal"),
    [
        (MOUSE, 0xB034, ["stop", "listen", "0053030000", "0053020000", "start"]),
        (KEYBOARD, 0xB378, ["stop", "start"]),
    ],
)
def test_listener_opens_before_enable(monkeypatch, records, model, journal):
    bolt = FakeBolt(monkeypatch, records, model)
    run_spike(bolt.service)
    assert bolt.journal == journal


def test_disable_runs_when_wait_fails(monkeypatch):
    bolt = FakeBolt(monkeypatch, arriving=[ECHO, OTHER_FUNCTION, OTHER_SLOT, OTHER_INDEX, SHORT])
    outcome = run_spike(bolt.service)
    assert len(outcome.packets) == 5 and not outcome.seen
    assert bolt.journal == ["stop", "listen", "0053030000", "0053020000", "start"]
    assert verdict(outcome) == ["result: refuted", "divert-cleared: yes"]


def test_lost_enable_ack_attempts_disable_before_start(monkeypatch):
    bolt = FakeBolt(monkeypatch, arriving=[PRESS], replies={"0053030000": None})
    outcome = run_spike(bolt.service)
    assert bolt.journal == ["stop", "listen", "0053030000", "0053020000", "start"]
    assert outcome.error and not outcome.seen and not outcome.packets
    assert verdict(outcome) == ["result: refuted", "divert-cleared: yes"]


@pytest.mark.parametrize("reply", [None, bytes.fromhex("0053030000")])
def test_start_runs_when_disable_fails(monkeypatch, reply):
    bolt = FakeBolt(monkeypatch, replies={"0053020000": reply})
    outcome = run_spike(bolt.service)
    assert bolt.journal == ["stop", "listen", "0053030000", "0053020000", "start"]
    assert verdict(outcome) == ["result: refuted"]


def test_start_runs_when_disable_crashes(monkeypatch):
    bolt = FakeBolt(monkeypatch, replies={"0053020000": RuntimeError("приймач перепідключено")})
    with pytest.raises(RuntimeError):
        run_spike(bolt.service)
    assert bolt.journal == ["stop", "listen", "0053030000", "0053020000", "start"]


@pytest.mark.parametrize(
    ("packets", "replies", "expected"),
    [
        ([PRESS], {}, ["result: confirmed", "divert-cleared: yes"]),
        ([ECHO, PRESS], {}, ["result: confirmed", "divert-cleared: yes"]),
        (
            [ECHO, OTHER_FUNCTION, OTHER_SLOT, OTHER_INDEX, SHORT],
            {},
            ["result: refuted", "divert-cleared: yes"],
        ),
        ([], {}, ["result: refuted", "divert-cleared: yes"]),
        ([PRESS], {"0053020000": None}, ["result: confirmed"]),
        ([PRESS], {"0053020000": bytes.fromhex("0053030000")}, ["result: confirmed"]),
    ],
)
def test_report_confirmed_and_cleared_only_with_evidence(monkeypatch, packets, replies, expected):
    bolt = FakeBolt(monkeypatch, arriving=packets, replies=replies)
    assert verdict(run_spike(bolt.service)) == expected


@pytest.mark.live
@pytest.mark.skipif(bool(os.environ.get("CI")), reason="Потрібні пристрої Bolt поточної сесії.")
def test_live_diverted_button_press(capfd):
    def announce(text):
        with capfd.disabled():
            print(text, flush=True)
        subprocess.run(("notify-send", "-t", "20000", "Спайк кнопок Logi Tune", text), check=False)

    outcome = run_spike(systemctl, announce)
    REPORT.write_text(report(outcome), encoding="utf-8")
    lines = REPORT.read_text(encoding="utf-8").splitlines()
    assert {"mouse", "keyboard"} <= {kind for kind, _, _ in outcome.controls}
    assert "result: confirmed" in lines
    assert "divert-cleared: yes" in lines
    active = subprocess.run(
        ("systemctl", "--user", "is-active", SERVICE), capture_output=True, text=True, check=True
    )
    assert active.stdout.strip() == "active"
