import json
import os
import tempfile
from pathlib import Path

from . import dock_protocol


def state_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "logi-tune-ubuntu" / "equalizer.json"


def valid(bands) -> bool:
    return (
        isinstance(bands, (list, tuple))
        and len(bands) == dock_protocol.BAND_COUNT
        and all(
            isinstance(value, int)
            and not isinstance(value, bool)
            and dock_protocol.BAND_MIN <= value <= dock_protocol.BAND_MAX
            for value in bands
        )
    )


def load_custom() -> tuple[int, ...] | None:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    bands = data.get("bands") if isinstance(data, dict) else None
    return tuple(bands) if valid(bands) else None


def save_custom(bands) -> None:
    if not valid(bands):
        raise ValueError(bands)
    path = state_file()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".equalizer-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"bands": list(bands)}, handle)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
