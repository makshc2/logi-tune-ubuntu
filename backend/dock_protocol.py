from typing import NamedTuple

from .i18n import t

REPORT_ID = 0x01
FRAME_SIZE = 64
FRAME_KIND = 0x11
SOFTWARE_ID = 0x0D
ROOT_INDEX = 0

FEATURE_INFO = 0x0100
FEATURE_NAME = 0x0101
FEATURE_EQ = 0x0201
FEATURE_CALL_LIGHT = 0x010F

FUNCTION_GET = 0
FUNCTION_SET = 1
INFO_FIRMWARE = 1
INFO_SERIAL = 2

NAME_MAX_BYTES = 31

# Підсвічування Call під час нагадування. Обидва кадри взято зі знімку Tune 3.15.96 і
# підтверджено на доку: «01 02 58» вмикає фіолетове блимання, «00 00 00» вимикає.
# Зміст байтів 02 58 не розшифровано.
CALL_REMINDER_ON = bytes((0x01, 0x02, 0x58))
CALL_REMINDER_OFF = bytes(3)

PRESET_DEFAULT = 3
PRESET_CUSTOM = 4
PRESET_BASS_BOOST = 5
PRESET_PODCAST = 8

BAND_COUNT = 5
BAND_MIN = -128
BAND_MAX = 127

PRESET_BANDS = {
    PRESET_DEFAULT: (0, 0, 0, 0, 0),
    PRESET_BASS_BOOST: (106, 0, 0, 0, 0),
    PRESET_PODCAST: (-85, 0, 21, 0, 0),
}

# Програмні пресети: орієнтовні значення на шкалі PRESET_BANDS. Id поза однобайтовим
# простором дока; у док пишуться як PRESET_CUSTOM із цими смугами.
PRESET_MUSIC = 256
PRESET_MOVIE = 257
SOFTWARE_PRESET_BANDS = {
    PRESET_MUSIC: (40, 0, 0, 0, 30),
    PRESET_MOVIE: (80, 0, -20, 0, 40),
}

TELEPHONY_REPORT = 0x03
VENDOR_BUTTON_REPORT = 0x04
VENDOR_BUTTON_PREFIX = bytes((0x02, 0x01))
# 2 — не кнопка: у режимі Meet док кожні 30 с питає стан камери, Meet відповідає тим самим репортом.
VENDOR_BUTTONS = {0: "video_long", 1: "video_short", 2: "camera_state_request"}


class DockProtocolError(ValueError):
    pass


class Frame(NamedTuple):
    index: int
    function: int
    software_id: int
    params: bytes


class Equalizer(NamedTuple):
    preset: int
    bands: tuple[int, ...]


class Telephony(NamedTuple):
    hook_switch: bool
    line: bool
    phone_mute: bool


def encode_frame(index: int, function: int, params: bytes = b"") -> bytes:
    if not 0 <= index <= 0xFF or not 0 <= function <= 0x0F:
        raise DockProtocolError(t("device.dock.proto.bad_index"))
    body = bytes((0, index, function << 4 | SOFTWARE_ID)) + params
    frame = bytes((REPORT_ID, FRAME_KIND, len(body))) + body
    if len(frame) > FRAME_SIZE:
        raise DockProtocolError(t("device.dock.proto.frame_too_large"))
    return frame.ljust(FRAME_SIZE, b"\0")


def decode_frame(data: bytes) -> Frame:
    if len(data) < 6 or data[0] != REPORT_ID or data[1] != FRAME_KIND:
        raise DockProtocolError(t("device.dock.proto.not_control"))
    size = data[2]
    body = data[3 : 3 + size]
    if size < 3 or len(body) != size or body[0] != 0:
        raise DockProtocolError(t("device.dock.proto.bad_frame"))
    return Frame(body[1], body[2] >> 4, body[2] & 0x0F, bytes(body[3:]))


def is_reply(frame: Frame, index: int, function: int) -> bool:
    return (frame.index, frame.function, frame.software_id) == (index, function, SOFTWARE_ID)


def encode_feature_lookup(feature: int) -> bytes:
    return encode_frame(ROOT_INDEX, FUNCTION_GET, feature.to_bytes(2, "big"))


def decode_feature_index(params: bytes) -> int:
    if len(params) < 3 or params[0] == 0:
        raise DockProtocolError(t("device.dock.proto.unsupported"))
    return params[0]


def decode_text(params: bytes, offset: int = 0) -> str:
    if len(params) <= offset or len(params) < offset + 1 + params[offset]:
        raise DockProtocolError(t("device.dock.proto.bad_text"))
    raw = params[offset + 1 : offset + 1 + params[offset]]
    try:
        return raw.decode("ascii")
    except UnicodeDecodeError as error:
        raise DockProtocolError(t("device.dock.proto.bad_chars")) from error


def decode_serial(params: bytes) -> str:
    return decode_text(params)


def decode_firmware(params: bytes) -> str:
    if len(params) < 4:
        raise DockProtocolError(t("device.dock.proto.bad_firmware"))
    return f"{params[0]}.{params[1]}.{int.from_bytes(params[2:4], 'big')}"


def decode_name(params: bytes) -> str:
    return decode_text(params, 1)


def validate_name(name: str) -> bytes:
    if not name or not name.isascii() or not name.isprintable() or name != name.strip():
        raise DockProtocolError(t("device.dock.proto.name_invalid"))
    raw = name.encode("ascii")
    if len(raw) > NAME_MAX_BYTES:
        raise DockProtocolError(t("device.dock.proto.name_too_long", max=NAME_MAX_BYTES))
    return raw


def encode_name_write(index: int, name: str) -> bytes:
    raw = validate_name(name)
    return encode_frame(index, FUNCTION_SET, bytes((len(raw),)) + raw + b"\0")


def decode_equalizer(params: bytes) -> Equalizer:
    if len(params) < 1 + BAND_COUNT:
        raise DockProtocolError(t("device.dock.proto.bad_eq"))
    bands = tuple(value - 256 if value > 127 else value for value in params[1 : 1 + BAND_COUNT])
    return Equalizer(params[0], bands)


def validate_equalizer(preset: int, bands: tuple[int, ...]) -> Equalizer:
    if len(bands) != BAND_COUNT or any(not BAND_MIN <= value <= BAND_MAX for value in bands):
        raise DockProtocolError(t("device.dock.proto.eq_range"))
    if preset == PRESET_CUSTOM:
        return Equalizer(preset, tuple(bands))
    if preset in PRESET_BANDS:
        return Equalizer(preset, PRESET_BANDS[preset])
    raise DockProtocolError(t("device.dock.proto.unknown_preset"))


def encode_equalizer_write(index: int, preset: int, bands: tuple[int, ...]) -> bytes:
    equalizer = validate_equalizer(preset, bands)
    params = bytes((equalizer.preset, *(value & 0xFF for value in equalizer.bands)))
    return encode_frame(index, FUNCTION_SET, params)


def encode_call_reminder(index: int, on: bool) -> bytes:
    return encode_frame(index, FUNCTION_SET, CALL_REMINDER_ON if on else CALL_REMINDER_OFF)


def is_call_press(data: bytes, index: int) -> bool:
    """Call поза дзвінком: сповіщення `0x010f` з параметром `00`. У дзвінку параметр `04`."""
    try:
        frame = decode_frame(data)
    except DockProtocolError:
        return False
    return (frame.index, frame.function, frame.software_id) == (
        index,
        FUNCTION_GET,
        0,
    ) and frame.params[:1] == b"\x00"


def encode_telephony_leds(off_hook: bool, mute: bool) -> bytes:
    """Вихідний report `0x03`: біт 0 — Off-Hook, біт 1 — Mute (так його пише Meet через WebHID)."""
    return bytes((TELEPHONY_REPORT, int(off_hook) | int(mute) << 1, 0))


def decode_telephony(data: bytes) -> Telephony:
    if len(data) < 2 or data[0] != TELEPHONY_REPORT:
        raise DockProtocolError(t("device.dock.proto.not_telephony"))
    return Telephony(bool(data[1] & 0x01), bool(data[1] & 0x04), bool(data[1] & 0x08))


def decode_vendor_button(data: bytes) -> str:
    if len(data) < 4 or data[0] != VENDOR_BUTTON_REPORT or data[1:3] != VENDOR_BUTTON_PREFIX:
        raise DockProtocolError(t("device.dock.proto.not_button"))
    try:
        return VENDOR_BUTTONS[data[3]]
    except KeyError as error:
        raise DockProtocolError(t("device.dock.proto.unknown_button")) from error
