import asyncio
import os
import socket
from contextlib import suppress

from backend import dock_call


def test_listener_opens_nearest_once_for_call(monkeypatch):
    async def check():
        loop = asyncio.get_running_loop()
        opened = asyncio.Event()
        calls = []

        def join(*, nearest):
            calls.append(nearest)
            loop.call_soon_threadsafe(opened.set)

        sender, receiver = socket.socketpair(type=socket.SOCK_DGRAM)
        with sender, receiver:
            monkeypatch.setattr(dock_call, "usb_devices", lambda product: ["dock"])
            monkeypatch.setattr(dock_call, "hidraw_path", lambda device: receiver.fileno())
            monkeypatch.setattr(dock_call, "call_light_index", lambda usb: 12)
            monkeypatch.setattr(dock_call.os, "open", lambda fd, flags: os.dup(fd))
            monkeypatch.setattr(dock_call.google_calendar, "join", join)
            listener = asyncio.create_task(dock_call.listen())
            try:
                await asyncio.sleep(0.05)
                # Meet camera poll, video button, telephony, in-call hang-up: not a Call press
                for packet in ("04020102", "04020101", "0301", "011104000c0004"):
                    sender.send(bytes.fromhex(packet))
                await asyncio.sleep(0.1)
                assert calls == []
                for packet in ("011104000c0000", "011104000c0000"):
                    sender.send(bytes.fromhex(packet))
                await asyncio.wait_for(opened.wait(), 1)
                await asyncio.sleep(0.02)
                assert calls == [True]
            finally:
                listener.cancel()
                with suppress(asyncio.CancelledError):
                    await listener

    asyncio.run(check())


def test_reminder_boundaries_and_joinable_filter():
    from datetime import UTC, datetime, timedelta

    from backend.dock_reminder import reminder_window

    start = datetime(2026, 12, 7, 9, 45, tzinfo=UTC)
    rows = [{"start": start.isoformat(), "joinable": True}]
    assert reminder_window(rows, start - timedelta(minutes=5, seconds=1)) == (False, 1)
    assert reminder_window(rows, start - timedelta(minutes=5)) == (True, 60)
    assert reminder_window(rows, start - timedelta(seconds=4)) == (True, 4)
    assert reminder_window(rows, start) == (True, 60)
    assert reminder_window(rows, start + timedelta(seconds=45)) == (True, 15)
    assert reminder_window(rows, start + timedelta(minutes=1)) == (False, 60)
    rows[0]["joinable"] = False
    assert reminder_window(rows, start - timedelta(minutes=2)) == (False, 60)


def test_call_press_silences_reminder_and_run_lights_then_clears(monkeypatch):
    from datetime import UTC, datetime, timedelta

    from backend import dock_reminder

    async def check():
        start = datetime(2026, 12, 7, 9, 45, tzinfo=UTC)
        now = [start - timedelta(minutes=5)]
        rows = [{"id": "a", "start": start.isoformat(), "joinable": True}]
        sounds = []
        states = []
        changed = asyncio.Event()
        loop = asyncio.get_running_loop()

        def light(on):
            states.append(on)
            loop.call_soon_threadsafe(changed.set)

        task = asyncio.create_task(
            dock_reminder.run(
                lambda: rows,
                light,
                lambda: now[0],
                lambda: None,
                lambda: sounds.append(True),
                lambda: False,
            )
        )
        try:
            await asyncio.wait_for(changed.wait(), 1)
            assert states == [True]
            changed.clear()
            dock_reminder.acknowledge(now[0])
            await asyncio.wait_for(changed.wait(), 1)
            assert states == [True, False]
            await asyncio.sleep(0.05)
            assert sounds == [True]
            assert states == [True, False]
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            dock_reminder._ignore_through = None

    asyncio.run(check())


def test_reminder_ignores_acknowledged_meetings():
    from datetime import UTC, datetime, timedelta

    from backend.dock_reminder import reminder_window

    start = datetime(2026, 12, 7, 9, 45, tzinfo=UTC)
    rows = [{"start": start.isoformat(), "joinable": True}]
    now = start - timedelta(minutes=5)
    assert reminder_window(rows, now, ignore_through=start)[0] is False
    later = start + timedelta(minutes=30)
    rows.append({"start": later.isoformat(), "joinable": True})
    assert reminder_window(rows, later - timedelta(minutes=5), ignore_through=start)[0] is True


def test_system_calendar_is_refreshed_through_the_helper(monkeypatch):
    from backend import google_calendar

    calls = []
    monkeypatch.setattr(google_calendar, "system_query", lambda *args: calls.append(args))
    for uid, expected in (("oauth", False), ("disabled", False), (None, False), ("work", True)):
        monkeypatch.setattr(google_calendar, "read_prefs", lambda uid=uid: {"system_uid": uid})
        assert google_calendar.refresh_system() is expected
    assert calls == [("--refresh", "work")]


def test_second_sound_at_meeting_start_only_if_call_not_pressed():
    from datetime import UTC, datetime, timedelta

    from backend import dock_reminder

    async def scenario(press_call):
        start = datetime(2026, 12, 7, 9, 45, tzinfo=UTC)
        now = [start - timedelta(minutes=5)]
        rows = [{"id": "a", "start": start.isoformat(), "joinable": True}]
        sounds = []
        states = []
        changed = asyncio.Event()
        loop = asyncio.get_running_loop()

        def light(on):
            states.append(on)
            loop.call_soon_threadsafe(changed.set)

        task = asyncio.create_task(
            dock_reminder.run(
                lambda: rows,
                light,
                lambda: now[0],
                lambda: None,
                lambda: sounds.append(True),
                lambda: False,
            )
        )
        try:
            await asyncio.wait_for(changed.wait(), 1)
            changed.clear()
            if press_call:
                dock_reminder.acknowledge(now[0])
            else:
                now[0] = start
                dock_reminder._wake.set()
                await asyncio.sleep(0.1)
                assert False not in states  # still blinking after the start
                assert sounds == [True, True]
                now[0] = start + timedelta(minutes=1)
                dock_reminder._wake.set()
            await asyncio.wait_for(changed.wait(), 1)
            await asyncio.sleep(0.05)
            assert states[-1] is False
            return sounds
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            dock_reminder._ignore_through = None

    assert asyncio.run(scenario(False)) == [True, True]
    assert asyncio.run(scenario(True)) == [True]


def test_browser_call_silences_reminder_and_second_sound():
    from datetime import UTC, datetime, timedelta

    from backend import dock_reminder

    async def check():
        start = datetime(2026, 12, 7, 9, 45, tzinfo=UTC)
        now = [start - timedelta(minutes=5)]
        rows = [{"id": "a", "start": start.isoformat(), "joinable": True}]
        sounds, states, in_call = [], [], [False]
        changed = asyncio.Event()
        loop = asyncio.get_running_loop()

        def light(on):
            states.append(on)
            loop.call_soon_threadsafe(changed.set)

        task = asyncio.create_task(
            dock_reminder.run(
                lambda: rows,
                light,
                lambda: now[0],
                lambda: None,
                lambda: sounds.append(True),
                lambda: in_call[0],
            )
        )
        try:
            await asyncio.wait_for(changed.wait(), 1)
            changed.clear()
            in_call[0] = True
            now[0] = start
            dock_reminder._wake.set()
            await asyncio.wait_for(changed.wait(), 1)
            await asyncio.sleep(0.05)
            assert states[-1] is False
            assert sounds == [True]
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
            dock_reminder._ignore_through = None

    asyncio.run(check())


def test_meet_joined_detects_running_browser_capture(monkeypatch):
    import json
    from types import SimpleNamespace

    from backend import dock_reminder

    def node(binary, state="running", media="Stream/Input/Audio"):
        return {
            "type": "PipeWire:Interface:Node",
            "info": {
                "state": state,
                "props": {"media.class": media, "application.process.binary": binary},
            },
        }

    def stub(nodes):
        monkeypatch.setattr(
            dock_reminder.subprocess,
            "run",
            lambda *a, **k: SimpleNamespace(stdout=json.dumps(nodes)),
        )

    stub([node("chrome")])
    assert dock_reminder.meet_joined()
    stub([node("chrome", state="idle"), node("chrome", media="Stream/Output/Audio"), node("zoom")])
    assert not dock_reminder.meet_joined()


def test_telephony_led_report_matches_meet_capture():
    from backend import dock_protocol

    assert dock_protocol.encode_telephony_leds(False, False) == bytes.fromhex("030000")
    assert dock_protocol.encode_telephony_leds(True, False) == bytes.fromhex("030100")
    assert dock_protocol.encode_telephony_leds(False, True) == bytes.fromhex("030200")
    assert dock_protocol.encode_telephony_leds(True, True) == bytes.fromhex("030300")


def test_mic_led_follows_system_mute_and_reasserts(monkeypatch):
    from backend import dock_mic_led

    async def check():
        state = {"muted": False, "joined": False}
        writes = []
        monkeypatch.setattr(dock_mic_led, "POLL_SECONDS", 0.01)
        monkeypatch.setattr(dock_mic_led, "REFRESH_SECONDS", 0.2)
        monkeypatch.setattr(dock_mic_led, "JOIN_REASSERT", (0.03, 0.06))
        task = asyncio.create_task(
            dock_mic_led.sync(
                scan=lambda usb: (7, state["joined"]),
                read_mute=lambda source: state["muted"],
                write=lambda usb, off_hook, mute: writes.append((off_hook, mute)),
                docks=lambda: ["dock"],
            )
        )
        try:
            await asyncio.sleep(0.05)
            assert writes == [(False, False)]  # steady state: one write, not one per poll
            state["muted"] = True
            await asyncio.sleep(0.05)
            assert writes[-1] == (False, True) and len(writes) == 2  # a change is written at once
            state["joined"] = True
            await asyncio.sleep(0.15)  # Meet joins: initial write, then quick re-asserts
            joined = [w for w in writes if w == (True, True)]
            assert len(joined) >= 3
            before = len(writes)
            await asyncio.sleep(0.5)  # Meet may overwrite the LED: system state returns
            assert len(writes) > before and set(writes[before:]) == {(True, True)}
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(check())


def test_mic_led_survives_read_errors_and_missing_dock(monkeypatch):
    from backend import dock_mic_led

    async def check():
        calls = []

        def scan(usb):
            raise OSError("pw-dump")

        monkeypatch.setattr(dock_mic_led, "POLL_SECONDS", 0.01)
        task = asyncio.create_task(
            dock_mic_led.sync(scan=scan, write=lambda *a: calls.append(a), docks=lambda: ["dock"])
        )
        try:
            await asyncio.sleep(0.05)
            assert not task.done() and not calls
        finally:
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task

    asyncio.run(check())
