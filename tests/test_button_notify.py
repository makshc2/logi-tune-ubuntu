import asyncio
import os
from pathlib import Path
from unittest.mock import Mock

import pytest

from backend import button_actions, button_map
from backend.hid import Receiver
from backend.notifications import BoltNotifications

RECEIVER = Receiver(Path("/dev/hidraw9"), Path("/sys/devices/fake"), "1-1")
ROUTES = {(RECEIVER, 1): (5, "mouse-serial")}
PRESS = "1101050000530000000000000000000000000000"
RELEASE = "1101050000000000000000000000000000000000"
ACTION = button_map.Media(code=164)


@pytest.fixture
def observer(monkeypatch):
    change = Mock()
    schedule = Mock()
    monkeypatch.setattr(button_actions, "schedule", schedule)
    monkeypatch.setattr(
        button_map,
        "action_for",
        lambda serial, cid: ACTION if (serial, cid) == ("mouse-serial", 0x53) else None,
    )

    async def create():
        notes = BoltNotifications(change)
        notes.routes = {RECEIVER: {(2, 8)}}
        notes.sync_buttons(ROUTES)
        return notes

    with asyncio.Runner() as runner:
        notes = runner.run(create())
        reader, writer = os.pipe()
        try:

            def receive(report):
                os.write(writer, bytes.fromhex(report))
                notes.receive(RECEIVER, reader)

            yield notes, receive, change, schedule, runner
        finally:
            os.close(reader)
            os.close(writer)


def test_repeated_press_and_status_routes(observer):
    notes, receive, change, schedule, _ = observer
    receive(PRESS)
    notes.sync_buttons(ROUTES)
    receive(PRESS)
    schedule.assert_called_once_with(ACTION)
    receive(RELEASE)
    receive(PRESS)
    assert schedule.call_count == 2
    change.assert_not_called()
    receive("100208005f0800")
    change.assert_called_once_with()


def test_fn3_echo_does_not_schedule(observer):
    _, receive, change, schedule, _ = observer
    receive("1101053600530300000000000000000000000000")
    schedule.assert_not_called()
    change.assert_not_called()


@pytest.mark.parametrize(
    "packet",
    [
        "1101051000530000000000000000000000000000",
        "1102050000530000000000000000000000000000",
        "1101060000530000000000000000000000000000",
        "10010500005300",
    ],
)
def test_other_function_slot_and_short_do_not_schedule(observer, packet):
    _, receive, change, schedule, _ = observer
    receive(packet)
    schedule.assert_not_called()
    change.assert_not_called()


def test_press_after_disconnect_is_not_swallowed(observer):
    notes, receive, change, schedule, runner = observer
    receive(PRESS)
    notes.set_button_routes({})
    notes.set_button_routes(ROUTES)
    runner.run(asyncio.sleep(0))
    receive(PRESS)
    assert schedule.call_count == 2
    change.assert_not_called()
