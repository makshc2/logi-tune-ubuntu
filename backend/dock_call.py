import asyncio
import logging
import os

from . import dock_protocol, dock_reminder, google_calendar
from .dock_hid import call_light_index, hidraw_path
from .usb import usb_devices

log = logging.getLogger(__name__)

REPEAT_SECONDS = 1


async def listen():
    """Open the nearest meeting when Call is pressed on the dock outside a call."""
    loop = asyncio.get_running_loop()
    opening = None
    last_press = float("-inf")

    async def open_meeting():
        try:
            await asyncio.to_thread(google_calendar.join, nearest=True)
            log.info("Кнопка Call: відкрито зустріч.")
        except (google_calendar.CalendarError, OSError) as error:
            log.warning("Кнопка Call: %s", error)

    def receive(fd, index, disconnected):
        nonlocal opening, last_press
        try:
            report = os.read(fd, 256)
        except BlockingIOError:
            return
        except OSError:
            report = b""
        if not report:
            disconnected.set()
            return
        if not dock_protocol.is_call_press(report, index):
            return
        dock_reminder.acknowledge()
        now = loop.time()
        if now - last_press >= REPEAT_SECONDS and (opening is None or opening.done()):
            opening = asyncio.create_task(open_meeting())
        last_press = now

    try:
        while True:
            try:
                docks = usb_devices("0acc")
                index = await asyncio.to_thread(call_light_index, docks[0]) if docks else None
                if index is not None:
                    fd = os.open(hidraw_path(docks[0]), os.O_RDONLY | os.O_NONBLOCK)
                    try:
                        disconnected = asyncio.Event()
                        loop.add_reader(fd, receive, fd, index, disconnected)
                        await disconnected.wait()
                    finally:
                        loop.remove_reader(fd)
                        os.close(fd)
            except OSError:
                pass
            await asyncio.sleep(3)
    finally:
        if opening is not None:
            await opening
