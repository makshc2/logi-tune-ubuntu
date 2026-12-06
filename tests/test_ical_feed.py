import urllib.error
import urllib.request
from datetime import UTC, datetime

import pytest

from backend import google_calendar as cal
from backend import ical_feed, secret_store

NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
ACCOUNT = "user@example.com"
URL = "https://calendar.google.com/calendar/ical/user%40example.com/private-abc123/basic.ics"


def calendar_text(*events: str) -> str:
    body = "\r\n".join(events)
    return f"BEGIN:VCALENDAR\r\nVERSION:2.0\r\n{body}\r\nEND:VCALENDAR\r\n"


def event(*lines: str, uid="evt1") -> str:
    return "\r\n".join(["BEGIN:VEVENT", f"UID:{uid}", *lines, "END:VEVENT"])


def starts(items):
    return [item["start"].astimezone(UTC).strftime("%Y-%m-%d %H:%M") for item in items]


def test_single_event_with_meet_link_and_unfolded_text():
    text = calendar_text(
        event(
            "DTSTART:20261204T140000Z",
            "DTEND:20261204T143000Z",
            "SUMMARY:Planning\\, weekly",
            "X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij",
            "DESCRIPTION:line one\\nline",
            " two",
        )
    )
    [item] = ical_feed.parse_feed(text, ACCOUNT, NOW)
    assert item["summary"] == "Planning, weekly"
    assert item["hangoutLink"] == "https://meet.google.com/abc-defg-hij"
    assert item["description"] == "line one\nlinetwo"
    assert item["id"] == "evt1@20261204T140000Z"


def test_timezone_is_applied_with_dst():
    text = calendar_text(
        event(
            "DTSTART;TZID=Europe/Kyiv:20261204T150000",
            "DTEND;TZID=Europe/Kyiv:20261204T160000",
        )
    )
    assert starts(ical_feed.parse_feed(text, ACCOUNT, NOW)) == ["2026-12-04 13:00"]


def test_window_cancelled_allday_and_declined_are_filtered():
    text = calendar_text(
        event("DTSTART:20261204T100000Z", "DTEND:20261204T110000Z", uid="past"),
        event("DTSTART:20261211T120000Z", "DTEND:20261211T130000Z", uid="far"),
        event("DTSTART:20261204T140000Z", "DTEND:20261204T150000Z", "STATUS:CANCELLED", uid="x"),
        event("DTSTART;VALUE=DATE:20261204", "DTEND;VALUE=DATE:20261205", uid="allday"),
        event(
            "DTSTART:20261204T160000Z",
            "DTEND:20261204T170000Z",
            f"ATTENDEE;PARTSTAT=DECLINED;CN=Me:mailto:{ACCOUNT}",
            uid="declined",
        ),
        event("DTSTART:20261204T110000Z", "DTEND:20261204T130000Z", uid="ongoing"),
    )
    assert [i["id"][:7] for i in ical_feed.parse_feed(text, ACCOUNT, NOW)] == ["ongoing"]


def test_daily_recurrence_respects_exdate():
    text = calendar_text(
        event(
            "DTSTART:20261101T090000Z",
            "DTEND:20261101T093000Z",
            "RRULE:FREQ=DAILY",
            "EXDATE:20261205T090000Z",
        )
    )
    now = datetime(2026, 12, 4, 10, 0, tzinfo=UTC)
    later = [f"2026-12-{day:02} 09:00" for day in range(6, 12)]
    assert starts(ical_feed.parse_feed(text, ACCOUNT, now)) == later
    plain = text.replace("EXDATE:20261205T090000Z\r\n", "")
    assert starts(ical_feed.parse_feed(plain, ACCOUNT, now)) == ["2026-12-05 09:00", *later]


def test_weekly_byday_interval_and_local_wall_clock():
    text = calendar_text(
        event(
            "DTSTART;TZID=Europe/Kyiv:20261001T100000",
            "DTEND;TZID=Europe/Kyiv:20261001T103000",
            "RRULE:FREQ=WEEKLY;INTERVAL=2;BYDAY=TH,FR",
        )
    )
    off_week = datetime(2026, 12, 3, 0, 0, tzinfo=UTC)
    assert ical_feed.parse_feed(text, ACCOUNT, off_week) == []
    on_week = datetime(2026, 12, 10, 0, 0, tzinfo=UTC)
    assert starts(ical_feed.parse_feed(text, ACCOUNT, on_week)) == [
        "2026-12-10 08:00",
        "2026-12-11 08:00",
    ]
    friday = datetime(2026, 12, 11, 0, 0, tzinfo=UTC)
    assert starts(ical_feed.parse_feed(text, ACCOUNT, friday)) == ["2026-12-11 08:00"]


def test_monthly_ordinal_weekday_and_negative_month_day():
    first_friday = calendar_text(
        event(
            "DTSTART:20260102T100000Z",
            "DTEND:20260102T110000Z",
            "RRULE:FREQ=MONTHLY;BYDAY=1FR",
        )
    )
    now = datetime(2026, 12, 4, 0, 0, tzinfo=UTC)
    assert starts(ical_feed.parse_feed(first_friday, ACCOUNT, now)) == ["2026-12-04 10:00"]
    last_day = calendar_text(
        event(
            "DTSTART:20260131T100000Z",
            "DTEND:20260131T110000Z",
            "RRULE:FREQ=MONTHLY;BYMONTHDAY=-1",
        )
    )
    now = datetime(2026, 12, 31, 0, 0, tzinfo=UTC)
    assert starts(ical_feed.parse_feed(last_day, ACCOUNT, now)) == ["2026-12-31 10:00"]


def test_count_and_until_end_the_series():
    counted = calendar_text(
        event("DTSTART:20261202T100000Z", "DTEND:20261202T110000Z", "RRULE:FREQ=DAILY;COUNT=3")
    )
    now = datetime(2026, 12, 4, 0, 0, tzinfo=UTC)
    assert starts(ical_feed.parse_feed(counted, ACCOUNT, now)) == ["2026-12-04 10:00"]
    now = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
    assert ical_feed.parse_feed(counted, ACCOUNT, now) == []
    until = calendar_text(
        event(
            "DTSTART:20261202T100000Z",
            "DTEND:20261202T110000Z",
            "RRULE:FREQ=DAILY;UNTIL=20261204T235959Z",
        )
    )
    now = datetime(2026, 12, 4, 0, 0, tzinfo=UTC)
    assert starts(ical_feed.parse_feed(until, ACCOUNT, now)) == ["2026-12-04 10:00"]
    now = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
    assert ical_feed.parse_feed(until, ACCOUNT, now) == []


def test_overridden_instance_replaces_the_original():
    master = event(
        "DTSTART:20261101T090000Z",
        "DTEND:20261101T093000Z",
        "RRULE:FREQ=DAILY",
        "SUMMARY:Standup",
        uid="series",
    )
    moved = event(
        "RECURRENCE-ID:20261205T090000Z",
        "DTSTART:20261205T120000Z",
        "DTEND:20261205T123000Z",
        "SUMMARY:Standup moved",
        uid="series",
    )
    now = datetime(2026, 12, 5, 0, 0, tzinfo=UTC)
    items = ical_feed.parse_feed(calendar_text(master, moved), ACCOUNT, now)
    assert [(i["summary"], i["start"].hour) for i in items] == [("Standup moved", 12)] + [
        ("Standup", 9)
    ] * 6


def test_unsupported_rule_and_unknown_timezone_do_not_break_the_feed():
    text = calendar_text(
        event(
            "DTSTART:20261204T140000Z",
            "DTEND:20261204T150000Z",
            "RRULE:FREQ=MONTHLY;BYHOUR=14;BYDAY=MO",
            uid="odd",
        ),
        event(
            "DTSTART;TZID=Nowhere/Land:20261204T150000",
            "DTEND;TZID=Nowhere/Land:20261204T160000",
            uid="zone",
        ),
        event("DTSTART:garbage", uid="bad"),
    )
    assert [i["id"][:3] for i in ical_feed.parse_feed(text, ACCOUNT, NOW)] == ["odd"]


def test_alarm_blocks_do_not_leak_into_the_event():
    text = calendar_text(
        event(
            "DTSTART:20261204T140000Z",
            "DTEND:20261204T150000Z",
            "SUMMARY:Real",
            "BEGIN:VALARM",
            "SUMMARY:Alarm title",
            "END:VALARM",
            uid="alarm",
        )
    )
    assert ical_feed.parse_feed(text, ACCOUNT, NOW)[0]["summary"] == "Real"


def test_non_calendar_text_is_rejected():
    with pytest.raises(ical_feed.FeedError):
        ical_feed.parse_feed("<html>login</html>", ACCOUNT, NOW)


@pytest.mark.parametrize(
    "url",
    [
        URL,
        "https://calendar.google.com/calendar/ical/team%40example.com/public/basic.ics",
    ],
)
def test_valid_feed_urls(url):
    assert cal.valid_feed_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "http://calendar.google.com/calendar/ical/a%40b.c/private-x/basic.ics",
        "https://evil.example/calendar/ical/a%40b.c/private-x/basic.ics",
        "https://calendar.google.com.evil.example/calendar/ical/a/private-x/basic.ics",
        "https://user@calendar.google.com/calendar/ical/a/private-x/basic.ics",
        "https://calendar.google.com:8443/calendar/ical/a/private-x/basic.ics",
        "https://calendar.google.com/calendar/u/0/r",
        "https://calendar.google.com/calendar/ical/a/private-x/basic.ics?x=1",
        "https://calendar.google.com/calendar/ical/../x/basic.ics",
        "https://calendar.google.com/calendar/ical/" + "a" * 2000 + "/basic.ics",
        "",
    ],
)
def test_untrusted_feed_urls_are_refused(url):
    assert not cal.valid_feed_url(url)


def test_feed_account_comes_from_the_path():
    assert cal.feed_account(URL) == ACCOUNT


def test_http_text_refuses_foreign_hosts_and_redirects(monkeypatch):
    with pytest.raises(cal.CalendarError):
        cal.http_text("https://evil.example/calendar/ical/a/private-x/basic.ics")

    def redirect(*_a, **_k):
        raise urllib.error.HTTPError(URL, 302, "Found", {}, None)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", redirect)
    with pytest.raises(cal.CalendarError) as caught:
        cal.http_text(URL)
    assert "private-abc123" not in str(caught.value)


def test_no_redirect_handler_declines_redirects():
    handler = cal.NoRedirect()
    assert handler.redirect_request(None, None, 302, "", {}, "https://evil.example/") is None


MEET = event(
    "DTSTART:20261204T121000Z",
    "DTEND:20261204T130000Z",
    "SUMMARY:Sync",
    "X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij",
    uid="meet",
)
PLAIN = event("DTSTART:20261204T150000Z", "DTEND:20261204T160000Z", "SUMMARY:Lunch", uid="plain")


def feed(text):
    return lambda url: text


def test_connect_feed_stores_only_after_a_good_fetch(isolated):
    with pytest.raises(cal.CalendarError):
        cal.connect_feed(URL, feed("<html></html>"))
    assert isolated.ical is None
    cal.connect_feed(f"  {URL}\n", feed(calendar_text(MEET)))
    assert isolated.ical == URL


def test_connect_feed_rejects_bad_addresses_before_fetching(isolated):
    def boom(url):
        raise AssertionError("мережу не можна викликати")

    with pytest.raises(cal.CalendarError):
        cal.connect_feed("https://evil.example/x.ics", boom)
    assert isolated.ical is None


def test_status_page_for_feed_source(isolated, monkeypatch):
    monkeypatch.setattr(cal, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW)}))
    isolated.ical = URL
    page = cal.status_page(feed_get=feed(calendar_text(MEET, PLAIN)))
    assert page["connected"] and page["source"] == "ical" and page["account"] == ACCOUNT
    assert [m["title"] for m in page["meetings"]] == ["Sync", "Lunch"]
    assert URL not in repr(page)


def test_status_page_reports_feed_failure_without_dropping_connection(isolated):
    isolated.ical = URL

    def broken(url):
        raise cal.CalendarError("Немає зв’язку з Google. Перевірте мережу.")

    page = cal.status_page(feed_get=broken)
    assert page["connected"] and page["unavailable"]


def test_join_opens_the_current_feed_meeting(isolated, monkeypatch):
    isolated.ical = URL
    opened = []
    monkeypatch.setattr(cal, "datetime", type("D", (), {"now": staticmethod(lambda tz=None: NOW)}))
    title = cal.join(
        feed_get=feed(calendar_text(MEET, PLAIN)),
        opener=lambda args, **kw: opened.append(args),
    )
    assert title == "Sync" and opened == [["xdg-open", "https://meet.google.com/abc-defg-hij"]]


def test_join_by_id_refuses_events_without_links(isolated):
    isolated.ical = URL
    with pytest.raises(cal.CalendarError):
        cal.join("plain@20261204T150000Z", feed_get=feed(calendar_text(PLAIN)))


def test_disconnect_clears_the_feed_secret(isolated):
    isolated.ical = URL
    cal.feed_url()
    cal.disconnect(post=lambda *_: {})
    assert isolated.ical is None and cal.feed_url() is None


def test_secret_store_passes_kind_and_secret_on_stdin(monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs["input"]))
        return type("R", (), {"returncode": 0, "stdout": "stored"})()

    monkeypatch.setattr(secret_store.subprocess, "run", fake_run)
    secret_store.store_ical(URL)
    command, stdin = calls[0]
    assert command[3:5] == ["store", "ical-url"] and URL not in command and stdin == URL


def test_busy_only_feed_is_recognised_and_not_connected(isolated):
    busy = calendar_text(
        event("DTSTART:20261204T140000Z", "DTEND:20261204T150000Z", "SUMMARY:Busy", uid="a"),
        event("DTSTART:20261204T160000Z", "DTEND:20261204T170000Z", "SUMMARY:Busy", uid="b"),
    )
    assert ical_feed.is_busy_only(busy)
    assert not ical_feed.is_busy_only(calendar_text(MEET, PLAIN))
    with pytest.raises(cal.CalendarError, match="лише зайнятість"):
        cal.connect_feed(URL, feed(busy))
    assert isolated.ical is None
    isolated.ical = URL
    page = cal.status_page(feed_get=feed(busy))
    assert page["connected"] and "лише зайнятість" in page["unavailable"] and not page["meetings"]


def test_last_day_of_month_and_crowded_calendar():
    events = [
        event(
            "DTSTART:20240831T130000Z",
            "DURATION:PT1H",
            "RRULE:FREQ=MONTHLY;BYDAY=MO,TU,WE,TH,FR,SA,SU;BYSETPOS=-1",
        )
    ]
    events.extend(
        event("DTSTART:20261231T150000Z", "DURATION:PT1H", uid=f"single{i}") for i in range(20)
    )
    items = ical_feed.parse_feed(calendar_text(*events), now=datetime(2026, 12, 31, tzinfo=UTC))
    assert len(items) == 21
    assert items[0]["id"] == "evt1@20261231T130000Z"
