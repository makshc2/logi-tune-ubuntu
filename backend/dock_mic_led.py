import asyncio
import logging
import os
import subprocess
from pathlib import Path

from . import dock_hid
from .dock import audio_graph, run
from .dock_reminder import browser_capturing
from .usb import usb_devices

log = logging.getLogger(__name__)

POLL_SECONDS = 2
# Meet writes its own state to the LED on join and on every mute click and does not know about
# the system mute, so the system state is re-asserted this often even when nothing changed.
REFRESH_SECONDS = 5
DISABLE_VARIABLE = "LOGI_TUNE_NO_MIC_LED_SYNC"


def mic_state(usb: Path) -> tuple[bool, bool]:
    """Return (in a call, system mute) for the dock microphone."""
    card, objects = audio_graph(usb)
    source = next(
        item
        for item in objects
        if item.get("type") == "PipeWire:Interface:Node"
        and item["info"]["props"].get("device.id") == card["id"]
        and item["info"]["props"].get("media.class") == "Audio/Source"
    )
    return browser_capturing(objects), "[MUTED]" in run("wpctl", "get-volume", str(source["id"]))


def write_leds(usb: Path, off_hook: bool, mute: bool) -> None:
    dock_hid.write_telephony_leds(usb, off_hook, mute)


async def sync(read=mic_state, write=write_leds, docks=lambda: usb_devices("0acc")) -> None:
    """Keep the dock mic LED equal to the system mute state of the dock microphone."""
    loop = asyncio.get_running_loop()
    last = None
    last_write = float("-inf")
    warned = False
    while True:
        try:
            found = docks()
            if not found:
                last = None
            else:
                state = await asyncio.to_thread(read, found[0])
                if state != last or loop.time() - last_write >= REFRESH_SECONDS:
                    await asyncio.to_thread(write, found[0], *state)
                    if state != last:
                        log.info(
                            "Індикатор мікрофона дока: %s.", "вимкнено" if state[1] else "увімкнено"
                        )
                    last, last_write = state, loop.time()
            warned = False
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, StopIteration) as error:
            last = None
            if not warned:
                log.warning("Індикатор мікрофона дока: %s", error)
                warned = True
        await asyncio.sleep(POLL_SECONDS)


async def run_sync() -> None:
    if os.environ.get(DISABLE_VARIABLE):
        log.info("Синхронізацію індикатора мікрофона вимкнено (%s).", DISABLE_VARIABLE)
        return
    await sync()
