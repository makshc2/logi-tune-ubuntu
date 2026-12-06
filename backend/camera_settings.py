import errno
import json
import os
import tempfile
import threading
from pathlib import Path

from .camera import CONTROL, LABEL_KEYS, capture_node, controls, ioctl, menu_value
from .i18n import t
from .settings import Change, Option, Setting, validate
from .usb import usb_devices

_lock = threading.Lock()


def camera_usb():
    devices = usb_devices("08e5")
    if not devices:
        raise ValueError(t("device.camera.error.c920_disconnected"))
    return devices[0]


def editors(fd):
    result = []
    for c in controls(fd):
        if c.id not in LABEL_KEYS or c.value is None or c.flags & 4:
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


def reset_defaults():
    """Return every writable control to the value the camera reports as its default."""
    with _lock, capture_node(camera_usb(), os.O_RDWR) as (fd, _):
        pending = [
            c
            for c in sorted(controls(fd), key=lambda c: c.kind not in {2, 3, 9})
            if c.id in LABEL_KEYS
            and c.value is not None
            and not c.flags & 4
            and c.default is not None
        ]
        # Switches and menus go first: automatic modes lock the manual controls behind them.
        for _ in range(3):
            failed = []
            for c in pending:
                try:
                    ioctl(fd, 28, CONTROL.pack(c.id, c.default))
                except OSError as error:
                    if error.errno not in (errno.EACCES, errno.EINVAL, errno.EBUSY):
                        raise
                    failed.append(c)
            if not failed:
                break
            pending = failed
        else:
            raise ValueError(
                t("device.camera.error.reset_failed", names=", ".join(c.name for c in failed))
            )
        result = editors(fd)
        for item in result:
            remember(item.key, item.value)
        return result
