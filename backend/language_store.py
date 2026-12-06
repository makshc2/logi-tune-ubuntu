import json
import os
import tempfile
from pathlib import Path

CHOICES = ("auto", "uk", "en")


def state_file() -> Path:
    base = os.environ.get("XDG_STATE_HOME") or str(Path.home() / ".local" / "state")
    return Path(base) / "logi-tune-ubuntu" / "language.json"


def load_preference() -> str:
    try:
        data = json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "auto"
    value = data.get("preference") if isinstance(data, dict) else None
    return value if value in CHOICES else "auto"


def save_preference(value: str) -> None:
    if value not in CHOICES:
        raise ValueError(value)
    path = state_file()
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".language-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump({"preference": value}, handle)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
