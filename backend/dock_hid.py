import logging
import os
import select
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import NamedTuple

from . import dock_protocol as protocol
from .i18n import t
from .usb import attribute, nodes_for

log = logging.getLogger(__name__)

_hid_lock = threading.Lock()
REPLY_TIMEOUT = 1.5
INTERFACE_SUFFIX = ":1.3"


class DockInfo(NamedTuple):
    name: str
    serial: str
    firmware: str
    equalizer: protocol.Equalizer


class DockHidError(OSError):
    pass


def hidraw_path(usb: Path) -> Path:
    for node in nodes_for("hidraw", usb):
        if INTERFACE_SUFFIX in str(node.resolve()):
            return Path("/dev") / node.name
    raise DockHidError(t("device.dock.hid.unavailable"))


@contextmanager
def open_dock(usb: Path):
    path = hidraw_path(usb)
    with _hid_lock:
        try:
            fd = os.open(path, os.O_RDWR | os.O_NONBLOCK)
        except PermissionError as error:
            raise DockHidError(t("device.dock.hid.denied")) from error
        except OSError as error:
            raise DockHidError(t("device.dock.hid.open_failed")) from error
        try:
            yield fd
        finally:
            os.close(fd)


def drain(fd: int) -> None:
    while select.select([fd], [], [], 0)[0]:
        try:
            os.read(fd, 256)
        except BlockingIOError:
            return


def transact(fd: int, frame: bytes, index: int, function: int) -> bytes:
    drain(fd)
    log.debug("запит дока: %s", frame.hex())
    os.write(fd, frame)
    deadline = time.monotonic() + REPLY_TIMEOUT
    while (left := deadline - time.monotonic()) > 0:
        if not select.select([fd], [], [], left)[0]:
            break
        try:
            data = os.read(fd, 256)
        except BlockingIOError:
            continue
        log.debug("відповідь дока: %s", data.hex())
        try:
            reply = protocol.decode_frame(data)
        except protocol.DockProtocolError:
            continue
        if protocol.is_reply(reply, index, function):
            return reply.params
    raise DockHidError(t("device.dock.hid.no_reply"))


def feature_index(fd: int, feature: int) -> int:
    params = transact(
        fd, protocol.encode_feature_lookup(feature), protocol.ROOT_INDEX, protocol.FUNCTION_GET
    )
    try:
        return protocol.decode_feature_index(params)
    except protocol.DockProtocolError as error:
        raise DockHidError(str(error)) from error


def request(fd: int, index: int, function: int, params: bytes = b"") -> bytes:
    return transact(fd, protocol.encode_frame(index, function, params), index, function)


def verified_serial(fd: int, usb: Path) -> str:
    info = feature_index(fd, protocol.FEATURE_INFO)
    serial = protocol.decode_serial(request(fd, info, protocol.INFO_SERIAL))
    if serial != attribute(usb, "serial"):
        raise DockHidError(t("device.dock.hid.serial_mismatch"))
    return serial


def read_info(usb: Path) -> DockInfo:
    try:
        with open_dock(usb) as fd:
            serial = verified_serial(fd, usb)
            info = feature_index(fd, protocol.FEATURE_INFO)
            name = feature_index(fd, protocol.FEATURE_NAME)
            equalizer = feature_index(fd, protocol.FEATURE_EQ)
            return DockInfo(
                protocol.decode_name(request(fd, name, protocol.FUNCTION_GET)),
                serial,
                protocol.decode_firmware(request(fd, info, protocol.INFO_FIRMWARE)),
                protocol.decode_equalizer(request(fd, equalizer, protocol.FUNCTION_GET)),
            )
    except protocol.DockProtocolError as error:
        raise DockHidError(str(error)) from error


def write_name(usb: Path, name: str) -> str:
    try:
        protocol.validate_name(name)
        with open_dock(usb) as fd:
            verified_serial(fd, usb)
            index = feature_index(fd, protocol.FEATURE_NAME)
            raw = protocol.encode_name_write(index, name)
            transact(fd, raw, index, protocol.FUNCTION_SET)
            actual = protocol.decode_name(request(fd, index, protocol.FUNCTION_GET))
            if actual != name:
                raise DockHidError(t("device.dock.hid.name_unconfirmed"))
            return actual
    except protocol.DockProtocolError as error:
        raise DockHidError(str(error)) from error


def write_equalizer(usb: Path, preset: int, bands: tuple[int, ...]) -> protocol.Equalizer:
    try:
        protocol.validate_equalizer(preset, bands)
        with open_dock(usb) as fd:
            verified_serial(fd, usb)
            index = feature_index(fd, protocol.FEATURE_EQ)
            raw = protocol.encode_equalizer_write(index, preset, bands)
            transact(fd, raw, index, protocol.FUNCTION_SET)
            actual = protocol.decode_equalizer(request(fd, index, protocol.FUNCTION_GET))
            expected = protocol.validate_equalizer(preset, bands)
            confirmed = actual.preset == expected.preset and (
                preset != protocol.PRESET_CUSTOM or actual.bands == expected.bands
            )
            if not confirmed:
                raise DockHidError(t("device.dock.hid.eq_unconfirmed"))
            return actual
    except protocol.DockProtocolError as error:
        raise DockHidError(str(error)) from error


def write_call_reminder(usb: Path, on: bool) -> None:
    try:
        with open_dock(usb) as fd:
            verified_serial(fd, usb)
            index = feature_index(fd, protocol.FEATURE_CALL_LIGHT)
            transact(fd, protocol.encode_call_reminder(index, on), index, protocol.FUNCTION_SET)
    except protocol.DockProtocolError as error:
        raise DockHidError(str(error)) from error


def call_light_index(usb: Path) -> int | None:
    try:
        with open_dock(usb) as fd:
            verified_serial(fd, usb)
            return feature_index(fd, protocol.FEATURE_CALL_LIGHT)
    except (OSError, protocol.DockProtocolError):
        return None


def write_telephony_leds(usb: Path, off_hook: bool, mute: bool) -> None:
    """Set the dock's mic LED. Output report 0x03 only; no HID++ traffic, so it is cheap to repeat."""
    with open_dock(usb) as fd:
        try:
            os.write(fd, protocol.encode_telephony_leds(off_hook, mute))
        except OSError as error:
            raise DockHidError(t("device.dock.hid.open_failed")) from error
