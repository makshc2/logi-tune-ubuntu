import asyncio
import json
import logging
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from . import dock_hid, google_calendar
from .i18n import t
from .usb import usb_devices

log = logging.getLogger(__name__)

REMINDER_LEAD = timedelta(minutes=5)
REMINDER_GRACE = timedelta(minutes=1)  # keep blinking after the start if Call was not pressed
REFRESH_SECONDS = 60
SYNC_SECONDS = 120

_wake: asyncio.Event | None = None
_rows: list[dict] = []
_ignore_through: datetime | None = None


def reminder_window(meetings, now, ignore_through=None):
    """Return whether to light Call and seconds until the next change or refresh."""
    active = False
    delay = REFRESH_SECONDS
    for meeting in meetings:
        if not meeting["joinable"]:
            continue
        start = datetime.fromisoformat(meeting["start"])
        ends = start + REMINDER_GRACE
        if ends <= now or (ignore_through is not None and start <= ignore_through):
            continue
        begins = start - REMINDER_LEAD
        active |= begins <= now
        boundary = begins if now < begins else start if now < start else ends
        delay = min(delay, (boundary - now).total_seconds())
    return active, delay


def upcoming_start(meetings, now, ignore_through=None):
    """Return the earliest not-yet-started joinable meeting inside the lead-up window."""
    starts = [
        start
        for meeting in meetings
        if meeting["joinable"]
        and (start := datetime.fromisoformat(meeting["start"])) > now
        and start - REMINDER_LEAD <= now
        and (ignore_through is None or start > ignore_through)
    ]
    return min(starts, default=None)


def acknowledge(now: datetime | None = None) -> None:
    """Silence the reminder for meetings already in the lead-up window (Call was pressed)."""
    global _ignore_through
    now = now or datetime.now(UTC)
    starts = [
        start
        for row in _rows
        if row["joinable"]
        and (start := datetime.fromisoformat(row["start"])) + REMINDER_GRACE > now
        and start - REMINDER_LEAD <= now
    ]
    if starts:
        _ignore_through = max(starts)
        log.info("Нагадування Call: Call натиснуто, нагадування для цієї зустрічі вимкнено.")
    if _wake is not None:
        _wake.set()


def current_rows() -> list[dict]:
    return google_calendar.meeting_rows(google_calendar.current_snapshot(fresh=False))


def sync_calendar() -> None:
    google_calendar.refresh_system()


def set_call_light(on: bool) -> None:
    docks = usb_devices("0acc")
    if not docks:
        raise dock_hid.DockHidError(t("device.dock.not_connected"))
    dock_hid.write_call_reminder(docks[0], on)


SLACK_SOUND = Path("/usr/lib/slack/resources/knock_brush.mp3")  # 0.55 s, from installed Slack
FALLBACK_SOUND = Path(__file__).with_name("sounds") / "reminder.wav"  # ≈3 s soft chime
SOUND_VOLUME = "1.5"
START_SOUND_MAX_LATE = timedelta(seconds=60)


def play_sound():
    try:
        if SLACK_SOUND.is_file():
            subprocess.run(
                ["pw-play", "--volume", SOUND_VOLUME, str(SLACK_SOUND)], check=True, timeout=10
            )
        else:
            subprocess.run(
                ["pw-play", "--volume", SOUND_VOLUME, str(FALLBACK_SOUND)], check=True, timeout=10
            )
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("Не вдалося відтворити звук нагадування: %s", error)


BROWSERS = ("chrome", "chromium", "firefox", "brave", "msedge", "opera", "vivaldi")
JOIN_POLL_SECONDS = 2


def browser_capturing(objects: list[dict]) -> bool:
    """True if a browser has a running microphone capture stream in a pw-dump listing."""
    for obj in objects:
        info = obj.get("info") or {}
        props = info.get("props") or {}
        if obj.get("type") != "PipeWire:Interface:Node" or info.get("state") != "running":
            continue
        if props.get("media.class") != "Stream/Input/Audio":
            continue
        name = f"{props.get('application.process.binary', '')} {props.get('application.name', '')}"
        if any(browser in name.lower() for browser in BROWSERS):
            return True
    return False


def meet_joined() -> bool:
    """True while a browser is capturing the microphone, i.e. a web call is in progress."""
    try:
        result = subprocess.run(["pw-dump"], capture_output=True, text=True, check=True, timeout=5)
        return browser_capturing(json.loads(result.stdout))
    except (OSError, subprocess.SubprocessError, ValueError):
        return False


async def run(
    rows=current_rows,
    light=set_call_light,
    clock=lambda: datetime.now(UTC),
    sync=sync_calendar,
    sound=play_sound,
    joined=meet_joined,
) -> None:
    """Blink Call on the dock for the lead-up to the next joinable meeting."""
    global _wake, _rows
    _wake = asyncio.Event()
    lit = False
    armed_start = None
    last_sync = float("-inf")
    loop = asyncio.get_running_loop()
    try:
        while True:
            _wake.clear()
            if loop.time() - last_sync >= SYNC_SECONDS:
                last_sync = loop.time()
                try:
                    await asyncio.to_thread(sync)
                except (google_calendar.CalendarError, OSError) as error:
                    log.debug("Нагадування Call: синхронізація календаря: %s", error)
            try:
                _rows = await asyncio.to_thread(rows)
            except (google_calendar.CalendarError, OSError) as error:
                log.debug("Нагадування Call: календар недоступний: %s", error)
                _rows = []
            now = clock()
            active, delay = reminder_window(_rows, now, _ignore_through)
            if active and await asyncio.to_thread(joined):
                acknowledge(now)
                log.info("Нагадування Call: виявлено дзвінок у браузері, нагадування вимкнено.")
                active, delay = reminder_window(_rows, now, _ignore_through)
            if active:
                delay = min(delay, JOIN_POLL_SECONDS)
            if armed_start is not None and now >= armed_start:
                missed = now - armed_start > START_SOUND_MAX_LATE
                if not missed and (_ignore_through is None or armed_start > _ignore_through):
                    await asyncio.to_thread(sound)
                    log.info(
                        "Нагадування Call: зустріч почалась, а Call не натиснуто — повторний звук."
                    )
                armed_start = None
            if active or lit:
                try:
                    await asyncio.to_thread(light, active)
                    if lit != active:
                        if active:
                            await asyncio.to_thread(sound)
                            armed_start = upcoming_start(_rows, now, _ignore_through)
                        log.info(
                            "Нагадування Call: блимання %s.", "увімкнено" if active else "вимкнено"
                        )
                    lit = active
                except (dock_hid.DockHidError, OSError) as error:
                    log.warning("Нагадування Call: не вдалося змінити підсвічування: %s", error)
            try:
                await asyncio.wait_for(_wake.wait(), max(1.0, delay))
            except TimeoutError:
                pass
    finally:
        _wake = None
        if lit:
            try:
                await asyncio.shield(asyncio.to_thread(light, False))
            except (dock_hid.DockHidError, OSError, asyncio.CancelledError):
                pass
