"""Read session calendars using Ubuntu's system Python and python3-dbus."""

import configparser
import json
import sys
from datetime import UTC, datetime, timedelta

import dbus

BASE = "org.gnome.evolution.dataserver."
ROOT = "/org/gnome/evolution/dataserver/"


def calendars(bus):
    manager = bus.get_object(BASE + "Sources5", ROOT + "SourceManager")
    objects = manager.GetManagedObjects(dbus_interface="org.freedesktop.DBus.ObjectManager")
    result = []
    for interfaces in objects.values():
        source = interfaces.get(BASE + "Source")
        if not source:
            continue
        data = configparser.ConfigParser(interpolation=None, strict=False)
        data.read_string(source["Data"])
        if not data.has_section("Calendar") or not data.getboolean(
            "Data Source", "Enabled", fallback=True
        ):
            continue
        result.append(
            {
                "uid": str(source["UID"]),
                "name": data.get("Data Source", "DisplayName"),
                "account": data.get("Authentication", "User", fallback=""),
            }
        )
    return result


def main():
    bus = dbus.SessionBus()
    sources = calendars(bus)
    if len(sys.argv) == 1:
        return sources
    refresh = sys.argv[1] == "--refresh"
    uid = sys.argv[2] if refresh else sys.argv[1]
    source = next(item for item in sources if item["uid"] == uid)
    factory = bus.get_object(BASE + "Calendar8", ROOT + "CalendarFactory")
    path, name = factory.OpenCalendar(source["uid"], dbus_interface=BASE + "CalendarFactory")
    calendar = dbus.Interface(bus.get_object(name, path), BASE + "Calendar")
    calendar.Open()
    if refresh:
        # Ask the server to pull new events from Google; GNOME does this rarely on its own.
        calendar.Refresh()
        return {"refreshed": True}
    # Include detached exceptions outside the display window for matching series.
    now = datetime.fromisoformat(sys.argv[2]).astimezone(UTC)
    end = now + timedelta(days=int(sys.argv[3]))
    query = (
        f"(or (has-recurrences?) (occur-in-time-range? "
        f'(make-time "{now:%Y%m%dT%H%M%SZ}") (make-time "{end:%Y%m%dT%H%M%SZ}")))'
    )
    objects = calendar.GetObjectList(query)
    return {**source, "events": list(objects)}


if __name__ == "__main__":
    print(json.dumps(main()))
