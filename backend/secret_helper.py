import sys

import gi

gi.require_version("Secret", "1")
from gi.repository import Secret

SCHEMA = Secret.Schema.new(
    "ua.local.LogiTune",
    Secret.SchemaFlags.NONE,
    {"kind": Secret.SchemaAttributeType.STRING},
)
KINDS = {
    "refresh-token": ("google-calendar-refresh-token", "Панель Logitech: токен Google Календаря"),
    "ical-url": ("google-calendar-ical-url", "Панель Logitech: адреса iCal Google Календаря"),
}


def main() -> int:
    action = sys.argv[1] if len(sys.argv) in (2, 3) else ""
    kind = sys.argv[2] if len(sys.argv) == 3 else "refresh-token"
    if kind not in KINDS:
        return 2
    attributes = {"kind": KINDS[kind][0]}
    label = KINDS[kind][1]
    if action == "store":
        secret = sys.stdin.read()
        if not secret:
            return 2
        stored = Secret.password_store_sync(
            SCHEMA, attributes, Secret.COLLECTION_DEFAULT, label, secret, None
        )
        return 0 if stored else 1
    if action == "lookup":
        secret = Secret.password_lookup_sync(SCHEMA, attributes, None)
        if secret is None:
            return 3
        sys.stdout.write(secret)
        return 0
    if action == "clear":
        Secret.password_clear_sync(SCHEMA, attributes, None)
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
