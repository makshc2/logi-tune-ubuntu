import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import ical_feed, secret_store
from .i18n import t

log = logging.getLogger(__name__)

SCOPE = "https://www.googleapis.com/auth/calendar.events.readonly"
AUTH_HOSTS = {"accounts.google.com"}
TOKEN_HOSTS = {"oauth2.googleapis.com"}
API_URL = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
ICAL_HOST = "calendar.google.com"
ICAL_PREFIX = "/calendar/ical/"
ICAL_LIMIT = 10_000_000
ICAL_URL_LIMIT = 1024
HTTP_TIMEOUT = 15
FLOW_LIFETIME = 300
CACHE_SECONDS = 60
JOIN_EARLY = timedelta(minutes=10)
MEETING_HOSTS = ("meet.google.com", "teams.microsoft.com", "teams.live.com", "zoom.us")
LINK_PATTERN = re.compile(r"https://[^\s<>\"'\\)]+")
EVENT_FIELDS = (
    "nextPageToken,summary,items(id,summary,status,start,end,hangoutLink,location,description,"
    "conferenceData/entryPoints(entryPointType,uri),attendees(self,responseStatus))"
)


class CalendarError(Exception):
    pass


class AccessDenied(CalendarError):
    pass


class NotConfigured(CalendarError):
    pass


class NotConnected(CalendarError):
    pass


@dataclass(frozen=True)
class Client:
    client_id: str
    client_secret: str
    auth_uri: str
    token_uri: str


@dataclass(frozen=True)
class Meeting:
    id: str
    title: str
    start: datetime
    end: datetime
    link: str | None


@dataclass
class Flow:
    state: str
    verifier: str
    redirect_uri: str
    server: ThreadingHTTPServer
    created: float = field(default_factory=time.monotonic)
    result: str = ""


@dataclass
class Snapshot:
    account: str
    meetings: list[Meeting]
    fetched: float = field(default_factory=time.monotonic)
    unavailable: str | None = None


_system_lock = threading.RLock()
_system_cache: dict[str, Snapshot] = {}
_lock = threading.RLock()
_flow: Flow | None = None
_access: tuple[str, float] | None = None
_snapshot: Snapshot | None = None
_snapshot_key = ""
_feed: tuple[str | None] | None = None


def config_dir() -> Path:
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "logi-tune-ubuntu"


def state_dir() -> Path:
    return (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "logi-tune-ubuntu"
    )


def client_path() -> Path:
    return config_dir() / "google-client.json"


def prefs_path() -> Path:
    return state_dir() / "calendar.json"


def trusted(uri: str, hosts: set[str]) -> bool:
    parts = urllib.parse.urlsplit(uri)
    return parts.scheme == "https" and parts.hostname in hosts and not parts.username


def load_client(path: Path | None = None) -> Client:
    path = path or client_path()
    try:
        status = path.stat()
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError as error:
        raise NotConfigured(t("api.calendar.oauth_missing", path=path)) from error
    except (OSError, ValueError) as error:
        raise NotConfigured(t("api.calendar.oauth_unreadable")) from error
    if status.st_mode & 0o077:
        raise NotConfigured(t("api.calendar.oauth_permissions", path=path))
    section = raw.get("installed") if isinstance(raw, dict) else None
    if not isinstance(section, dict):
        raise NotConfigured(t("api.calendar.oauth_type"))
    try:
        client = Client(
            section["client_id"],
            section.get("client_secret", ""),
            section["auth_uri"],
            section["token_uri"],
        )
    except KeyError as error:
        raise NotConfigured(t("api.calendar.oauth_fields")) from error
    if not (trusted(client.auth_uri, AUTH_HOSTS) and trusted(client.token_uri, TOKEN_HOSTS)):
        raise NotConfigured(t("api.calendar.oauth_hosts"))
    if not client.client_id or not all(
        isinstance(v, str) for v in (client.client_id, client.client_secret)
    ):
        raise NotConfigured(t("api.calendar.oauth_corrupt"))
    return client


def http_post(url: str, form: dict[str, str]) -> dict[str, Any]:
    body = urllib.parse.urlencode(form).encode()
    request = urllib.request.Request(
        url, data=body, headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    return send(request)


def http_get(url: str, headers: dict[str, str]) -> dict[str, Any]:
    return send(urllib.request.Request(url, headers=headers))


def send(request: urllib.request.Request) -> dict[str, Any]:
    if not trusted(request.full_url, TOKEN_HOSTS | AUTH_HOSTS | {"www.googleapis.com"}):
        raise CalendarError(t("api.calendar.blocked_host"))
    try:
        with urllib.request.urlopen(request, timeout=HTTP_TIMEOUT) as response:
            data = response.read(2_000_000)
    except urllib.error.HTTPError as error:
        try:
            payload = json.loads(error.read(100_000))
        except ValueError:
            payload = {}
        payload["http_status"] = error.code
        return payload
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CalendarError(t("api.calendar.offline")) from error
    try:
        return json.loads(data) if data else {}
    except ValueError as error:
        raise CalendarError(t("api.calendar.bad_reply")) from error


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def valid_feed_url(url: str) -> bool:
    if not isinstance(url, str) or len(url) > ICAL_URL_LIMIT or not url.isascii():
        return False
    try:
        parts = urllib.parse.urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and parts.hostname == ICAL_HOST
        and port in (None, 443)
        and not parts.username
        and not parts.query
        and not parts.fragment
        and parts.path.startswith(ICAL_PREFIX)
        and parts.path.endswith(".ics")
        and ".." not in parts.path
    )


def feed_account(url: str) -> str:
    segment = urllib.parse.urlsplit(url).path[len(ICAL_PREFIX) :].split("/")[0]
    account = urllib.parse.unquote(segment)
    return account if "@" in account else ""


def http_text(url: str) -> str:
    if not valid_feed_url(url):
        raise CalendarError(t("api.calendar.ical_address"))
    opener = urllib.request.build_opener(NoRedirect)
    try:
        with opener.open(url, timeout=HTTP_TIMEOUT) as response:
            data = response.read(ICAL_LIMIT + 1)
    except urllib.error.HTTPError as error:
        if error.code in (301, 302, 303, 307, 308, 400, 401, 403, 404, 410):
            raise AccessDenied(t("api.calendar.address_rejected")) from None
        raise CalendarError(t("api.calendar.http_error", code=error.code)) from None
    except (urllib.error.URLError, TimeoutError, OSError):
        raise CalendarError(t("api.calendar.offline")) from None
    if len(data) > ICAL_LIMIT:
        raise CalendarError(t("api.calendar.too_large"))
    return data.decode("utf-8", errors="replace")


def feed_url() -> str | None:
    global _feed
    with _lock:
        if _feed is None:
            _feed = (secret_store.lookup_ical(),)
        return _feed[0]


def fetch_feed(url: str, now: datetime | None = None, get=http_text) -> Snapshot:
    account = feed_account(url)
    text = get(url)
    try:
        items = ical_feed.parse_feed(text, account, now or datetime.now(UTC))
    except ical_feed.FeedError as error:
        raise CalendarError(str(error)) from None
    if ical_feed.is_busy_only(text):
        raise AccessDenied(t("api.calendar.busy_only"))
    meetings = [
        Meeting(
            item["id"],
            (item["summary"] or t("api.calendar.untitled"))[:200],
            item["start"],
            item["end"],
            find_link(item),
        )
        for item in items
    ]
    return Snapshot(account, meetings)


def connect_feed(url: str, get=http_text) -> None:
    global _feed, _snapshot, _access
    url = url.strip()
    if not valid_feed_url(url):
        raise CalendarError(t("api.calendar.ical_address"))
    snapshot = fetch_feed(url, get=get)
    with _lock, _system_lock:
        secret_store.store_ical(url)
        prefs = read_prefs()
        prefs["system_uid"] = ""
        prefs.pop("system_snapshots", None)
        _system_cache.clear()
        prefs["remote_snapshot"] = {"key": remote_key("ical", url), **snapshot_data(snapshot)}
        write_prefs(prefs)
        _feed = (url,)
        _access = None
        _snapshot = None


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def authorization_url(client: Client, redirect_uri: str, state: str, verifier: str) -> str:
    query = urllib.parse.urlencode(
        {
            "client_id": client.client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": SCOPE,
            "state": state,
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    return f"{client.auth_uri}?{query}"


def page_html(message: str) -> str:
    return (
        f"<!doctype html><meta charset=utf-8><title>{html.escape(t('api.calendar.page_title'))}</title>"
        f"<p style='font:18px sans-serif;margin:3em auto;max-width:30em'>{html.escape(message)}</p>"
    )


def make_handler(on_callback):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            query = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
            ok, message = on_callback(
                query.get("state", [""])[0],
                query.get("code", [""])[0],
                query.get("error", [""])[0],
            )
            body = page_html(message).encode()
            self.send_response(200 if ok else 400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            return

    return Handler


def close_flow(flow: Flow) -> None:
    threading.Thread(target=flow.server.shutdown, daemon=True).start()
    flow.server.server_close()


def start_flow(client: Client, post=http_post) -> str:
    global _flow
    with _lock:
        if _flow is not None:
            close_flow(_flow)
            _flow = None
        state = secrets.token_urlsafe(32)
        verifier = secrets.token_urlsafe(64)

        def on_callback(got_state: str, code: str, error: str):
            return finish_flow(client, got_state, code, error, post)

        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(on_callback))
        redirect = f"http://127.0.0.1:{server.server_address[1]}"
        _flow = Flow(state, verifier, redirect, server)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        timer = threading.Timer(FLOW_LIFETIME, expire_flow, args=(_flow,))
        timer.daemon = True
        timer.start()
        return authorization_url(client, redirect, state, verifier)


def expire_flow(flow: Flow) -> None:
    global _flow
    with _lock:
        if _flow is flow:
            _flow = None
            close_flow(flow)


def finish_flow(client: Client, state: str, code: str, error: str, post=http_post):
    global _flow, _access, _snapshot
    with _lock:
        flow = _flow
        if flow is None or not hmac.compare_digest(flow.state, state):
            return False, t("api.calendar.login_stale")
        _flow = None
        close_flow(flow)
    if error or not code:
        flow.result = t("api.calendar.login_cancelled")
        return False, t("api.calendar.login_cancelled_return")
    try:
        tokens = post(
            client.token_uri,
            {
                "client_id": client.client_id,
                "client_secret": client.client_secret,
                "code": code,
                "code_verifier": flow.verifier,
                "grant_type": "authorization_code",
                "redirect_uri": flow.redirect_uri,
            },
        )
        refresh = tokens.get("refresh_token")
        access = tokens.get("access_token")
        if not refresh or not access or SCOPE not in str(tokens.get("scope", "")).split():
            raise CalendarError(t("api.calendar.scope_missing"))
        with _lock:
            secret_store.store(refresh)
            write_pref("system_uid", "oauth")
            _access = (access, time.monotonic() + int(tokens.get("expires_in", 3600)) - 60)
            _snapshot = None
    except (CalendarError, OSError) as failure:
        log.warning("Підключення календаря не вдалося (%s)", type(failure).__name__)
        return False, t("api.calendar.signin_failed", reason=failure)
    return True, t("api.calendar.login_done")


def access_token(client: Client, post=http_post, *, force: bool = False) -> str:
    global _access
    with _lock:
        if _access and not force and time.monotonic() < _access[1]:
            return _access[0]
        refresh = secret_store.lookup()
        if not refresh:
            raise NotConnected(t("api.calendar.not_connected"))
        reply = post(
            client.token_uri,
            {
                "client_id": client.client_id,
                "client_secret": client.client_secret,
                "refresh_token": refresh,
                "grant_type": "refresh_token",
            },
        )
        if reply.get("error") == "invalid_grant":
            secret_store.clear()
            _access = None
            raise NotConnected(t("api.calendar.access_revoked"))
        if not reply.get("access_token"):
            raise CalendarError(t("api.calendar.refresh_failed"))
        _access = (
            reply["access_token"],
            time.monotonic() + int(reply.get("expires_in", 3600)) - 60,
        )
        return _access[0]


def parse_time(value: dict[str, Any]) -> datetime | None:
    stamp = value.get("dateTime")
    if not isinstance(stamp, str):
        return None
    try:
        parsed = datetime.fromisoformat(stamp)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def allowed_link(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = parts.hostname or ""
    return (
        len(url) <= 2048
        and parts.scheme == "https"
        and not parts.username
        and any(host == name or host.endswith("." + name) for name in MEETING_HOSTS)
    )


def find_link(event: dict[str, Any]) -> str | None:
    candidates: list[str] = []
    data = event.get("conferenceData")
    if isinstance(data, dict):
        for point in data.get("entryPoints") or []:
            if isinstance(point, dict) and point.get("entryPointType") == "video":
                candidates.append(str(point.get("uri", "")))
    candidates.append(str(event.get("hangoutLink", "")))
    for key in ("location", "description"):
        text = html.unescape(str(event.get(key, "")))
        candidates.extend(LINK_PATTERN.findall(text))
    return next((url for url in candidates if allowed_link(url)), None)


def parse_events(payload: dict[str, Any]) -> list[Meeting]:
    meetings = []
    for event in payload.get("items") or []:
        if not isinstance(event, dict) or event.get("status") == "cancelled":
            continue
        me = next((a for a in event.get("attendees") or [] if a.get("self")), None)
        if me and me.get("responseStatus") == "declined":
            continue
        start, end = parse_time(event.get("start") or {}), parse_time(event.get("end") or {})
        if start is None or end is None or not event.get("id"):
            continue
        meetings.append(
            Meeting(
                str(event["id"]),
                str(event.get("summary") or t("api.calendar.untitled"))[:200],
                start,
                end,
                find_link(event),
            )
        )
    return sorted(meetings, key=lambda meeting: meeting.start)


def fetch(client: Client, now: datetime | None = None, get=http_get, post=http_post) -> Snapshot:
    now = now or datetime.now(UTC)
    params = {
        "timeMin": now.isoformat(),
        "timeMax": (now + ical_feed.WINDOW).isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": "250",
        "fields": EVENT_FIELDS,
    }
    meetings = {}
    account = ""
    seen_tokens = set()
    while True:
        url = f"{API_URL}?{urllib.parse.urlencode(params)}"
        for attempt in (0, 1):
            token = access_token(client, post, force=bool(attempt))
            reply = get(url, {"Authorization": f"Bearer {token}"})
            status = reply.get("http_status")
            if status == 401 and not attempt:
                continue
            if status in (401, 403):
                raise AccessDenied(t("api.calendar.access_denied"))
            if status:
                raise CalendarError(t("api.calendar.http_error", code=status))
            break
        account = account or str(reply.get("summary", ""))
        meetings.update((meeting.id, meeting) for meeting in parse_events(reply))
        page = reply.get("nextPageToken")
        if not page:
            break
        if page in seen_tokens:
            raise CalendarError(t("api.calendar.pagination_failed"))
        seen_tokens.add(page)
        params["pageToken"] = page
    return Snapshot(account, sorted(meetings.values(), key=lambda m: (m.start, m.id)))


def remote_key(source: str, identity: str) -> str:
    return source + ":" + hashlib.sha256(identity.encode()).hexdigest()


def save_remote(key: str, snapshot: Snapshot) -> None:
    with _system_lock:
        prefs = read_prefs()
        value = {"key": key, **snapshot_data(snapshot)}
        if prefs.get("remote_snapshot") != value:
            prefs["remote_snapshot"] = value
            try:
                write_prefs(prefs)
            except OSError:
                log.warning("Не вдалося зберегти локальну копію календаря")


def remote_snapshot(key: str, load, fresh: bool) -> Snapshot:
    global _snapshot, _snapshot_key
    with _lock:
        cached = _snapshot if _snapshot_key == key else None
        if not fresh and cached and time.monotonic() - cached.fetched < CACHE_SECONDS:
            return cached
        try:
            snapshot = load()
        except (NotConnected, AccessDenied):
            _snapshot = None
            clear_remote()
            raise
        except (CalendarError, OSError) as error:
            saved = read_prefs().get("remote_snapshot")
            if cached is None and isinstance(saved, dict) and saved.get("key") == key:
                cached = restore_snapshot(saved)
            if cached is None:
                raise
            now = datetime.now(UTC)
            return Snapshot(
                cached.account,
                [m for m in cached.meetings if m.end > now and m.start < now + ical_feed.WINDOW],
                unavailable=t("api.calendar.remote_cached", reason=str(error)),
            )
        save_remote(key, snapshot)
        _snapshot, _snapshot_key = snapshot, key
        return snapshot


def clear_remote() -> None:
    with _system_lock:
        prefs = read_prefs()
        if prefs.pop("remote_snapshot", None) is not None:
            write_prefs(prefs)


def cached_or_fetch(client: Client, get=http_get, post=http_post, *, fresh=False) -> Snapshot:
    with _lock:
        mode = read_prefs().get("system_uid")
        if mode != "oauth" and (mode or feed_url()):
            raise NotConnected(t("api.calendar.not_connected"))
        refresh = secret_store.lookup()
        if not refresh:
            raise NotConnected(t("api.calendar.not_connected"))
        key = remote_key("oauth", client.client_id + "\0" + refresh)
        return remote_snapshot(key, lambda: fetch(client, get=get, post=post), fresh)


def joinable(meetings: list[Meeting], now: datetime | None = None) -> Meeting | None:
    now = now or datetime.now(UTC)
    for meeting in meetings:
        if meeting.link and meeting.start - JOIN_EARLY <= now < meeting.end:
            return meeting
    return None


def launch(url: str, opener=subprocess.Popen) -> None:
    try:
        opener(
            ["xdg-open", url],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
        )
    except OSError as error:
        raise CalendarError(t("api.calendar.browser_failed")) from error


def open_link(url: str, opener=subprocess.Popen) -> None:
    if not allowed_link(url):
        raise CalendarError(t("api.calendar.link_unsupported"))
    launch(url, opener)


def connect(post=http_post, opener=subprocess.Popen) -> None:
    client = load_client()
    url = start_flow(client, post)
    if not trusted(url, AUTH_HOSTS):
        raise CalendarError(t("api.calendar.auth_url_invalid"))
    launch(url, opener)


def disconnect(post=http_post) -> None:
    global _access, _snapshot, _flow, _feed
    if read_prefs().get("system_uid") not in (None, "", "oauth", "disabled"):
        write_pref("system_uid", "disabled")
        return
    with _lock:
        refresh = secret_store.lookup()
        _feed = None
        if _flow is not None:
            close_flow(_flow)
            _flow = None
        _access, _snapshot = None, None
        clear_remote()
        secret_store.clear()
        secret_store.clear_ical()
    if refresh:
        try:
            post(REVOKE_URL, {"token": refresh})
        except CalendarError:
            log.warning("Google не підтвердив відкликання токена")


def read_prefs() -> dict[str, Any]:
    try:
        data = json.loads(prefs_path().read_text())
    except (FileNotFoundError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def write_pref(key: str, value: bool | str) -> None:
    with _system_lock:
        data = read_prefs()
        if key == "system_uid":
            data.pop("remote_snapshot", None)
        if key == "system_uid" and value in ("", "disabled", "oauth"):
            data.pop("system_snapshots", None)
            _system_cache.clear()
        data[key] = value
        write_prefs(data)


def write_prefs(data: dict[str, Any]) -> None:
    folder = state_dir()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as tmp:
        try:
            json.dump(data, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, prefs_path())
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def meeting_rows(snapshot: Snapshot) -> list[dict[str, Any]]:
    return [
        {
            "id": meeting.id,
            "title": meeting.title,
            "start": meeting.start.isoformat(),
            "end": meeting.end.isoformat(),
            "joinable": bool(meeting.link),
        }
        for meeting in snapshot.meetings
    ]


def feed_snapshot(url: str, get=http_text, *, fresh: bool = False) -> Snapshot:
    with _lock:
        if read_prefs().get("system_uid") not in (None, "") or url != feed_url():
            raise NotConnected(t("api.calendar.not_connected"))
        return remote_snapshot(remote_key("ical", url), lambda: fetch_feed(url, get=get), fresh)


def system_query(*args: str):
    helper = Path(__file__).with_name("system_calendar_helper.py")
    try:
        result = subprocess.run(
            ["/usr/bin/python3", "-I", str(helper), *args],
            capture_output=True,
            text=True,
            check=True,
            timeout=20,
        )
        return json.loads(result.stdout)
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        raise CalendarError(t("api.calendar.system_unavailable")) from error


def system_uids() -> list[str]:
    """Connected system calendars. The preference holds their UIDs separated by commas."""
    value = read_prefs().get("system_uid")
    if not isinstance(value, str) or value in ("oauth", "disabled"):
        return []
    return [uid for uid in value.split(",") if uid]


def one_system_snapshot(uid: str, now: datetime) -> Snapshot:
    window = ical_feed.WINDOW
    result = system_query(uid, now.isoformat(), str(window.days))
    text = "BEGIN:VCALENDAR\n" + "\n".join(result["events"]) + "\nEND:VCALENDAR"
    items = ical_feed.parse_feed(text, result["account"], now, window=window)
    return Snapshot(
        result["name"],
        [
            Meeting(
                item["id"],
                (item["summary"] or t("api.calendar.untitled"))[:200],
                item["start"],
                item["end"],
                find_link(item),
            )
            for item in items
        ],
    )


def restore_snapshot(data: dict) -> Snapshot | None:
    try:
        meetings = []
        for row in data["meetings"]:
            start = datetime.fromisoformat(row["start"])
            end = datetime.fromisoformat(row["end"])
            if start.tzinfo is None or end.tzinfo is None:
                return None
            meeting = Meeting(row["id"], row["title"], start, end, row["link"])
            if not all(isinstance(v, str) for v in (meeting.id, meeting.title)):
                return None
            if meeting.link is not None and not isinstance(meeting.link, str):
                return None
            meetings.append(meeting)
        if isinstance(data["account"], str):
            return Snapshot(data["account"], meetings)
    except (KeyError, TypeError, ValueError):
        pass
    return None


def remember_system_snapshot(uid: str, snapshot: Snapshot, saved: dict) -> None:
    _system_cache[uid] = snapshot
    saved[uid] = snapshot_data(snapshot)


def snapshot_data(snapshot: Snapshot) -> dict:
    return {
        "account": snapshot.account,
        "meetings": [
            {
                "id": m.id,
                "title": m.title,
                "start": m.start.isoformat(),
                "end": m.end.isoformat(),
                "link": m.link,
            }
            for m in snapshot.meetings
        ],
    }


def system_snapshot(uid: str, now: datetime | None = None) -> Snapshot:
    """Meetings of one or several (comma-separated) system calendars, merged by start time."""
    now = now or datetime.now(UTC)
    names: list[str] = []
    meetings: dict[str, Meeting] = {}
    failure: CalendarError | None = None
    stale: list[Meeting] = []
    with _system_lock:
        prefs = read_prefs()
        previous = prefs.get("system_snapshots", {})
        saved = previous.copy() if isinstance(previous, dict) else {}
        connected = str(prefs.get("system_uid", "")).split(",")
        for one in uid.split(","):
            if one not in connected:
                continue
            try:
                snapshot = one_system_snapshot(one, now)
            except CalendarError as error:
                log.warning("Системний календар %s недоступний", one)
                failure = error
                cached = _system_cache.get(one) or restore_snapshot(saved.get(one, {}))
                if cached:
                    names.append(cached.account)
                    stale.extend(
                        m
                        for m in cached.meetings
                        if m.end > now and m.start < now + ical_feed.WINDOW
                    )
                continue
            remember_system_snapshot(one, snapshot, saved)
            names.append(snapshot.account)
            for meeting in snapshot.meetings:
                meetings.setdefault(meeting.id, meeting)
        if saved != previous:
            prefs["system_snapshots"] = saved
            try:
                write_prefs(prefs)
            except OSError:
                log.warning("Не вдалося зберегти локальну копію системних календарів")
    if failure and not names:
        raise failure
    for meeting in stale:
        meetings.setdefault(meeting.id, meeting)
    return Snapshot(
        ", ".join(names),
        sorted(meetings.values(), key=lambda m: (m.start, m.id)),
        unavailable=t("api.calendar.system_partial") if failure else None,
    )


def available_system() -> list[dict[str, str]]:
    """System calendars that are not connected yet."""
    connected = set(system_uids())
    return [item for item in system_query() if item["uid"] not in connected]


def refresh_system() -> bool:
    """Ask GNOME's calendar server to pull new events now. Returns whether it was asked."""
    uids = system_uids()
    failure = None
    for uid in uids:
        try:
            system_query("--refresh", uid)
        except CalendarError as error:
            failure = error
    if failure:
        raise failure
    return bool(uids)


def connect_system(uid: str) -> str:
    """Connect a system calendar, keeping the system calendars connected before."""
    if "," in uid:
        raise CalendarError(t("api.calendar.bad_uid"))
    snapshot = one_system_snapshot(uid, datetime.now(UTC))
    with _lock, _system_lock:
        prefs = read_prefs()
        uids = system_uids()
        if uid not in uids:
            uids.append(uid)
        prefs.pop("remote_snapshot", None)
        prefs["system_uid"] = ",".join(uids)
        if not isinstance(prefs.get("system_snapshots"), dict):
            prefs["system_snapshots"] = {}
        remember_system_snapshot(uid, snapshot, prefs["system_snapshots"])
        write_prefs(prefs)
    return t("api.calendar.system_connected", account=snapshot.account)


def status_page(get=http_get, post=http_post, feed_get=http_text) -> dict[str, Any]:
    page: dict[str, Any] = {
        "configured": False,
        "connected": False,
        "pending": _flow is not None,
        "source": "",
        "account": "",
        "meetings": [],
        "unavailable": None,
    }
    uid = read_prefs().get("system_uid")
    if uid and uid not in ("disabled", "oauth"):
        page.update(source="system", connected=True, configured=True)
        try:
            snapshot = system_snapshot(uid)
            page.update(
                account=snapshot.account,
                meetings=meeting_rows(snapshot),
                unavailable=snapshot.unavailable,
            )
        except CalendarError as error:
            page["unavailable"] = str(error)
        return page
    if uid == "disabled":
        try:
            load_client()
            page["configured"] = True
        except NotConfigured:
            pass
        return page
    try:
        url = None if uid == "oauth" else feed_url()
    except OSError as error:
        page["unavailable"] = str(error)
        return page
    if url:
        page.update(source="ical", connected=True)
        try:
            snapshot = feed_snapshot(url, feed_get)
        except CalendarError as error:
            page["unavailable"] = str(error)
            return page
        page.update(
            account=snapshot.account,
            meetings=meeting_rows(snapshot),
            unavailable=snapshot.unavailable,
        )
        return page
    try:
        client = load_client()
    except NotConfigured as error:
        page["unavailable"] = str(error)
        return page
    page["configured"] = True
    try:
        snapshot = cached_or_fetch(client, get, post)
    except NotConnected:
        return page
    except (CalendarError, OSError) as error:
        page["connected"] = bool(_access)
        page["unavailable"] = str(error)
        return page
    page.update(
        connected=True,
        source="oauth",
        unavailable=snapshot.unavailable,
        account=snapshot.account,
        meetings=meeting_rows(snapshot),
    )
    return page


def current_snapshot(
    get=http_get, post=http_post, feed_get=http_text, *, fresh: bool = True
) -> Snapshot:
    uid = read_prefs().get("system_uid")
    if uid == "disabled":
        raise NotConnected(t("api.calendar.not_connected"))
    if uid and uid != "oauth":
        return system_snapshot(uid)
    if uid != "oauth" and (url := feed_url()):
        return feed_snapshot(url, feed_get, fresh=fresh)
    return cached_or_fetch(load_client(), get, post, fresh=fresh)


def join(
    event_id: str | None = None,
    get=http_get,
    post=http_post,
    opener=subprocess.Popen,
    feed_get=http_text,
    *,
    nearest: bool = False,
) -> str:
    snapshot = current_snapshot(get, post, feed_get)
    if event_id is None:
        if nearest:
            now = datetime.now(UTC)
            meeting = next((m for m in snapshot.meetings if m.link and m.end > now), None)
        else:
            meeting = joinable(snapshot.meetings)
        if meeting is None:
            raise CalendarError(t("api.calendar.no_meeting"))
    else:
        meeting = next((m for m in snapshot.meetings if m.id == event_id), None)
        if meeting is None or not meeting.link:
            raise CalendarError(t("api.calendar.no_link"))
    open_link(meeting.link, opener)
    return meeting.title
