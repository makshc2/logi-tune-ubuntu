import asyncio
import errno
import fcntl
import json
import os
import struct
import threading
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import app as service
from backend import button_actions, button_map, hid
from backend.app import DeviceId
from backend.notifications import BoltNotifications

SERIAL = "E2320D5C"
RECEIVER = hid.Receiver(Path("/dev/hidraw9"), Path("/sys/devices/fake"), "1-1")
KEY = (RECEIVER, 2, SERIAL, 0xB034)
INDEX = 9
CHORD = {"kind": "keys", "codes": [29, 30]}
PAUSE = {"kind": "media", "code": 164}
REAL_ENSURE = button_actions.ensure_keyboard


def record(cid, flags):
    return struct.pack("!HHBBBBB", cid, cid, flags, 0, 0, 0, 0)


def parsed(raw):
    return {hid.control_record(item).cid: hid.control_record(item) for item in raw}


def stored():
    path = Path(os.environ["XDG_STATE_HOME"]) / "logi-tune-ubuntu" / "button-map.json"
    return json.loads(path.read_text()) if path.exists() else {}


def control(body, cid):
    return next(item for item in body["controls"] if item["cid"] == cid)


async def ready():
    return None


def call(method, path, body=None, panel=True):
    payload = b"" if body is None else json.dumps(body).encode()
    headers = [(b"host", b"127.0.0.1"), (b"content-length", str(len(payload)).encode())]
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    if panel:
        headers.append((b"x-logi-request", b"1"))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 40000),
        "server": ("127.0.0.1", 80),
    }
    answer = {}

    async def run():
        async def receive():
            return {"type": "http.request", "body": payload, "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                answer["status"] = message["status"]
            else:
                answer["body"] = answer.get("body", b"") + message.get("body", b"")

        await service.app(scope, receive, send)

    asyncio.run(run())
    return answer["status"], json.loads(answer.get("body", b"null"))


async def wait_until(condition, seconds=5):
    async def poll():
        while not await asyncio.to_thread(condition):
            await asyncio.sleep(0.01)

    await asyncio.wait_for(poll(), seconds)


async def idle():
    await asyncio.sleep(3600)


class FakeMouse:
    def __init__(self, raw=()):
        self.raw = list(raw)
        self.sent = []
        self.disk = []
        self.silent = set()
        self.dropped = set()  # cids the device has forgotten the divert of (sleep, power cycle)

    @contextmanager
    def open(self, receiver, mode=os.O_RDWR):
        yield 7

    def transact(self, fd, request):
        if request[1] == 0xFF:
            return bytes((request[4], 2)) + bytes.fromhex("34b0") + bytes.fromhex(SERIAL)
        assert (request[1], request[2]) == (2, INDEX)
        function, params = request[3] >> 4, request[4:].rstrip(b"\0")
        if function == 3:
            key = request[4:9].hex()
            self.sent.append(key)
            self.disk.append(stored())
            if key in self.silent:
                raise hid.Asleep("Пристрій не відповідає.")
            return request[4:]
        if function == 0:
            return bytes((len(self.raw),))
        if function == 2:
            cid = request[4:6].hex()
            return bytes.fromhex(cid) + bytes((0 if cid in self.dropped else 1, 0, 0))
        assert function == 1
        return self.raw[params[0] if params else 0]


@pytest.fixture(autouse=True)
def panel_state(monkeypatch):
    probes = {
        device: SimpleNamespace(start_if_due=lambda: asyncio.ensure_future(ready()))
        for device in DeviceId
    }
    monkeypatch.setattr(service.app.state, "probes", probes, raising=False)
    monkeypatch.setattr(button_actions, "ensure_keyboard", lambda: None)
    monkeypatch.setattr(button_actions, "_fd", None)
    monkeypatch.setattr(button_actions, "_injection", "ready")
    monkeypatch.setattr(button_actions, "_finished", False)


@pytest.fixture
def mouse(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    raw = [record(0x50, 0x01), record(0x53, 0x31), record(0x56, 0x31)]
    fake = FakeMouse(raw)
    monkeypatch.setattr(hid, "_capabilities", {KEY: ("MX Master 3S", {0x1B04: INDEX}, [])})
    monkeypatch.setattr(hid, "_records", {KEY: parsed(raw)})
    monkeypatch.setattr(hid, "open_receiver", fake.open)
    monkeypatch.setattr(hid, "transact", fake.transact)
    return fake


def seed(maps):
    path = Path(os.environ["XDG_STATE_HOME"]) / "logi-tune-ubuntu" / "button-map.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(maps))
    return maps


def test_asgi_reset_default_after_ack(mouse):
    original = seed({SERIAL: {"0053": CHORD, "0056": PAUSE}})
    body = {"cid": "0053", "action": {"kind": "default"}}
    status, page = call("PUT", "/api/mouse/buttons", body)
    assert status == 200 and page["unavailable"] is None and page["serial"] == SERIAL
    assert mouse.sent == ["0053020000"]
    assert mouse.disk == [original]
    assert control(page, "0053")["action"] == {"kind": "default"}
    assert control(page, "0053")["label"] == "Назад"
    assert control(page, "0056")["action"] == PAUSE
    assert [item["cid"] for item in page["controls"]] == ["0053", "0056"]
    assert stored() == {SERIAL: {"0056": PAUSE}}
    assert page["warning"] == "Solaar або logid скидають перехоплення кнопок, якщо їх запущено."
    assert page["injection"] == "ready"
    status, page = call("GET", "/api/mouse/buttons", panel=False)
    assert status == 200 and control(page, "0053")["action"] == {"kind": "default"}


def test_asgi_reset_default_failure_keeps_map(mouse):
    original = seed({SERIAL: {"0053": CHORD, "0056": PAUSE}})
    mouse.silent = {"0053020000"}
    body = {"cid": "0053", "action": {"kind": "default"}}
    status, page = call("PUT", "/api/mouse/buttons", body)
    assert status == 200 and page["unavailable"]
    assert mouse.sent == ["0053020000"]
    assert control(page, "0053")["action"] == CHORD
    assert stored() == original
    status, page = call("GET", "/api/mouse/buttons", panel=False)
    assert control(page, "0053")["action"] == CHORD


def test_asgi_hid_failure_keeps_map(mouse):
    mouse.silent = {"0053030000"}
    status, page = call("PUT", "/api/mouse/buttons", {"cid": "0053", "action": CHORD})
    assert status == 200 and page["unavailable"] and page["serial"] == SERIAL
    assert control(page, "0053")["action"] == {"kind": "default"}
    hid._capabilities.clear()
    status, page = call("PUT", "/api/mouse/buttons", {"cid": "0053", "action": CHORD})
    assert status == 200 and page["unavailable"] and page["serial"] is None
    assert page["controls"] == [] and stored() == {}


def test_asgi_unknown_cid_is_400(mouse):
    for cid in ("00E5", "0050", "00e5"):
        body = {"cid": cid, "action": CHORD}
        assert call("PUT", "/api/mouse/buttons", body)[0] == 400, body
    assert mouse.sent == [] and stored() == {}


def test_asgi_invalid_body_is_400(mouse):
    chord = {"kind": "keys", "codes": [29, 30]}
    invalid = [
        {"cid": "0053", "action": chord, "note": "x"},
        {"cid": "0053", "action": {**chord, "note": "x"}},
        {"cid": "0053", "action": {"kind": "keys", "codes": [29, 29]}},
        {"cid": "0053", "action": {"kind": "keys", "codes": [1, 2, 3, 4, 5]}},
        {"cid": "0053", "action": {"kind": "keys", "codes": []}},
        {"cid": "0053", "action": {"kind": "keys", "codes": [0]}},
        {"cid": "0053", "action": {"kind": "keys", "codes": [768]}},
        {"cid": "0053", "action": {"kind": "media", "code": 30}},
        {"cid": "0053", "action": {"kind": "command", "argv": ["bin/true"]}},
        {
            "cid": "0053",
            "action": {"kind": "command", "argv": ["/bin/true", *[f"a{n}" for n in range(8)]]},
        },
        {"cid": "0053", "action": {"kind": "command", "argv": ["/bin/true", "a\0b"]}},
        {"cid": "0053", "action": {"kind": "desktop", "id": "../firefox.desktop"}},
        {"cid": "0053", "action": {"kind": "desktop", "id": ".firefox"}},
        {"cid": "0053", "action": {"kind": "desktop", "id": "bad id"}},
        {"cid": "0053", "action": {"kind": "default", "codes": [29]}},
        {"cid": "0053"},
    ]
    for body in invalid:
        assert call("PUT", "/api/mouse/buttons", body)[0] == 400, body
    assert mouse.sent == [] and stored() == {}
    assert call("PUT", "/api/mouse", {"key": "dpi"})[0] == 422
    assert (
        call("PUT", "/api/mouse/buttons", {"cid": "0053", "action": chord}, panel=False)[0] == 403
    )
    assert call("GET", "/api/dock/buttons")[0] == 404
    assert call("PUT", "/api/camera/buttons", {"cid": "0053", "action": chord})[0] == 404
    assert stored() == {}


def test_asgi_injection_denied_when_create_ioctl_fails(mouse, monkeypatch):
    real = os.open, os.close, fcntl.ioctl
    attempts = iter((OSError(errno.EPERM, "UI_DEV_CREATE"), None))
    calls = []

    def open_node(path, *args, **kwargs):
        return 99 if path == button_actions.UINPUT else real[0](path, *args, **kwargs)

    def close_node(fd):
        if fd != 99:
            real[1](fd)

    def ioctl(fd, request, *args):
        if fd != 99:
            return real[2](fd, request, *args)
        calls.append((request, args[0] if args else 0))
        if request == button_actions.UI_DEV_CREATE and (error := next(attempts, None)):
            raise error

    monkeypatch.setattr(button_actions, "ensure_keyboard", REAL_ENSURE)
    monkeypatch.setattr(os, "open", open_node)
    monkeypatch.setattr(os, "close", close_node)
    monkeypatch.setattr(fcntl, "ioctl", ioctl)
    status, page = call("PUT", "/api/mouse/buttons", {"cid": "0053", "action": CHORD})
    assert status == 200 and page["injection"] == "denied"
    assert stored() == {SERIAL: {"0053": CHORD}}
    kinds = [request for request, _ in calls]
    assert calls[:2] == [(button_actions.UI_SET_EVBIT, 0), (button_actions.UI_SET_EVBIT, 1)]
    assert calls[2 : 2 + 767] == [(button_actions.UI_SET_KEYBIT, code) for code in range(1, 768)]
    setup = struct.pack("<HHHH80sI", 6, 0, 0, 1, b"Logi Tune buttons", 0)
    assert calls[769:] == [(button_actions.UI_DEV_SETUP, setup), (button_actions.UI_DEV_CREATE, 0)]
    status, page = call("GET", "/api/mouse/buttons", panel=False)
    assert status == 200 and page["injection"] == "ready"
    assert kinds[-2:] == [button_actions.UI_DEV_SETUP, button_actions.UI_DEV_CREATE]
    assert stored() == {SERIAL: {"0053": CHORD}}


def test_sync_enable_disable_and_absent(mouse):
    seed({SERIAL: {"0053": CHORD, "00E5": PAUSE}, "OTHER": {"0056": CHORD}})
    raw = [record(cid, 0x31) for cid in (0x50, 0x51, 0x53, 0x56)]
    button_map.sync_diverts(hid.Peripheral(7, 2), SERIAL, INDEX, parsed(raw))
    assert mouse.sent == ["0053030000", "0056020000"]


def test_sync_once_while_key_cached(mouse, monkeypatch):
    seed({SERIAL: {"0053": CHORD}})
    hid._capabilities.clear()
    hid._records.clear()
    monkeypatch.setattr(hid, "device_features", lambda device: (2, {0x1B04: INDEX}))
    monkeypatch.setattr(hid, "active_fields", lambda device, features: [])
    device = hid.Peripheral(7, 2)
    pair = bytes.fromhex("520234b0e2320d5c")
    for _ in range(2):
        assert hid.inspect_slot(device, RECEIVER, "R", pair, {}) == KEY
    assert mouse.sent == ["0053030000", "0056020000"]
    assert set(hid._records[KEY]) == {0x50, 0x53, 0x56}


def fake_service(monkeypatch, journal, reader):
    monkeypatch.setattr(service, "INPUT_TTL", 0.01)
    monkeypatch.setattr(service, "read_inputs", reader)
    monkeypatch.setattr(service.dock_call, "listen", idle)
    monkeypatch.setattr(service.dock_reminder, "run", idle)
    monkeypatch.setattr(service, "read_dock", dict)
    monkeypatch.setattr(service, "read_camera", dict)
    monkeypatch.setattr(service.BoltNotifications, "subscribe", lambda self, routes: None)
    monkeypatch.setattr(service.BoltNotifications, "set_button_routes", lambda self, routes: None)
    monkeypatch.setattr(service.button_map, "clear_nondefault", lambda: journal.append("clear"))
    monkeypatch.setattr(
        service.button_actions, "close_keyboard", lambda: journal.append("keyboard")
    )
    monkeypatch.setattr(
        service.BoltNotifications, "close", lambda self: journal.append("notifications")
    )


def test_lifespan_rescans_without_http(monkeypatch):
    calls = []
    journal = []

    def reader(subscribe=None, subscribe_buttons=None):
        calls.append(None)

    fake_service(monkeypatch, journal, reader)
    monkeypatch.setattr(
        service.button_actions,
        "ensure_keyboard",
        lambda: journal.append(f"create before scan {len(calls) + 1}"),
    )

    async def check():
        async with service.lifespan(service.app):
            await wait_until(lambda: len(calls) >= 2)

    asyncio.run(check())
    assert len(calls) >= 2
    assert journal == ["create before scan 1", "clear", "keyboard", "notifications"]


def test_shutdown_during_scan(monkeypatch):
    calls, journal = [], []
    entered, release = threading.Event(), threading.Event()

    def reader(subscribe=None, subscribe_buttons=None):
        number = len(calls) + 1
        calls.append(number)
        if number == 2:
            entered.set()
            release.wait(5)
        journal.append(f"scan-end {number}")

    fake_service(monkeypatch, journal, reader)

    async def check():
        lifetime = service.lifespan(service.app)
        await lifetime.__aenter__()
        await wait_until(entered.is_set)
        task = service.app.state.probes[DeviceId.mouse].task
        assert task is not None and not task.done()
        leaving = asyncio.create_task(lifetime.__aexit__(None, None, None))
        await asyncio.sleep(0.05)
        assert not task.done() and not task.cancelled()
        assert "clear" not in journal
        release.set()
        await asyncio.wait_for(leaving, 5)
        assert task.done() and not task.cancelled()

    asyncio.run(check())
    assert len(calls) == 2
    assert journal == ["scan-end 1", "scan-end 2", "clear", "keyboard", "notifications"]


def test_pressed_set_cleared_when_slot_leaves():
    async def check():
        notes = BoltNotifications(lambda: None)
        notes.sync_buttons({(RECEIVER, 1): (INDEX, SERIAL), (RECEIVER, 2): (INDEX, "OTHER")})
        notes.pressed = {(RECEIVER, 1): {0x53}, (RECEIVER, 2): {0x56}}
        notes.sync_buttons({(RECEIVER, 2): (INDEX, "OTHER")})
        assert notes.pressed == {(RECEIVER, 2): {0x56}}
        notes.sync_buttons({})
        assert notes.pressed == {}

    asyncio.run(check())


def test_cached_slot_restores_diverts_the_device_dropped(mouse, monkeypatch):
    seed({SERIAL: {"0053": CHORD, "0056": CHORD}})
    hid._capabilities.clear()
    hid._records.clear()
    monkeypatch.setattr(hid, "device_features", lambda device: (2, {0x1B04: INDEX}))
    monkeypatch.setattr(hid, "active_fields", lambda device, features: [])
    device = hid.Peripheral(7, 2)
    pair = bytes.fromhex("520234b0e2320d5c")
    assert hid.inspect_slot(device, RECEIVER, "R", pair, {}) == KEY
    mouse.sent.clear()
    assert hid.inspect_slot(device, RECEIVER, "R", pair, {}) == KEY
    assert mouse.sent == []  # still diverted: nothing is written
    mouse.dropped = {"0053"}  # the mouse woke up and forgot one divert, no link notification
    assert hid.inspect_slot(device, RECEIVER, "R", pair, {}) == KEY
    assert mouse.sent == ["0053030000"]
