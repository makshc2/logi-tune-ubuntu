import asyncio
import json
import re
import subprocess

from anyio import CancelScope
from fastapi.responses import JSONResponse, StreamingResponse

from .camera import capture_node
from .camera_settings import camera_usb
from .dock import run


def source_name():
    with capture_node(camera_usb()) as (_, path):
        for obj in json.loads(run("pw-dump")):
            props = (obj.get("info") or {}).get("props") or {}
            if (
                props.get("media.class") == "Video/Source"
                and props.get("device.vendor.id") == "0x046d"
                and props.get("device.product.id") == "0x08e5"
                and props.get("api.v4l2.path") == str(path)
            ):
                return props["node.name"]
    raise ValueError("Спільний відеовузол C920 у PipeWire недоступний.")


async def stop(process):
    if process.returncode is None:
        try:
            process.terminate()
        except ProcessLookupError:
            pass
    try:
        await asyncio.wait_for(process.communicate(), 2)
    except TimeoutError:
        if process.returncode is None:
            process.kill()
        await process.communicate()


async def frame(reader):
    header = await reader.readuntil(b"\r\n\r\n")
    size = re.search(rb"Content-Length: (\d+)\r\n", header)
    if not size or not 0 < int(size[1]) < 2_000_000:
        raise ValueError("Некоректний відеокадр.")
    jpeg = await reader.readexactly(int(size[1]))
    return header + jpeg


class CameraStream(StreamingResponse):
    def __init__(self, frames, process, media_type):
        super().__init__(
            frames,
            media_type=media_type,
            headers={"Cache-Control": "no-store"},
        )
        self.process = process

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            with CancelScope(shield=True):
                await stop(self.process)


async def preview(media_type="multipart/x-mixed-replace; boundary=logiframe"):
    process = None
    try:
        name = await asyncio.to_thread(source_name)
        process = await asyncio.create_subprocess_exec(
            "gst-launch-1.0",
            "-q",
            "pipewiresrc",
            f"target-object={name}",
            "stream-properties=props,media.role=Camera,node.dont-fallback=true,node.dont-reconnect=true",
            "client-name=LogiTuneUbuntu",
            "on-disconnect=error",
            "!",
            "video/x-raw,width=640,height=480",
            "!",
            "videorate",
            "drop-only=true",
            "skip-to-first=true",
            "!",
            "video/x-raw,framerate=15/1",
            "!",
            "videoconvert",
            "!",
            "jpegenc",
            "quality=80",
            "!",
            "multipartmux",
            "boundary=logiframe",
            "!",
            "fdsink",
            "fd=1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        first = await asyncio.wait_for(frame(process.stdout), 5)
    except asyncio.CancelledError:
        if process:
            await stop(process)
        raise
    except (
        OSError,
        ValueError,
        EOFError,
        subprocess.SubprocessError,
        asyncio.LimitOverrunError,
        TimeoutError,
    ) as error:
        if process:
            await stop(process)
        message = (
            str(error)
            if isinstance(error, ValueError)
            else "C920 зайнята іншою програмою або відеопотік недоступний."
        )
        return JSONResponse({"unavailable": message})

    async def frames():
        try:
            yield first
            while True:
                yield await asyncio.wait_for(frame(process.stdout), 4)
        except (TimeoutError, EOFError, ValueError, asyncio.LimitOverrunError):
            return

    return CameraStream(frames(), process, media_type)
