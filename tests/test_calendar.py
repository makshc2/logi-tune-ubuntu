import json
import logging
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta

import pytest

from backend import google_calendar as cal
from backend import i18n, secret_store

pytestmark = pytest.mark.usefixtures("isolated")
NOW = datetime(2026, 12, 4, 12, 0, tzinfo=UTC)
CLIENT = cal.Client(
    "id.apps.googleusercontent.com",
    "shh",
    "https://accounts.google.com/o/oauth2/auth",
    "https://oauth2.googleapis.com/token",
)


def write_client(path=None, mode=0o600, **override):
    section = {
        "client_id": CLIENT.client_id,
        "client_secret": CLIENT.client_secret,
        "auth_uri": CLIENT.auth_uri,
        "token_uri": CLIENT.token_uri,
        **override,
    }
    target = path or cal.client_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"installed": section}))
    target.chmod(mode)
    return target


def test_client_file_is_loaded_when_private():
    write_client()
    assert cal.load_client() == CLIENT


@pytest.mark.parametrize(
    ("kwargs", "message"),
    [
        ({"mode": 0o644}, "chmod 600"),
        ({"token_uri": "https://evil.example/token"}, "неочікувані"),
        ({"auth_uri": "http://accounts.google.com/o/oauth2/auth"}, "неочікувані"),
        ({"auth_uri": "https://user@accounts.google.com/o"}, "неочікувані"),
    ],
)
def test_unsafe_client_files_are_refused(kwargs, message):
    write_client(**kwargs)
    with pytest.raises(cal.NotConfigured, match=message):
        cal.load_client()


def test_missing_and_wrong_type_client_files():
    with pytest.raises(cal.NotConfigured, match="docs/calendar-google.md"):
        cal.load_client()
    path = cal.client_path()
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps({"web": {"client_id": "x"}}))
    path.chmod(0o600)
    with pytest.raises(cal.NotConfigured, match="Desktop"):
        cal.load_client()


def test_pkce_challenge_matches_rfc_7636_vector():
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert cal.pkce_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_authorization_url_is_read_only_pkce_without_secret():
    url = cal.authorization_url(CLIENT, "http://127.0.0.1:5000", "st", "v" * 50)
    assert "calendar.events.readonly" in url and "code_challenge_method=S256" in url
    assert "state=st" in url and "shh" not in url and "response_type=code" in url


def callback(flow_url, **params):
    import urllib.parse

    redirect = urllib.parse.parse_qs(urllib.parse.urlsplit(flow_url).query)["redirect_uri"][0]
    query = urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(f"{redirect}/?{query}", timeout=5) as response:
            return response.status
    except urllib.error.HTTPError as error:
        return error.code


def tokens(scope=cal.SCOPE, refresh="refresh-1"):
    return {
        "access_token": "access-1",
        "refresh_token": refresh,
        "scope": scope,
        "expires_in": 3600,
    }


def test_full_authorization_flow_stores_only_the_refresh_token(isolated):
    seen = {}

    def post(url, form):
        seen.update(url=url, form=form)
        return tokens()

    url = cal.start_flow(CLIENT, post)
    flow = cal._flow
    assert callback(url, state="wrong", code="c") == 400
    assert isolated.secret is None and cal._flow is flow
    assert callback(url, state=flow.state, code="auth-code") == 200
    assert isolated.secret == "refresh-1"
    assert seen["url"] == CLIENT.token_uri
    assert seen["form"]["code_verifier"] == flow.verifier
    assert seen["form"]["redirect_uri"] == flow.redirect_uri
    assert cal._flow is None
    assert cal._access[0] == "access-1"


def test_replayed_callback_is_rejected(isolated):
    url = cal.start_flow(CLIENT, lambda *_: tokens())
    state = cal._flow.state
    assert callback(url, state=state, code="a") == 200
    try:
        assert callback(url, state=state, code="a") == 400
    except (urllib.error.URLError, ConnectionError):
        pass
    assert isolated.secret == "refresh-1"


def test_denied_consent_stores_nothing(isolated):
    url = cal.start_flow(CLIENT, lambda *_: pytest.fail("Обмін не має виконуватись"))
    assert callback(url, state=cal._flow.state, error="access_denied") == 400
    assert isolated.secret is None


def test_broader_scope_than_requested_is_refused(isolated):
    url = cal.start_flow(
        CLIENT, lambda *_: tokens(scope="https://www.googleapis.com/auth/calendar")
    )
    assert callback(url, state=cal._flow.state, code="a") == 400
    assert isolated.secret is None


def test_secrets_never_reach_the_log(isolated, caplog):
    def post(*_):
        raise cal.CalendarError("мережа")

    caplog.set_level(logging.DEBUG)
    url = cal.start_flow(CLIENT, post)
    state = cal._flow.state
    callback(url, state=state, code="SECRET-CODE")
    assert "SECRET-CODE" not in caplog.text and state not in caplog.text


def test_access_token_refresh_and_revoked_grant(isolated):
    isolated.secret = "refresh-1"
    calls = []

    def post(url, form):
        calls.append(form["grant_type"])
        return {"access_token": "fresh", "expires_in": 3600}

    assert cal.access_token(CLIENT, post) == "fresh"
    assert cal.access_token(CLIENT, post) == "fresh"
    assert calls == ["refresh_token"]
    cal._access = None
    with pytest.raises(cal.NotConnected, match="скасовано"):
        cal.access_token(CLIENT, lambda *_: {"error": "invalid_grant"})
    assert isolated.secret is None


def test_access_token_requires_connection(isolated):
    with pytest.raises(cal.NotConnected):
        cal.access_token(CLIENT, lambda *_: pytest.fail("Запиту бути не повинно"))


@pytest.mark.parametrize(
    "url",
    [
        "https://meet.google.com/abc-defg-hij",
        "https://teams.microsoft.com/l/meetup-join/x",
        "https://us02web.zoom.us/j/123",
        "https://zoom.us/j/123",
    ],
)
def test_supported_meeting_links(url):
    assert cal.allowed_link(url)


@pytest.mark.parametrize(
    "url",
    [
        "https://meet.google.com.evil.example/x",
        "https://evilmeet.google.com/x",
        "http://meet.google.com/x",
        "https://user@meet.google.com/x",
        "javascript:alert(1)",
        "file:///etc/passwd",
        "https://example.com/" + "a" * 2100,
    ],
)
def test_unsupported_meeting_links_are_refused(url):
    assert not cal.allowed_link(url)


def event(identifier, start, end, **extra):
    return {
        "id": identifier,
        "summary": f"Подія {identifier}",
        "start": {"dateTime": start},
        "end": {"dateTime": end},
        **extra,
    }


def test_events_are_filtered_sorted_and_linked():
    payload = {
        "summary": "me@example.com",
        "items": [
            event(
                "late",
                "2026-12-04T15:00:00+02:00",
                "2026-12-04T16:00:00+02:00",
                hangoutLink="https://meet.google.com/aaa-bbbb-ccc",
            ),
            event(
                "cancelled",
                "2026-12-04T13:00:00+02:00",
                "2026-12-04T14:00:00+02:00",
                status="cancelled",
            ),
            event(
                "declined",
                "2026-12-04T13:00:00+02:00",
                "2026-12-04T14:00:00+02:00",
                attendees=[{"self": True, "responseStatus": "declined"}],
            ),
            {
                "id": "allday",
                "summary": "Весь день",
                "start": {"date": "2026-12-04"},
                "end": {"date": "2026-12-05"},
            },
            event(
                "conf",
                "2026-12-04T12:30:00+02:00",
                "2026-12-04T13:00:00+02:00",
                conferenceData={
                    "entryPoints": [
                        {"entryPointType": "phone", "uri": "tel:+1"},
                        {"entryPointType": "video", "uri": "https://meet.google.com/xyz-xyzx-xyz"},
                    ]
                },
            ),
            event(
                "text",
                "2026-12-04T14:00:00+02:00",
                "2026-12-04T14:30:00+02:00",
                description='<a href="https://teams.microsoft.com/l/meetup-join/abc">Join</a> https://evil.example/x',
            ),
            event(
                "evil",
                "2026-12-04T14:10:00+02:00",
                "2026-12-04T14:30:00+02:00",
                location="https://evil.example/meet",
            ),
        ],
    }
    meetings = cal.parse_events(payload)
    assert [m.id for m in meetings] == ["conf", "text", "evil", "late"]
    links = {m.id: m.link for m in meetings}
    assert links["conf"] == "https://meet.google.com/xyz-xyzx-xyz"
    assert links["text"].startswith("https://teams.microsoft.com/l/meetup-join/abc")
    assert links["evil"] is None
    assert links["late"] == "https://meet.google.com/aaa-bbbb-ccc"


def meeting(identifier, start_offset, minutes=30, link="https://meet.google.com/aaa-bbbb-ccc"):
    start = NOW + timedelta(minutes=start_offset)
    return cal.Meeting(identifier, identifier, start, start + timedelta(minutes=minutes), link)


def test_join_window_covers_early_and_running_meetings_with_links_only():
    assert cal.joinable([meeting("a", 5)], NOW).id == "a"
    assert cal.joinable([meeting("a", -20, 60)], NOW).id == "a"
    assert cal.joinable([meeting("a", 11)], NOW) is None
    assert cal.joinable([meeting("a", -40, 30)], NOW) is None
    assert cal.joinable([meeting("a", 5, link=None)], NOW) is None
    assert cal.joinable([meeting("early", 12), meeting("now", 3)], NOW).id == "now"


def test_open_link_uses_argument_list_and_checks_host():
    launched = []
    cal.open_link(
        "https://meet.google.com/aaa-bbbb-ccc", lambda args, **kw: launched.append((args, kw))
    )
    assert launched[0][0] == ["xdg-open", "https://meet.google.com/aaa-bbbb-ccc"]
    assert "shell" not in launched[0][1]
    with pytest.raises(cal.CalendarError):
        cal.open_link("https://evil.example/x", lambda *a, **k: pytest.fail("Не відкривати"))


def calendar_reply(*items):
    return {"summary": "me@example.com", "items": list(items)}


def test_fetch_retries_once_after_unauthorized(isolated):
    isolated.secret = "refresh-1"
    replies = [{"http_status": 401}, calendar_reply()]
    posts = []

    def post(url, form):
        posts.append(form)
        return {"access_token": f"t{len(posts)}", "expires_in": 3600}

    result = cal.fetch(CLIENT, NOW, lambda url, headers: replies.pop(0), post)
    assert result.account == "me@example.com" and len(posts) == 2
    with pytest.raises(cal.CalendarError, match="відмовив"):
        cal.fetch(CLIENT, NOW, lambda *_: {"http_status": 403}, post)
    with pytest.raises(cal.CalendarError, match="500"):
        cal.fetch(CLIENT, NOW, lambda *_: {"http_status": 500}, post)


def test_status_page_states(isolated):
    page = cal.status_page()
    assert not page["configured"] and "docs/calendar-google.md" in page["unavailable"]
    write_client()
    page = cal.status_page()
    assert page["configured"] and not page["connected"] and page["unavailable"] is None
    isolated.secret = "refresh-1"
    soon = (NOW + timedelta(minutes=5)).isoformat()
    reply = calendar_reply(
        event(
            "e1",
            soon,
            (NOW + timedelta(minutes=35)).isoformat(),
            hangoutLink="https://meet.google.com/aaa-bbbb-ccc",
        )
    )
    page = cal.status_page(lambda *_: reply, lambda *_: {"access_token": "t", "expires_in": 3600})
    assert page["connected"] and page["account"] == "me@example.com"
    assert page["meetings"][0]["joinable"] and "link" not in page["meetings"][0]
    assert "meet.google.com" not in json.dumps(page)


def test_join_opens_selected_or_next_meeting(isolated):
    write_client()
    isolated.secret = "refresh-1"
    soon = (datetime.now(UTC) + timedelta(minutes=3)).isoformat()
    end = (datetime.now(UTC) + timedelta(minutes=33)).isoformat()
    reply = calendar_reply(
        event("e1", soon, end, hangoutLink="https://meet.google.com/aaa-bbbb-ccc"),
        event("e2", soon, end),
    )
    launched = []
    post = lambda *_: {"access_token": "t", "expires_in": 3600}
    opener = lambda args, **kw: launched.append(args)
    assert cal.join(None, lambda *_: reply, post, opener) == "Подія e1"
    assert launched == [["xdg-open", "https://meet.google.com/aaa-bbbb-ccc"]]
    with pytest.raises(cal.CalendarError, match="немає посилання"):
        cal.join("e2", lambda *_: reply, post, opener)
    with pytest.raises(cal.CalendarError):
        cal.join("missing", lambda *_: reply, post, opener)


def test_disconnect_revokes_and_clears(isolated):
    isolated.secret = "refresh-1"
    cal._access = ("a", 1e12)
    revoked = []
    cal.disconnect(lambda url, form: revoked.append((url, form)) or {})
    assert revoked == [(cal.REVOKE_URL, {"token": "refresh-1"})]
    assert isolated.secret is None and cal._access is None


def test_disconnect_clears_even_when_google_is_unreachable(isolated):
    isolated.secret = "refresh-1"

    def broken(*_):
        raise cal.CalendarError("мережа")

    cal.disconnect(broken)
    assert isolated.secret is None


def test_preferences_roundtrip():
    assert cal.read_prefs() == {}
    cal.write_pref("join_on_call", True)
    assert cal.read_prefs() == {"join_on_call": True}
    assert (cal.prefs_path().stat().st_mode & 0o077) == 0


def test_secret_store_never_puts_secret_on_the_command_line(monkeypatch):
    seen = {}

    def run(command, **kwargs):
        seen.update(command=command, kwargs=kwargs)

        class Result:
            returncode = 0
            stdout = ""

        return Result()

    monkeypatch.undo()
    monkeypatch.setattr(secret_store.subprocess, "run", run)
    secret_store.store("top-secret")
    assert "top-secret" not in " ".join(seen["command"])
    assert seen["kwargs"]["input"] == "top-secret"
    assert seen["command"][:2] == ["/usr/bin/python3", "-I"]


def test_connect_opens_only_the_google_sign_in_page(isolated):
    write_client()
    launched = []
    cal.connect(lambda *_: tokens(), lambda args, **kw: launched.append(args))
    assert launched[0][0] == "xdg-open"
    assert launched[0][1].startswith("https://accounts.google.com/o/oauth2/auth?")
    assert "code_challenge=" in launched[0][1]
    assert cal._flow is not None


def test_connect_without_client_file_does_not_open_a_flow(isolated):
    with pytest.raises(cal.NotConfigured):
        cal.connect(lambda *_: {}, lambda *a, **k: pytest.fail("Браузер не потрібен"))
    assert cal._flow is None


def test_system_calendar_joins_recurring_meeting_after_weekend(monkeypatch):
    start = datetime(2026, 12, 4, 14, tzinfo=UTC)
    event = """BEGIN:VEVENT
UID:team
DTSTART;TZID=Europe/Kiev:20261130T094500
DTEND;TZID=Europe/Kiev:20261130T100000
RRULE:FREQ=WEEKLY;BYDAY=MO
SUMMARY:Team sync
X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij
END:VEVENT"""
    monkeypatch.setattr(
        cal,
        "system_query",
        lambda *args: {"events": [event], "account": "user@example.org", "name": "Work"},
    )
    fetch = cal.system_snapshot
    monkeypatch.setattr(cal, "system_snapshot", lambda uid: fetch(uid, start))
    monkeypatch.setattr(cal, "feed_url", lambda: pytest.fail("unexpected iCal access"))
    cal.connect_system("work")
    page = cal.status_page()
    assert page["source"] == "system"
    (meeting,) = page["meetings"]
    assert meeting["start"] == "2026-12-07T09:45:00+02:00"
    opened = []
    assert cal.join(meeting["id"], opener=lambda args, **kw: opened.append(args)) == "Team sync"
    assert opened == [["xdg-open", "https://meet.google.com/abc-defg-hij"]]
    cal.disconnect()
    assert not cal.status_page()["connected"]


def test_two_system_calendars_are_merged_without_duplicates(monkeypatch):
    now = datetime(2026, 12, 4, 14, tzinfo=UTC)

    def event(uid, hour, title):
        return (
            f"BEGIN:VEVENT\nUID:{uid}\nDTSTART:20261205T{hour:02d}0000Z\n"
            f"DTEND:20261205T{hour:02d}3000Z\nSUMMARY:{title}\n"
            "X-GOOGLE-CONFERENCE:https://meet.google.com/abc-defg-hij\nEND:VEVENT"
        )

    feeds = {
        "work": {"events": [event("w", 12, "Work"), event("both", 9, "Shared")], "name": "Work"},
        "home": {"events": [event("h", 10, "Home"), event("both", 9, "Shared")], "name": "Home"},
    }
    refreshed = []

    def query(*args):
        if not args:
            return [
                {"uid": uid, "name": feed["name"], "account": ""} for uid, feed in feeds.items()
            ]
        if args[0] == "--refresh":
            refreshed.append(args[1])
            return {"refreshed": True}
        if args[0] not in feeds:
            raise cal.CalendarError("немає календаря")
        return {**feeds[args[0]], "account": "user@example.org"}

    monkeypatch.setattr(cal, "system_query", query)
    fetch = cal.system_snapshot
    monkeypatch.setattr(cal, "system_snapshot", lambda uid: fetch(uid, now))
    cal.connect_system("work")
    assert [item["uid"] for item in cal.available_system()] == ["home"]
    cal.connect_system("home")
    cal.connect_system("home")
    assert cal.system_uids() == ["work", "home"]
    assert cal.available_system() == []
    page = cal.status_page()
    assert page["account"] == "Work, Home"
    assert [m["title"] for m in page["meetings"]] == ["Shared", "Home", "Work"]
    assert cal.refresh_system() and refreshed == ["work", "home"]
    # One calendar going away must not hide the other.
    del feeds["home"]
    page = cal.status_page()
    assert page["unavailable"]
    assert [m["title"] for m in page["meetings"]] == ["Shared", "Home", "Work"]
    feeds["home"] = {"events": [], "name": "Home"}
    page = cal.status_page()
    assert page["unavailable"] is None
    assert [m["title"] for m in page["meetings"]] == ["Shared", "Work"]
    with pytest.raises(cal.CalendarError):
        cal.connect_system("work,home")
    cal.disconnect()
    assert cal.system_uids() == []


def test_stale_login_message_follows_language(isolated, monkeypatch):
    client = cal.Client(
        "id",
        "secret",
        "https://accounts.google.com/o/oauth2/v2/auth",
        "https://oauth2.googleapis.com/token",
    )
    uk = cal.finish_flow(client, "state", "code", "")[1]
    assert uk == "Запит входу застарів або не належить цій панелі."
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.reset_cache()
    en = cal.finish_flow(client, "state", "code", "")[1]
    assert en == "The sign-in request is outdated or does not belong to this panel."


def test_refresh_continues_after_source_error(monkeypatch):
    called = []

    def refresh(_, uid):
        called.append(uid)
        if uid == "work":
            raise cal.CalendarError("offline")

    monkeypatch.setattr(cal, "system_uids", lambda: ["work", "home"])
    monkeypatch.setattr(cal, "system_query", refresh)
    with pytest.raises(cal.CalendarError, match="offline"):
        cal.refresh_system()
    assert called == ["work", "home"]


def test_fetch_follows_page_token_after_filtered_page(isolated):
    isolated.secret = "refresh"

    def get(url, headers):
        query = urllib.parse.parse_qs(urllib.parse.urlsplit(url).query)
        assert query["timeMin"] == [NOW.isoformat()]
        assert query["timeMax"] == [(NOW + timedelta(days=7)).isoformat()]
        assert "nextPageToken" in query["fields"][0]
        if "pageToken" not in query:
            return {"summary": "Work", "items": [{"status": "cancelled"}], "nextPageToken": "p+2"}
        assert query["pageToken"] == ["p+2"]
        return {
            "items": [
                event(str(i), NOW.isoformat(), (NOW + timedelta(hours=1)).isoformat())
                for i in range(20)
            ]
        }

    snapshot = cal.fetch(CLIENT, NOW, get, lambda *_: tokens())
    assert snapshot.account == "Work"
    assert {m.id for m in snapshot.meetings} == {str(i) for i in range(20)}


def test_system_meetings_survive_service_restart(monkeypatch):
    now = datetime.now(UTC)

    def meeting(uid, hours):
        start = now + timedelta(hours=hours)
        return cal.Meeting(
            uid, uid, start, start + timedelta(minutes=30), "https://meet.google.com/abc"
        )

    upcoming = meeting("upcoming", 1)
    events = [upcoming, meeting("ended", -1)]
    monkeypatch.setattr(cal, "one_system_snapshot", lambda *_: cal.Snapshot("Work", events))
    cal.connect_system("work")

    def cold_start():
        # New interpreter with the same state directory and an unreachable calendar server.
        script = """
import json
from backend import google_calendar as cal
def offline(*args):
    raise cal.CalendarError("offline")
cal.system_query = offline
print(json.dumps(cal.status_page()))
"""
        return json.loads(subprocess.check_output([sys.executable, "-c", script], text=True))

    page = cold_start()
    assert page["account"] == "Work" and page["unavailable"]
    assert page["meetings"] == cal.meeting_rows(cal.Snapshot("Work", [upcoming]))
    events.clear()
    assert cal.status_page()["unavailable"] is None
    assert cold_start()["meetings"] == []
    cal.disconnect()
    assert "system_snapshots" not in cal.read_prefs()


@pytest.mark.parametrize("source", ["oauth", "ical"])
def test_remote_calendar_offline_after_restart(source, isolated):
    # Each subprocess gets a fresh module cache and the same credential fixture and state folder.
    write_client()
    script = """
import json, sys
from datetime import UTC, datetime, timedelta
from backend import google_calendar as cal
source, step = sys.argv[1:]
url = "https://calendar.google.com/calendar/ical/work/private-test/basic.ics"
credential = "test-refresh-token"
if step == "changed":
    url = url.replace("private-test", "private-new")
    credential += "-new"
cal.secret_store.lookup = lambda: credential if source == "oauth" else None
cal.secret_store.lookup_ical = lambda: url if source == "ical" else None
def offline(*args):
    raise cal.CalendarError("offline")
now = datetime.now(UTC)
start = now + timedelta(days=6, hours=23)
end = start + timedelta(minutes=30)
def get(*args):
    if step != "online":
        return offline()
    return {"summary":"Work","items":[{"id":"call","summary":"Sync",
        "start":{"dateTime":start.isoformat()},"end":{"dateTime":end.isoformat()}}]}
def feed(*args):
    if step != "online":
        return offline()
    return f"BEGIN:VCALENDAR\\nBEGIN:VEVENT\\nUID:call\\nSUMMARY:Sync\\nDTSTART:{start:%Y%m%dT%H%M%SZ}\\nDTEND:{end:%Y%m%dT%H%M%SZ}\\nEND:VEVENT\\nEND:VCALENDAR"
post = (lambda *_: {"access_token":"temporary-access"}) if step == "online" else offline
print(json.dumps(cal.status_page(get, post, feed)))
"""

    def run(step):
        return json.loads(subprocess.check_output([sys.executable, "-c", script, source, step]))

    online = run("online")
    assert online["source"] == source and len(online["meetings"]) == 1
    offline = run("offline")
    assert offline["source"] == source and offline["unavailable"] and offline["connected"]
    assert offline["meetings"] == online["meetings"]
    assert not run("changed")["meetings"]
    saved = cal.prefs_path().read_text()
    assert all(
        secret not in saved for secret in ("private-test", "test-refresh-token", "temporary-access")
    )
    cal.disconnect()
    assert "remote_snapshot" not in cal.read_prefs()
