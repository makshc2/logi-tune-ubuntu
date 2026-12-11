import asyncio
import fcntl
import logging
import os
import struct
import subprocess
import threading
import time
from pathlib import Path

log = logging.getLogger(__name__)

UINPUT = "/dev/uinput"
UI_SET_EVBIT = 1074025828
UI_SET_KEYBIT = 1074025829
UI_DEV_SETUP = 1079792899
UI_GET_SYSNAME = 2152748332
UI_DEV_CREATE = 21761
UI_DEV_DESTROY = 21762
EV_SYN, EV_KEY = 0, 1
KEY_MAX = 767
NAME = "Logi Tune buttons"
LISTEN_TIMEOUT = 5.0
POLL = 0.1
SYSFS = Path("/sys/devices/virtual/input")
PROC = Path("/proc")

_lock = threading.Lock()
_fd = None
_injection = "denied"
_finished = False


def ensure_keyboard():
    global _fd, _injection
    with _lock:
        if _finished or _fd is not None:
            return
        try:
            fd = os.open(UINPUT, os.O_RDWR | os.O_NONBLOCK | os.O_CLOEXEC)
        except OSError as error:
            _injection = "denied"
            log.warning("Віртуальна клавіатура недоступна: %s", error)
            return
        try:
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_SYN)
            fcntl.ioctl(fd, UI_SET_EVBIT, EV_KEY)
            for code in range(1, KEY_MAX + 1):
                fcntl.ioctl(fd, UI_SET_KEYBIT, code)
            fcntl.ioctl(fd, UI_DEV_SETUP, struct.pack("<HHHH80sI", 6, 0, 0, 1, NAME.encode(), 0))
            fcntl.ioctl(fd, UI_DEV_CREATE)
        except OSError as error:
            os.close(fd)
            _injection = "denied"
            log.warning("Віртуальну клавіатуру не створено: %s", error)
            return
        _fd, _injection = fd, "ready"


def injection_status():
    return _injection


def close_keyboard():
    global _fd, _finished
    with _lock:
        _finished = True
        if _fd is None:
            return
        try:
            fcntl.ioctl(_fd, UI_DEV_DESTROY)
        except OSError as error:
            log.warning("Віртуальну клавіатуру не знищено: %s", error)
        os.close(_fd)
        _fd = None


def event_nodes():
    name = bytearray(80)
    fcntl.ioctl(_fd, UI_GET_SYSNAME, name)
    folder = SYSFS / bytes(name).split(b"\0", 1)[0].decode()
    return {f"/dev/input/{entry.name}" for entry in folder.glob("event*")}


def held_by_others(nodes):
    mine = str(os.getpid())
    for process in PROC.iterdir():
        if not process.name.isdigit() or process.name == mine:
            continue
        try:
            if any(os.readlink(entry) in nodes for entry in (process / "fd").iterdir()):
                return True
        except OSError:
            continue
    return False


def session_listening():
    try:
        with _lock:
            if _fd is None:
                return False
            nodes = event_nodes()
        return held_by_others(nodes)
    except OSError:
        return False


def inject(codes):
    # The keyboard may be missing if /dev/uinput was not accessible yet when the service started.
    ensure_keyboard()
    deadline = time.monotonic() + LISTEN_TIMEOUT
    while not session_listening():
        if time.monotonic() >= deadline:
            return
        time.sleep(POLL)
    frame = [(EV_KEY, code, 1) for code in codes] + [(EV_SYN, 0, 0)]
    frame += [(EV_KEY, code, 0) for code in reversed(codes)] + [(EV_SYN, 0, 0)]
    events = b"".join(struct.pack("llHHi", 0, 0, *event) for event in frame)
    with _lock:
        if _fd is None or _finished:
            return
        try:
            os.write(_fd, events)
        except OSError as error:
            log.warning("Не вдалося надіслати клавіші: %s", error)


def launch(argv):
    try:
        result = subprocess.run(argv, shell=False, check=False, env=dict(os.environ))
    except OSError as error:
        log.warning("Не вдалося запустити %s: %s", argv[0], error)
        return
    if result.returncode:
        log.warning("%s завершився кодом %s", argv[0], result.returncode)


def perform(action):
    if action.kind == "keys":
        inject(action.codes)
    elif action.kind == "media":
        inject([action.code])
    elif action.kind == "command":
        launch(action.argv)
    elif action.kind == "desktop":
        launch(["gtk-launch", action.id])


def schedule(action):
    return asyncio.create_task(asyncio.to_thread(perform, action))
