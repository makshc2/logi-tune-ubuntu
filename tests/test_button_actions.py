import asyncio
import errno
import fcntl
import os
import queue
import struct
import subprocess
import threading
import time
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_button_map import INDEX, KEY, SERIAL, FakeMouse, parsed, record

from backend import button_actions, button_map, hid
from backend.button_map import ButtonChange, Command, Desktop, Keys, Media

HELPER = Path(__file__).with_name("button_session_observer.py")
CHORD = [(1, 29, 1), (1, 30, 1), (0, 0, 0), (1, 30, 0), (1, 29, 0), (0, 0, 0)]
MEDIA = [(1, 164, 1), (0, 0, 0), (1, 164, 0), (0, 0, 0)]


def frame(data):
    return [(kind, code, value) for _, _, kind, code, value in struct.iter_unpack("llHHi", data)]


@pytest.fixture
def keyboard(monkeypatch, tmp_path):
    state = SimpleNamespace(
        calls=[], writes=[], closes=0, create_error=None, open_error=None, proc=tmp_path / "proc"
    )
    monkeypatch.setattr(button_actions, "_fd", None)
    monkeypatch.setattr(button_actions, "_injection", "denied")
    monkeypatch.setattr(button_actions, "_finished", False)
    monkeypatch.setattr(button_actions, "SYSFS", tmp_path / "sys")
    monkeypatch.setattr(button_actions, "PROC", tmp_path / "proc")
    monkeypatch.setattr(button_actions, "LISTEN_TIMEOUT", 0.3)
    (tmp_path / "sys" / "input7" / "event3").mkdir(parents=True)
    state.proc.mkdir()
    real = os.open, os.close, os.write, fcntl.ioctl

    def open_node(path, *args, **kwargs):
        if path != button_actions.UINPUT:
            return real[0](path, *args, **kwargs)
        if state.open_error:
            raise state.open_error
        return 99

    def close_node(fd):
        if fd == 99:
            state.closes += 1
        else:
            real[1](fd)

    def write_node(fd, data):
        if fd != 99:
            return real[2](fd, data)
        state.writes.append(data)
        return len(data)

    def ioctl(fd, request, *args):
        if fd != 99:
            return real[3](fd, request, *args)
        state.calls.append(request)
        if request == button_actions.UI_GET_SYSNAME:
            args[0][:6] = b"input7"
        if request == button_actions.UI_DEV_CREATE and state.create_error:
            raise state.create_error
        return 0

    monkeypatch.setattr(os, "open", open_node)
    monkeypatch.setattr(os, "close", close_node)
    monkeypatch.setattr(os, "write", write_node)
    monkeypatch.setattr(fcntl, "ioctl", ioctl)
    return state


def hold(state, pid="100"):
    fds = state.proc / pid / "fd"
    fds.mkdir(parents=True)
    (fds / "3").symlink_to("/dev/input/event3")


@pytest.fixture
def mouse(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    fake = FakeMouse([record(0x50, 0x01), record(0x53, 0x31), record(0x56, 0x31)])
    monkeypatch.setattr(hid, "_capabilities", {KEY: ("MX Master 3S", {0x1B04: INDEX}, [])})
    monkeypatch.setattr(hid, "_records", {KEY: parsed(fake.raw)})
    monkeypatch.setattr(hid, "open_receiver", fake.open)
    monkeypatch.setattr(hid, "transact", fake.transact)
    return fake


def test_perform_writes_chord_only_when_listener_ready(keyboard):
    button_actions.ensure_keyboard()
    hold(keyboard, pid=str(os.getpid()))
    button_actions.perform(Keys(codes=[29, 30]))
    assert keyboard.writes == [] and keyboard.closes == 0
    hold(keyboard)
    button_actions.perform(Keys(codes=[29, 30]))
    button_actions.perform(Media(code=164))
    assert [frame(data) for data in keyboard.writes] == [CHORD, MEDIA]
    assert button_actions.UI_DEV_DESTROY not in keyboard.calls


def test_perform_creates_missing_keyboard(keyboard):
    hold(keyboard)
    button_actions.perform(Keys(codes=[29, 30]))
    assert button_actions.injection_status() == "ready"
    assert keyboard.calls.count(button_actions.UI_DEV_CREATE) == 1
    assert [frame(data) for data in keyboard.writes] == [CHORD]


def test_command_and_desktop_run_without_shell(keyboard, monkeypatch):
    runs = []

    def fake_run(argv, **kwargs):
        runs.append((argv, kwargs))
        if argv[0] == "/missing/bin":
            raise OSError(errno.ENOENT, "Немає файлу")
        return SimpleNamespace(returncode=3)

    monkeypatch.setattr(button_actions.subprocess, "run", fake_run)
    actions = (
        Command(argv=["/bin/true", "a b"]),
        Desktop(id="firefox.desktop"),
        Command(argv=["/missing/bin"]),
    )
    for action in actions:
        button_actions.perform(action)
    assert [(argv, options["shell"], options["check"]) for argv, options in runs] == [
        (["/bin/true", "a b"], False, False),
        (["gtk-launch", "firefox.desktop"], False, False),
        (["/missing/bin"], False, False),
    ]
    assert runs[0][1]["env"] == dict(os.environ) and runs[0][1]["env"] is not os.environ


def test_schedule_runs_perform_in_thread(monkeypatch):
    seen = []
    monkeypatch.setattr(
        button_actions,
        "perform",
        lambda action: seen.append((action, threading.current_thread() is threading.main_thread())),
    )

    async def check():
        task = button_actions.schedule(Command(argv=["/bin/true"]))
        assert isinstance(task, asyncio.Task)
        await task

    asyncio.run(check())
    assert seen == [(Command(argv=["/bin/true"]), False)]


def test_empty_map_keyboard_accepts_later_codes(keyboard, mouse):
    page = button_map.page("mouse")
    assert page.injection == "ready" and all(c.action.kind == "default" for c in page.controls)
    hold(keyboard)
    changes = [
        ButtonChange(cid="0053", action=Keys(codes=[29, 30])),
        ButtonChange(cid="0056", action=Media(code=164)),
    ]
    for change in changes:
        assert button_map.page("mouse", change).unavailable is None
        button_actions.perform(button_map.action_for(SERIAL, int(change.cid, 16)))
    assert keyboard.calls.count(button_actions.UI_DEV_CREATE) == 1
    assert [frame(data) for data in keyboard.writes] == [CHORD, MEDIA]


def test_listener_timeout_then_retry(keyboard, mouse):
    button_map.page("mouse")
    done = threading.Event()

    def press():
        button_actions.perform(Keys(codes=[29, 30]))
        done.set()

    threading.Thread(target=press).start()
    time.sleep(0.1)
    assert button_map.page("mouse").injection == "ready" and not done.is_set()
    assert done.wait(3)
    assert keyboard.writes == [] and keyboard.closes == 0
    assert button_actions.UI_DEV_DESTROY not in keyboard.calls
    hold(keyboard)
    button_actions.perform(Keys(codes=[29, 30]))
    assert [frame(data) for data in keyboard.writes] == [CHORD]


def test_perform_does_not_destroy_device(keyboard):
    button_actions.ensure_keyboard()
    hold(keyboard)
    button_actions.perform(Media(code=164))
    button_actions.ensure_keyboard()
    assert button_actions.injection_status() == "ready"
    assert keyboard.calls.count(button_actions.UI_DEV_CREATE) == 1
    assert button_actions.UI_DEV_DESTROY not in keyboard.calls and keyboard.closes == 0


def test_injection_denied_when_writable_but_create_fails(keyboard, monkeypatch):
    monkeypatch.setattr(os, "access", lambda *args: True)
    keyboard.create_error = OSError(errno.EPERM, "UI_DEV_CREATE")
    button_actions.ensure_keyboard()
    assert button_actions.injection_status() == "denied" and keyboard.closes == 1
    hold(keyboard)
    button_actions.perform(Keys(codes=[29, 30]))
    assert keyboard.writes == []
    keyboard.open_error = OSError(errno.EACCES, "uinput")
    button_actions.ensure_keyboard()
    assert button_actions.injection_status() == "denied"


def test_injection_ready_after_create_recovers(keyboard):
    keyboard.create_error = OSError(errno.EPERM, "UI_DEV_CREATE")
    button_actions.ensure_keyboard()
    assert button_actions.injection_status() == "denied"
    keyboard.create_error = None
    button_actions.ensure_keyboard()
    assert button_actions.injection_status() == "ready"
    assert keyboard.calls.count(button_actions.UI_DEV_CREATE) == 2


def test_close_keyboard_destroys_then_closes(keyboard):
    button_actions.ensure_keyboard()
    hold(keyboard)
    button_actions.perform(Keys(codes=[29, 30]))
    button_actions.close_keyboard()
    assert keyboard.calls[-1] == button_actions.UI_DEV_DESTROY and keyboard.closes == 1
    button_actions.ensure_keyboard()
    button_actions.perform(Keys(codes=[29, 30]))
    assert keyboard.calls.count(button_actions.UI_DEV_CREATE) == 1 and len(keyboard.writes) == 1


def missing_precondition():
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return "Немає графічної сесії: WAYLAND_DISPLAY і DISPLAY не задані."
    gtk = "import gi; gi.require_version('Gtk', '4.0'); from gi.repository import Gtk"
    if subprocess.run(["/usr/bin/python3", "-c", gtk], check=False, capture_output=True).returncode:
        return "Системний Python не має GTK 4 через PyGObject."
    if not os.access(button_actions.UINPUT, os.W_OK):
        return "Немає доступу на запис до /dev/uinput: правило udev ще не встановлене."
    try:
        listing = subprocess.run(
            ["busctl", "--user", "list", "--no-pager", "--no-legend"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return "Сесійна шина D-Bus недоступна через busctl."
    names = [line.split()[0] for line in listing.splitlines() if line.split()]
    if "org.gnome.SettingsDaemon.MediaKeys" not in names:
        return "Обробник медіаклавіш GNOME (org.gnome.SettingsDaemon.MediaKeys) відсутній на шині."
    players = [name for name in names if name.startswith("org.mpris.MediaPlayer2.")]
    if players:
        return "Конкуруючі програвачі MPRIS: " + ", ".join(players)
    return None


def await_line(lines, prefix, seconds):
    deadline = time.monotonic() + seconds
    while True:
        try:
            line = lines.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            pytest.fail(f"Помічник не повідомив «{prefix}» за {seconds} с.")
        if line.startswith(prefix):
            return line.rstrip("\n")


@pytest.mark.live
@pytest.mark.skipif(bool(os.environ.get("CI")), reason="Потрібна графічна сесія GNOME.")
def test_session_receives_chord_and_media(capfd):
    reason = missing_precondition()
    if reason:
        pytest.skip(reason)
    helper = subprocess.Popen(
        ["/usr/bin/python3", str(HELPER)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    lines = queue.Queue()
    threading.Thread(
        target=lambda: [lines.put(line) for line in helper.stdout], daemon=True
    ).start()
    try:
        await_line(lines, "ready", 15)
        button_actions.ensure_keyboard()
        if button_actions.injection_status() != "ready":
            pytest.fail("Віртуальну клавіатуру не створено.")
        deadline = time.monotonic() + 5

        def compositor_listening():
            nodes = button_actions.event_nodes()
            for comm in Path("/proc").glob("[0-9]*/comm"):
                try:
                    if comm.read_text().strip() == "gnome-shell" and any(
                        os.readlink(fd) in nodes for fd in (comm.parent / "fd").iterdir()
                    ):
                        return True
                except OSError:
                    continue
            return False

        while not compositor_listening() and time.monotonic() < deadline:
            time.sleep(0.1)
        if not compositor_listening():
            pytest.fail("Композитор не відкрив вузол створеної клавіатури.")
        with capfd.disabled():
            print("Клацніть на вікно «Logi Tune buttons», щоб воно отримало фокус.", flush=True)
        helper.stdin.write("arm\n")
        helper.stdin.flush()
        await_line(lines, "focused", 60)
        button_actions.perform(Keys(codes=[29, 30]))
        await_line(lines, "selected", 5)
        button_actions.perform(Media(code=164))
        assert await_line(lines, "paused", 5).endswith(("PlayPause", "Pause"))
    finally:
        helper.terminate()
        try:
            helper.wait(5)
        except subprocess.TimeoutExpired:
            helper.kill()
            helper.wait()
        button_actions.close_keyboard()
