import asyncio
import logging
import subprocess
import time
from collections.abc import Callable
from contextlib import asynccontextmanager
from enum import StrEnum
from functools import partial
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict
from pydantic import Field as ModelField
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse

from . import (
    button_actions,
    button_map,
    camera_settings,
    dock_call,
    dock_mic_led,
    dock_reminder,
    dock_settings,
    google_calendar,
    hid_settings,
    i18n,
    language_store,
)
from .button_map import ButtonChange, ButtonsPage
from .camera import read_camera
from .dock import read_dock, repair_pcm
from .dock_hid import DockHidError
from .hid import HidError, read_inputs
from .i18n import t
from .notifications import BoltNotifications
from .preview import preview
from .readings import Status
from .settings import Change, SettingsPage

ROOT = Path(__file__).resolve().parents[1]
INPUT_TTL = 15
log = logging.getLogger(__name__)
# Show the service's own decisions (Call presses, reminder light) in the journal.
logging.basicConfig(format="%(name)s: %(message)s")
logging.getLogger("backend").setLevel(logging.INFO)


class DeviceId(StrEnum):
    dock = "dock"
    mouse = "mouse"
    keyboard = "keyboard"
    camera = "camera"


NAMES = {
    DeviceId.dock: "Logi Dock",
    DeviceId.mouse: "MX Master 3S",
    DeviceId.keyboard: "MX Keys S",
    DeviceId.camera: "C920 PRO",
}


class Field(BaseModel):
    group: str
    numeric_value: int | float | None
    key: str | None
    label: str
    value: str


class Device(BaseModel):
    id: DeviceId
    name: str
    status: Status
    unavailable: str | None
    fields: list[Field]


class RepairResult(Device):
    message: str


class Inventory(BaseModel):
    devices: list[Device]


def unavailable(device: DeviceId, message: str, status: Status = "error") -> Device:
    return Device(id=device, name=NAMES[device], status=status, unavailable=message, fields=[])


class Probe:
    def __init__(self, reader: Callable, devices: tuple[DeviceId, ...], ttl: int):
        self.reader = reader
        self.devices = devices
        self.ttl = ttl
        self.updated = float("-inf")
        self.task: asyncio.Task | None = None
        self.result = {}
        self.dirty = False

    def invalidate(self):
        self.dirty = True

    async def refresh(self):
        self.dirty = False
        try:
            readings = await asyncio.to_thread(self.reader)
            result = {}
            for device in self.devices:
                reading = readings.get(device) if len(self.devices) > 1 else readings
                result[device] = (
                    Device(id=device, **reading)
                    if reading
                    else unavailable(device, t("api.device.offline"), "offline")
                )
        except (
            OSError,
            HidError,
            subprocess.SubprocessError,
            ValueError,
            LookupError,
            TypeError,
        ) as error:
            log.warning("Помилка читання %s (%s)", ", ".join(self.devices), type(error).__name__)
            result = {
                device: unavailable(device, t("api.device.read_failed")) for device in self.devices
            }
        self.result = result
        self.updated = time.monotonic()

    def start_if_due(self):
        if self.task is None or (
            self.task.done() and (self.dirty or time.monotonic() - self.updated >= self.ttl)
        ):
            self.task = asyncio.create_task(self.refresh())
        return self.task

    def get(self, device: DeviceId):
        if device in self.result and time.monotonic() - self.updated < self.ttl + 5:
            return self.result[device]
        return unavailable(device, t("api.device.reading"), "reading")


async def watch_inputs(probe: Probe):
    while True:
        # A device notification (reconnect, wake) marks the probe dirty: re-read within a second
        # instead of waiting out the TTL, so mapped buttons are restored right after a wake.
        deadline = time.monotonic() + probe.ttl
        while (left := deadline - time.monotonic()) > 0:
            await asyncio.sleep(min(1, left))
            if probe.dirty:
                break
        await asyncio.shield(probe.start_if_due())


@asynccontextmanager
async def lifespan(app: FastAPI):
    notifications = BoltNotifications(lambda: inputs.invalidate())
    inputs = Probe(
        partial(
            read_inputs,
            subscribe=notifications.subscribe,
            subscribe_buttons=notifications.set_button_routes,
        ),
        (DeviceId.mouse, DeviceId.keyboard),
        INPUT_TTL,
    )
    probes = [
        Probe(read_dock, (DeviceId.dock,), 4),
        inputs,
        Probe(read_camera, (DeviceId.camera,), 5),
    ]
    app.state.probes = {device: probe for probe in probes for device in probe.devices}
    # The first scan diverts the mapped buttons, so the keyboard that replays their actions
    # must exist before it, not only once someone opens the buttons page.
    button_actions.ensure_keyboard()
    for probe in probes:
        probe.start_if_due()
    watcher = asyncio.create_task(watch_inputs(inputs))
    listener = asyncio.create_task(dock_call.listen())
    reminder = asyncio.create_task(dock_reminder.run())
    mic_led = asyncio.create_task(dock_mic_led.run_sync())
    try:
        yield
    finally:
        watcher.cancel()
        listener.cancel()
        reminder.cancel()
        mic_led.cancel()
        await asyncio.gather(watcher, listener, reminder, mic_led, return_exceptions=True)
        try:
            outcomes = await asyncio.gather(
                *(probe.task for probe in probes if probe.task), return_exceptions=True
            )
            for outcome in outcomes:
                if isinstance(outcome, Exception):
                    log.warning("Помилка читання під час зупинки: %s", outcome)
        finally:
            try:
                await asyncio.to_thread(button_map.clear_nondefault)
            finally:
                try:
                    button_actions.close_keyboard()
                finally:
                    notifications.close()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost"])


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    if request.method == "PUT" and request.url.path.endswith("/buttons"):
        return JSONResponse({"detail": t("api.button.invalid")}, status_code=400)
    return await request_validation_exception_handler(request, error)


@app.get("/api/devices")
async def devices(request: Request) -> Inventory:
    probes = request.app.state.probes
    await asyncio.wait({probe.start_if_due() for probe in probes.values()}, timeout=1)
    return Inventory(devices=[probes[device].get(device) for device in NAMES])


class JoinRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str | None = ModelField(default=None, max_length=1024)


class FeedAddress(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    url: str = ModelField(max_length=1024)


async def calendar_action(action, request, *args):
    require_panel(request)
    try:
        message = await asyncio.to_thread(action, *args)
        return {"unavailable": None, "message": message}
    except (google_calendar.CalendarError, OSError) as error:
        return {"unavailable": str(error)}


@app.get("/api/calendar")
async def calendar_page():
    return await asyncio.to_thread(google_calendar.status_page)


@app.post("/api/calendar/connect")
async def calendar_connect(request: Request):
    def start():
        google_calendar.connect()
        return t("api.calendar.sign_in_pending")

    return await calendar_action(start, request)


class SystemCalendarRequest(BaseModel):
    uid: str = ModelField(min_length=1, max_length=256)


@app.get("/api/calendar/system")
async def calendar_system_list():
    try:
        return {"calendars": await asyncio.to_thread(google_calendar.available_system)}
    except google_calendar.CalendarError as error:
        return {"unavailable": str(error)}


@app.post("/api/calendar/system")
async def calendar_system_connect(body: SystemCalendarRequest, request: Request):
    return await calendar_action(google_calendar.connect_system, request, body.uid)


@app.post("/api/calendar/ical")
async def calendar_ical(body: FeedAddress, request: Request):
    def start():
        google_calendar.connect_feed(body.url)
        return t("api.calendar.ical_connected")

    return await calendar_action(start, request)


@app.post("/api/calendar/disconnect")
async def calendar_disconnect(request: Request):
    def stop():
        google_calendar.disconnect()
        return t("api.calendar.disconnected")

    return await calendar_action(stop, request)


@app.post("/api/calendar/join")
async def calendar_join(body: JoinRequest, request: Request):
    def start():
        return t("api.calendar.joined", title=google_calendar.join(body.id))

    return await calendar_action(start, request)


class LanguageChange(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    preference: Literal["auto", "uk", "en"]


def language_state():
    return {
        "preference": language_store.load_preference(),
        "language": i18n.current_language(),
        "supported": list(i18n.SUPPORTED),
    }


@app.get("/api/language")
async def language_get():
    return language_state()


@app.put("/api/language")
async def language_put(body: LanguageChange, request: Request):
    require_panel(request)
    i18n.set_preference(body.preference)
    for probe in {id(p): p for p in request.app.state.probes.values()}.values():
        probe.invalidate()
    return language_state()


@app.get("/api/{device}")
async def page(device: DeviceId, request: Request) -> Device:
    probe = request.app.state.probes[device]
    await asyncio.wait({probe.start_if_due()}, timeout=1)
    return probe.get(device)


def require_panel(request: Request):
    origin = request.headers.get("origin")
    if request.headers.get("X-Logi-Request") != "1" or (
        origin and origin != str(request.base_url).rstrip("/")
    ):
        raise HTTPException(403, t("api.panel_only"))


@app.post("/api/dock/repair-pcm")
async def repair(request: Request) -> RepairResult:
    require_panel(request)
    result = await asyncio.to_thread(repair_pcm)
    request.app.state.probes[DeviceId.dock].invalidate()
    return RepairResult(id=DeviceId.dock, **result)


def change_error(error):
    if isinstance(error, PermissionError):
        return t("api.device.permission")
    if isinstance(error, (ValueError, HidError, DockHidError)):
        return str(error)
    return t("api.device.busy")


async def settings_page(device, request, change=None):
    probe = request.app.state.probes[device]
    if device in (DeviceId.mouse, DeviceId.keyboard):
        reader = partial(hid_settings.settings, device.value)
    else:
        reader = dock_settings.settings if device == DeviceId.dock else camera_settings.settings
    try:
        if device in (DeviceId.mouse, DeviceId.keyboard):
            await asyncio.shield(probe.start_if_due())
        controls = await asyncio.to_thread(reader, change)
        return SettingsPage(controls=controls)
    except (ValueError, HidError, OSError, subprocess.SubprocessError) as error:
        return SettingsPage(unavailable=change_error(error))
    finally:
        if change:
            probe.invalidate()


@app.get("/api/{device}/settings")
async def settings(device: DeviceId, request: Request) -> SettingsPage:
    return await settings_page(device, request)


@app.put("/api/{device}")
async def write_setting(device: DeviceId, change: Change, request: Request) -> SettingsPage:
    require_panel(request)
    return await settings_page(device, request, change)


async def buttons_page(device: DeviceId, request: Request, change: ButtonChange | None = None):
    if device not in (DeviceId.mouse, DeviceId.keyboard):
        raise HTTPException(404, t("api.button.no_buttons"))
    probe = request.app.state.probes[device]
    await asyncio.shield(probe.start_if_due())
    try:
        return await asyncio.to_thread(button_map.page, device.value, change)
    except button_map.UnsupportedControl as error:
        raise HTTPException(400, str(error)) from error


@app.get("/api/{device}/buttons")
async def buttons(device: DeviceId, request: Request) -> ButtonsPage:
    return await buttons_page(device, request)


@app.put("/api/{device}/buttons")
async def write_button(device: DeviceId, body: ButtonChange, request: Request) -> ButtonsPage:
    require_panel(request)
    return await buttons_page(device, request, body)


@app.get("/api/camera/stream")
async def stream(request: Request):
    require_panel(request)
    if request.headers.get("accept") == "application/octet-stream":
        return await preview("application/octet-stream")
    return await preview()


class DockName(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    name: str = ModelField(min_length=1, max_length=64)


@app.put("/api/dock/name")
async def rename_dock(body: DockName, request: Request):
    require_panel(request)
    try:
        name = await asyncio.to_thread(dock_settings.rename, body.name)
        return {"unavailable": None, "message": t("api.dock.renamed", name=name)}
    except (ValueError, OSError) as error:
        return {"unavailable": change_error(error)}
    finally:
        request.app.state.probes[DeviceId.dock].invalidate()


@app.post("/api/dock/test-sound")
async def test_sound(request: Request):
    require_panel(request)
    try:
        await asyncio.to_thread(dock_settings.settings, test=True)
        return {
            "unavailable": None,
            "message": t("api.dock.test_sound_done"),
        }
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        return {"unavailable": change_error(error)}
    finally:
        request.app.state.probes[DeviceId.dock].invalidate()


@app.post("/api/dock/test-microphone")
async def test_microphone(request: Request):
    require_panel(request)
    try:
        peak = await asyncio.to_thread(dock_settings.test_microphone)
        return {"unavailable": None, "message": t("api.dock.microphone_ok", peak=peak)}
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        return {"unavailable": change_error(error)}


@app.post("/api/camera/reset")
async def reset_camera(request: Request) -> SettingsPage:
    require_panel(request)
    try:
        controls = await asyncio.to_thread(camera_settings.reset_defaults)
        return SettingsPage(controls=controls)
    except (ValueError, HidError, OSError, subprocess.SubprocessError) as error:
        return SettingsPage(unavailable=change_error(error))
    finally:
        request.app.state.probes[DeviceId.camera].invalidate()


@app.get("/docs/capture-dock.md")
def capture_instructions():
    return FileResponse(ROOT / "docs" / "capture-dock.md", media_type="text/plain; charset=utf-8")


@app.get("/docs/dock-protocol.md")
def protocol_description():
    return FileResponse(ROOT / "docs" / "dock-protocol.md", media_type="text/plain; charset=utf-8")


class UiFiles(StaticFiles):
    """Файли з хешем в імені кешуються браузером; index.html завжди перевіряється заново."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        if not path.startswith("assets/"):
            response.headers["Cache-Control"] = "no-cache"
        return response


frontend = ROOT / "frontend" / "dist"
if (frontend / "index.html").is_file():
    app.mount("/", UiFiles(directory=frontend, html=True), name="ui")
else:

    @app.get("/")
    def missing_ui():
        return PlainTextResponse(t("api.ui.missing"), status_code=503)
