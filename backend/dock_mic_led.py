import asyncio
import json
import logging
import os
import subprocess
from pathlib import Path

from . import dock_hid
from .dock import audio_graph, run
from .usb import usb_devices

log = logging.getLogger(__name__)

# PipeWire changes are pushed by `pw-mon`, so an idle service wakes only for the refresh below.
# If pw-mon is unavailable the loop falls back to polling at these (slower) intervals.
POLL_SECONDS = (
    1  # one small `pw-dump <node>` per poll: ~12 ms of CPU, mute change reaches the LED in <1 s
)
SOURCE_REFRESH_SECONDS = 60  # full pw-dump to find the dock microphone node again
# Meet writes its own state to the LED on join and on every mute click and does not know about
# the system mute, so the system state is re-asserted this often even when nothing changed...
REFRESH_SECONDS = 3
# ...and in quick succession right after a call starts, when Meet writes its initial state.
JOIN_REASSERT = (0.5, 1.5, 3.0)
DISABLE_VARIABLE = "LOGI_TUNE_NO_MIC_LED_SYNC"


def find_source(usb: Path) -> int:
    """Return the PipeWire node id of the dock microphone."""
    card, objects = audio_graph(usb)
    return next(
        item["id"]
        for item in objects
        if item.get("type") == "PipeWire:Interface:Node"
        and item["info"]["props"].get("device.id") == card["id"]
        and item["info"]["props"].get("media.class") == "Audio/Source"
    )


def read_state(source: int) -> tuple[bool, bool]:
    """Return (microphone in use, system mute) of a source node from one small pw-dump."""
    node = next(
        item
        for item in json.loads(run("pw-dump", str(source)))
        if item.get("type") == "PipeWire:Interface:Node"
        and item["info"]["props"].get("media.class") == "Audio/Source"
    )
    props = node["info"]["params"].get("Props", [])
    muted = next((item["mute"] for item in props if "mute" in item), False)
    return node["info"]["state"] == "running", bool(muted)


def write_leds(usb: Path, off_hook: bool, mute: bool) -> None:
    dock_hid.write_telephony_leds(usb, off_hook, mute)


async def sync(
    find=find_source, read=read_state, write=write_leds, docks=lambda: usb_devices("0acc")
) -> None:
    """Keep the dock mic LED equal to the system mute state of the dock microphone."""
    loop = asyncio.get_running_loop()
    last = None
    last_write = float("-inf")
    source = None
    found_at = float("-inf")
    in_call = False
    burst: list[float] = []
    warned = False
    while True:
        try:
            found = docks()
            if not found:
                last = source = None
            else:
                if source is None or loop.time() - found_at >= SOURCE_REFRESH_SECONDS:
                    source = await asyncio.to_thread(find, found[0])
                    found_at = loop.time()
                joined, muted = await asyncio.to_thread(read, source)
                if joined and not in_call:
                    burst = [loop.time() + delay for delay in JOIN_REASSERT]
                in_call = joined
                state = (joined, muted)
                now = loop.time()
                due = bool(burst) and burst[0] <= now
                burst = [at for at in burst if at > now]
                if due or state != last or now - last_write >= REFRESH_SECONDS:
                    await asyncio.to_thread(write, found[0], *state)
                    if last is None or muted != last[1]:
                        log.info(
                            "Індикатор мікрофона дока: %s.", "вимкнено" if muted else "увімкнено"
                        )
                    last, last_write = state, loop.time()
            warned = False
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, StopIteration) as error:
            last = source = None
            if not warned:
                log.warning("Індикатор мікрофона дока: %s", error)
                warned = True
        await asyncio.sleep(POLL_SECONDS)


async def run_sync() -> None:
    if os.environ.get(DISABLE_VARIABLE):
        log.info("Синхронізацію індикатора мікрофона вимкнено (%s).", DISABLE_VARIABLE)
        return
    await sync()
