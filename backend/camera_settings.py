import json
import os
import tempfile
import threading
from pathlib import Path

from .camera import CONTROL, LABELS, capture_node, controls, ioctl, menu_value
from .settings import Change, Option, Setting, validate
from .usb import usb_devices

_lock = threading.Lock()


def camera_usb():
    devices = usb_devices("08e5")
    if not devices:
        raise ValueError("Вебкамеру C920 від’єднано.")
    return devices[0]


def editors(fd):
    result = []
    for c in controls(fd):
        if c.id not in LABELS or c.value is None or c.flags & 4:
            continue
        kind = {1: "range", 2: "switch", 3: "choice", 9: "choice"}[c.kind]
        options = []
        if kind == "choice":
            for i in range(c.minimum, c.maximum + 1):
                label = menu_value(fd, c.id, i, c.kind)
                if label is not None:
                    options.append(Option(value=i, label=label))
        result.append(
            Setting(
                key=f"v4l2_{c.id:08x}",
                label=c.name,
                kind=kind,
                value=c.value,
                minimum=c.minimum,
                maximum=c.maximum,
                step=max(1, c.step),
                disabled=bool(c.flags & 0x12),
                options=options,
            )
        )
    return result


def remember(key, value):
    folder = (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "logi-tune-ubuntu"
    )
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = folder / "state.json"
    try:
        state = json.loads(path.read_text())
    except (FileNotFoundError, ValueError):
        state = {}
    if not isinstance(state, dict):
        state = {}
    if not isinstance(state.get("camera"), dict):
        state["camera"] = {}
    state["camera"][key] = value
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as tmp:
        try:
            json.dump(state, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def settings(change: Change | None):
    with _lock, capture_node(camera_usb(), os.O_RDWR if change else os.O_RDONLY) as (fd, _):
        result = editors(fd)
        if change:
            validate(result, change)
            ident = int(change.key.removeprefix("v4l2_"), 16)
            ioctl(fd, 28, CONTROL.pack(ident, change.value))
            result = editors(fd)
            actual = next(item for item in result if item.key == change.key)
            remember(change.key, actual.value)
        return result
