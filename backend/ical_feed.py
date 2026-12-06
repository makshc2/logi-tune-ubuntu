import calendar
import logging
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .i18n import t

log = logging.getLogger(__name__)

WINDOW = timedelta(days=7)
MAX_SCAN_DAYS = 366 * 30
FREQUENCIES = {"DAILY", "WEEKLY", "MONTHLY", "YEARLY"}
SUPPORTED_RULE_KEYS = {
    "FREQ",
    "INTERVAL",
    "COUNT",
    "UNTIL",
    "BYDAY",
    "BYMONTHDAY",
    "BYMONTH",
    "WKST",
    "BYSETPOS",
}
WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}
DAY_PATTERN = re.compile(r"([+-]?\d{1,2})?(MO|TU|WE|TH|FR|SA|SU)")
STAMP_PATTERN = re.compile(r"(\d{8})T(\d{6})(Z?)")


class FeedError(Exception):
    pass


class SkipEvent(Exception):
    pass


@dataclass(frozen=True)
class Prop:
    name: str
    params: dict[str, str]
    value: str


@dataclass(frozen=True)
class Rule:
    freq: str
    interval: int
    count: int | None
    until: datetime | date | None
    days: tuple[tuple[int | None, int], ...]
    month_days: tuple[int, ...]
    months: tuple[int, ...]
    positions: tuple[int, ...]
    week_start: int


def unfold(text: str) -> list[str]:
    lines: list[str] = []
    for raw in text.replace("\r\n", "\n").replace("\r", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and lines:
            lines[-1] += raw[1:]
        elif raw:
            lines.append(raw)
    return lines


def split_outside_quotes(text: str, separator: str) -> list[str]:
    parts, current, quoted = [], [], False
    for char in text:
        if char == '"':
            quoted = not quoted
        if char == separator and not quoted:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
    parts.append("".join(current))
    return parts


def split_property(line: str) -> Prop | None:
    quoted = False
    for index, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == ":" and not quoted:
            head, value = line[:index], line[index + 1 :]
            break
    else:
        return None
    pieces = split_outside_quotes(head, ";")
    params = {}
    for piece in pieces[1:]:
        key, _, raw = piece.partition("=")
        params[key.upper()] = raw.strip('"')
    return Prop(pieces[0].upper(), params, value)


def read_events(text: str) -> list[dict[str, list[Prop]]]:
    events: list[dict[str, list[Prop]]] = []
    current: dict[str, list[Prop]] | None = None
    nested = 0
    for line in unfold(text):
        prop = split_property(line)
        if prop is None:
            continue
        if prop.name == "BEGIN":
            if prop.value.upper() == "VEVENT" and current is None:
                current = {}
            elif current is not None:
                nested += 1
        elif prop.name == "END":
            if nested:
                nested -= 1
            elif prop.value.upper() == "VEVENT" and current is not None:
                events.append(current)
                current = None
        elif current is not None and not nested:
            current.setdefault(prop.name, []).append(prop)
    return events


def unescape(value: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m[1] in "nN" else m[1], value)


def zone_for(prop: Prop):
    name = prop.params.get("TZID")
    if not name:
        return datetime.now().astimezone().tzinfo
    try:
        return ZoneInfo("Europe/Kyiv" if name == "Europe/Kiev" else name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as error:
        raise SkipEvent("unknown timezone") from error


def parse_stamp(prop: Prop, value: str | None = None) -> datetime | None:
    value = (prop.value if value is None else value).strip()
    if prop.params.get("VALUE") == "DATE" or re.fullmatch(r"\d{8}", value):
        return None
    match = STAMP_PATTERN.fullmatch(value)
    if not match:
        raise SkipEvent("bad timestamp")
    naive = datetime.strptime(match[1] + match[2], "%Y%m%d%H%M%S")
    if match[3]:
        return naive.replace(tzinfo=UTC)
    return naive.replace(tzinfo=zone_for(prop))


def parse_duration(value: str) -> timedelta:
    match = re.fullmatch(
        r"([+-])?P(?:(\d+)W)?(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?", value
    )
    if not match:
        raise SkipEvent("bad duration")
    sign = -1 if match[1] == "-" else 1
    weeks, days, hours, minutes, seconds = (int(part or 0) for part in match.groups()[1:])
    return sign * timedelta(weeks=weeks, days=days, hours=hours, minutes=minutes, seconds=seconds)


def parse_rule(prop: Prop, start: datetime) -> Rule | None:
    fields = {}
    for part in prop.value.split(";"):
        key, _, value = part.partition("=")
        fields[key.upper()] = value
    if fields.get("FREQ") not in FREQUENCIES or not set(fields) <= SUPPORTED_RULE_KEYS:
        return None
    try:
        interval = int(fields.get("INTERVAL", "1"))
        count = int(fields["COUNT"]) if "COUNT" in fields else None
        days = tuple(
            (int(m[1]) if m[1] else None, WEEKDAYS[m[2]])
            for m in (DAY_PATTERN.fullmatch(item) for item in fields.get("BYDAY", "").split(","))
            if m
        )
        month_days = tuple(int(item) for item in fields.get("BYMONTHDAY", "").split(",") if item)
        months = tuple(int(item) for item in fields.get("BYMONTH", "").split(",") if item)
        positions = tuple(int(p) for p in fields.get("BYSETPOS", "").split(",") if p)
        if positions and (
            fields["FREQ"] != "MONTHLY" or any(not 0 < abs(p) <= 366 for p in positions)
        ):
            return None
        until = None
        if "UNTIL" in fields:
            until = parse_stamp(Prop("UNTIL", {"TZID": ""}, fields["UNTIL"]), fields["UNTIL"])
            if until is None:
                until = datetime.strptime(fields["UNTIL"], "%Y%m%d").date()
            elif not fields["UNTIL"].endswith("Z"):
                until = until.replace(tzinfo=start.tzinfo)
    except (ValueError, SkipEvent):
        return None
    if interval < 1 or (count is not None and count < 1):
        return None
    return Rule(
        fields["FREQ"],
        interval,
        count,
        until,
        days,
        month_days,
        months,
        positions,
        WEEKDAYS.get(fields.get("WKST", "MO"), 0),
    )


def week_floor(day: date, week_start: int) -> date:
    return day - timedelta(days=(day.weekday() - week_start) % 7)


def month_day_matches(rule: Rule, day: date, start: date) -> bool:
    size = calendar.monthrange(day.year, day.month)[1]
    if rule.month_days:
        if not any(day.day == (item if item > 0 else size + item + 1) for item in rule.month_days):
            return False
        if not rule.days:
            return True
    if rule.days:
        for ordinal, weekday in rule.days:
            if day.weekday() != weekday:
                continue
            if ordinal is None:
                return True
            if ordinal > 0 and (day.day - 1) // 7 + 1 == ordinal:
                return True
            if ordinal < 0 and (size - day.day) // 7 + 1 == -ordinal:
                return True
        return False
    return day.day == start.day


def matches(rule: Rule, day: date, start: date) -> bool:
    if day < start or (rule.months and day.month not in rule.months):
        return False
    weekdays = {weekday for _, weekday in rule.days}
    if rule.freq == "DAILY":
        if (day - start).days % rule.interval:
            return False
        if rule.month_days and not month_day_matches(rule, day, start):
            return False
        return not weekdays or day.weekday() in weekdays
    if rule.freq == "WEEKLY":
        weeks = (week_floor(day, rule.week_start) - week_floor(start, rule.week_start)).days // 7
        return weeks % rule.interval == 0 and day.weekday() in (weekdays or {start.weekday()})
    if rule.freq == "MONTHLY":
        months = (day.year - start.year) * 12 + day.month - start.month
        if months % rule.interval or not month_day_matches(rule, day, start):
            return False
        if not rule.positions:
            return True
        candidates = [
            number
            for number in range(1, calendar.monthrange(day.year, day.month)[1] + 1)
            if month_day_matches(rule, day.replace(day=number), start)
        ]
        return any(
            candidates[p - 1 if p > 0 else p] == day.day
            for p in rule.positions
            if abs(p) <= len(candidates)
        )
    if (day.year - start.year) % rule.interval:
        return False
    if not rule.months and not rule.days and not rule.month_days and day.month != start.month:
        return False
    return month_day_matches(rule, day, start)


def past_until(rule: Rule, moment: datetime) -> bool:
    if isinstance(rule.until, datetime):
        return moment > rule.until
    return rule.until is not None and moment.date() > rule.until


def occurrences(start: datetime, rule: Rule, window_start: datetime, window_end: datetime, span):
    zone = start.tzinfo
    wall = start.replace(tzinfo=None).time()
    first = start.date()
    horizon = (window_start - span - timedelta(days=1)).astimezone(zone).date()
    day = first if rule.count else max(first, horizon)
    last = window_end.astimezone(zone).date()
    produced = 0
    for _ in range(MAX_SCAN_DAYS):
        if day > last:
            return
        if matches(rule, day, first):
            moment = datetime.combine(day, time(wall.hour, wall.minute, wall.second), tzinfo=zone)
            if past_until(rule, moment):
                return
            produced += 1
            if rule.count and produced > rule.count:
                return
            yield moment
        day += timedelta(days=1)


def excluded(event: dict[str, list[Prop]]) -> set[datetime]:
    result = set()
    for prop in event.get("EXDATE", []):
        for item in prop.value.split(","):
            try:
                stamp = parse_stamp(prop, item)
            except SkipEvent:
                continue
            if stamp:
                result.add(stamp.astimezone(UTC))
    return result


def first_text(event: dict[str, list[Prop]], name: str) -> str:
    props = event.get(name)
    return unescape(props[0].value) if props else ""


def declined(event: dict[str, list[Prop]], account: str) -> bool:
    if not account:
        return False
    target = "mailto:" + account.lower()
    return any(
        prop.params.get("PARTSTAT", "").upper() == "DECLINED"
        and prop.value.strip().lower() == target
        for prop in event.get("ATTENDEE", [])
    )


def instance(event, uid: str, start: datetime, end: datetime) -> dict[str, Any]:
    return {
        "id": f"{uid}@{start.astimezone(UTC):%Y%m%dT%H%M%SZ}",
        "summary": first_text(event, "SUMMARY"),
        "start": start,
        "end": end,
        "hangoutLink": first_text(event, "X-GOOGLE-CONFERENCE"),
        "location": first_text(event, "LOCATION"),
        "description": first_text(event, "DESCRIPTION"),
    }


def event_times(event: dict[str, list[Prop]]) -> tuple[datetime, timedelta] | None:
    starts = event.get("DTSTART")
    if not starts:
        raise SkipEvent("no start")
    start = parse_stamp(starts[0])
    if start is None:
        return None
    if event.get("DTEND"):
        end = parse_stamp(event["DTEND"][0])
        if end is None:
            raise SkipEvent("mixed date and time")
        return start, max(end - start, timedelta(0))
    if event.get("DURATION"):
        return start, max(parse_duration(event["DURATION"][0].value.strip()), timedelta(0))
    return start, timedelta(0)


def is_busy_only(text: str) -> bool:
    events = read_events(text)
    detail_keys = ("DESCRIPTION", "LOCATION", "X-GOOGLE-CONFERENCE")
    return bool(events) and all(
        first_text(event, "SUMMARY").strip() in ("", "Busy")
        and not any(event.get(key) for key in detail_keys)
        for event in events
    )


def parse_feed(
    text: str, account: str = "", now: datetime | None = None, *, window: timedelta = WINDOW
) -> list[dict[str, Any]]:
    if "BEGIN:VCALENDAR" not in text[:4096].upper():
        raise FeedError(t("api.calendar.ical_invalid"))
    now = (now or datetime.now(UTC)).astimezone(UTC)
    window_end = now + window
    events = read_events(text)
    replaced: set[tuple[str, datetime]] = set()
    for event in events:
        marker = event.get("RECURRENCE-ID")
        uid = first_text(event, "UID")
        if marker and uid:
            try:
                stamp = parse_stamp(marker[0])
            except SkipEvent:
                continue
            if stamp:
                replaced.add((uid, stamp.astimezone(UTC)))
    found: list[dict[str, Any]] = []
    skipped = 0
    for event in events:
        uid = first_text(event, "UID")
        try:
            if not uid or first_text(event, "STATUS").upper() == "CANCELLED":
                continue
            if declined(event, account):
                continue
            times = event_times(event)
            if times is None:
                continue
            start, span = times
            rule_prop = event.get("RRULE")
            rule = parse_rule(rule_prop[0], start) if rule_prop else None
            if rule is None or event.get("RECURRENCE-ID"):
                starts = [start]
            else:
                skip = excluded(event)
                starts = [
                    moment
                    for moment in occurrences(start, rule, now, window_end, span)
                    if moment.astimezone(UTC) not in skip
                    and (uid, moment.astimezone(UTC)) not in replaced
                ]
            for moment in starts:
                if moment < window_end and moment + span > now:
                    found.append(instance(event, uid, moment, moment + span))
        except (SkipEvent, ValueError, OverflowError):
            skipped += 1
    if skipped:
        log.warning("Подій календаря пропущено через непідтримуваний формат: %d", skipped)
    found.sort(key=lambda item: item["start"])
    return found
