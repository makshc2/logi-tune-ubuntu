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

POLL_SECONDS = 0.5  # mute is one cheap wpctl call, so a change reaches the LED within ~0.5 s
SCAN_EVERY = 2  # polls between full pw-dump scans (finds the source node and a running call)
# Meet writes its own state to the LED on join and on every mute click and does not know about
# the system mute, so the system state is re-asserted this often even when nothing changed...
REFRESH_SECONDS = 3
# ...and in quick succession right after a call starts, when Meet writes its initial state.
JOIN_REASSERT = (0.3, 0.8, 1.5, 3.0)
DISABLE_VARIABLE = "LOGI_TUNE_NO_MIC_LED_SYNC"


def scan(usb: Path) -> tuple[int, bool]:
    """Return the dock microphone node id and whether a browser call is capturing audio."""
    card, objects = audio_graph(usb)
    source = next(
        item
        for item in objects
        if item.get("type") == "PipeWire:Interface:Node"
        and item["info"]["props"].get("device.id") == card["id"]
        and item["info"]["props"].get("media.class") == "Audio/Source"
    )
    return source["id"], browser_capturing(objects)


def read_mute(source: int) -> bool:
    return "[MUTED]" in run("wpctl", "get-volume", str(source))


def write_leds(usb: Path, off_hook: bool, mute: bool) -> None:
    dock_hid.write_telephony_leds(usb, off_hook, mute)


async def sync(
    scan=scan, read_mute=read_mute, write=write_leds, docks=lambda: usb_devices("0acc")
) -> None:
    """Keep the dock mic LED equal to the system mute state of the dock microphone."""
    loop = asyncio.get_running_loop()
    last = None
    last_write = float("-inf")
    source = None
    in_call = False
    burst: list[float] = []
    warned = False
    tick = 0
    while True:
        try:
            found = docks()
            if not found:
                last = source = None
            else:
                if source is None or tick % SCAN_EVERY == 0:
                    source, joined = await asyncio.to_thread(scan, found[0])
                    if joined and not in_call:
                        burst = [loop.time() + delay for delay in JOIN_REASSERT]
                    in_call = joined
                state = (in_call, await asyncio.to_thread(read_mute, source))
                now = loop.time()
                due = bool(burst) and burst[0] <= now
                burst = [at for at in burst if at > now]
                if due or state != last or now - last_write >= REFRESH_SECONDS:
                    await asyncio.to_thread(write, found[0], *state)
                    if state[1] != (last or (False, state[1]))[1]:
                        log.info(
                            "Індикатор мікрофона дока: %s.", "вимкнено" if state[1] else "увімкнено"
                        )
                    last, last_write = state, loop.time()
            warned = False
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, StopIteration) as error:
            last = source = None
            if not warned:
                log.warning("Індикатор мікрофона дока: %s", error)
                warned = True
        tick += 1
        await asyncio.sleep(POLL_SECONDS)


async def run_sync() -> None:
    if os.environ.get(DISABLE_VARIABLE):
        log.info("Синхронізацію індикатора мікрофона вимкнено (%s).", DISABLE_VARIABLE)
        return
    await sync()
