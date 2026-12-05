import subprocess
from pathlib import Path

HELPER = Path(__file__).with_name("secret_helper.py")
PYTHON = "/usr/bin/python3"
TIMEOUT = 60


class SecretStoreError(OSError):
    pass


def run(action: str, secret: str = "", kind: str = "refresh-token") -> str | None:
    try:
        result = subprocess.run(
            [PYTHON, "-I", str(HELPER), action, kind],
            input=secret,
            capture_output=True,
            text=True,
            timeout=TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise SecretStoreError("Сховище секретів сеансу недоступне.") from error
    if result.returncode == 3:
        return None
    if result.returncode != 0:
        raise SecretStoreError(
            "Сховище секретів сеансу відхилило операцію. Розблокуйте GNOME Keyring."
        )
    return result.stdout


def store(secret: str) -> None:
    run("store", secret)


def lookup() -> str | None:
    return run("lookup") or None


def clear() -> None:
    run("clear")


def store_ical(secret: str) -> None:
    run("store", secret, "ical-url")


def lookup_ical() -> str | None:
    return run("lookup", kind="ical-url") or None


def clear_ical() -> None:
    run("clear", kind="ical-url")
