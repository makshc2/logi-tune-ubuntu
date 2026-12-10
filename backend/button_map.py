import json
import logging
import os
import struct
import tempfile
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, ValidationError, field_validator

from . import button_actions, hid
from .i18n import t

log = logging.getLogger(__name__)
PRIMARY = (0x50, 0x51)
_lock = threading.Lock()


class Default(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    kind: Literal["default"] = "default"


class Keys(Default):
    kind: Literal["keys"] = "keys"
    codes: list[Annotated[int, Field(ge=1, le=767)]] = Field(min_length=1, max_length=4)

    @field_validator("codes")
    @classmethod
    def different(cls, codes):
        if len(set(codes)) != len(codes):
            raise ValueError(t("api.button.duplicate_codes"))
        return codes


class Media(Default):
    kind: Literal["media"] = "media"
    code: Literal[113, 114, 115, 163, 164, 165]


class Command(Default):
    kind: Literal["command"] = "command"
    argv: list[Annotated[str, Field(min_length=1, max_length=256)]] = Field(
        min_length=1, max_length=8
    )

    @field_validator("argv")
    @classmethod
    def absolute(cls, argv):
        if any("\0" in arg for arg in argv):
            raise ValueError(t("api.button.nul"))
        if not argv[0].startswith("/"):
            raise ValueError(t("api.button.relative_path"))
        return argv


class Desktop(Default):
    kind: Literal["desktop"] = "desktop"
    id: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9_.+-]{0,127}$")


Action = Annotated[Default | Keys | Media | Command | Desktop, Field(discriminator="kind")]
_actions = TypeAdapter(Action)


class ButtonChange(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    cid: str = Field(pattern=r"^[0-9A-F]{4}$")
    action: Action


class ButtonControl(BaseModel):
    cid: str
    label: str
    action: Action


class ButtonsPage(BaseModel):
    serial: str | None
    unavailable: str | None
    injection: Literal["ready", "denied"]
    warning: str
    controls: list[ButtonControl]


class UnsupportedControl(ValueError):
    pass


def _folder():
    return (
        Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local/state") / "logi-tune-ubuntu"
    )


def _read():
    try:
        saved = json.loads((_folder() / "button-map.json").read_text())
    except (OSError, ValueError):
        return {}
    return saved if isinstance(saved, dict) else {}


def actions(serial):
    saved = _read().get(serial)
    result = {}
    for cid, action in saved.items() if isinstance(saved, dict) else ():
        if len(cid) == 4 and all(char in "0123456789ABCDEF" for char in cid):
            try:
                result[cid] = _actions.validate_python(action)
            except ValidationError:
                continue
    return result


def action_for(serial, cid):
    return actions(serial).get(f"{cid:04X}")


def _save(serial, cid, action):
    with _lock:
        maps = _read()
        key = f"{cid:04X}"
        saved = maps.get(serial)
        if not isinstance(saved, dict):
            saved = maps[serial] = {}
        if action.kind == "default":
            saved.pop(key, None)
        else:
            saved[key] = action.model_dump()
        if not saved:
            del maps[serial]
        folder = _folder()
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as tmp:
            try:
                json.dump(maps, tmp)
                tmp.flush()
                os.fsync(tmp.fileno())
                os.replace(tmp.name, folder / "button-map.json")
            finally:
                Path(tmp.name).unlink(missing_ok=True)


def sync_diverts(device, serial, index, records):
    saved = actions(serial)
    for cid, record in records.items():
        if record.divertable and cid not in PRIMARY:
            device.request(index, 3, hid.divert_params(cid, f"{cid:04X}" in saved))


def verify_diverts(device, serial, index, records):
    """Re-send the divert for mapped buttons the device no longer reports as diverted.

    Diverts live in the device's RAM: a sleep/wake, power cycle or host switch drops them
    without any notice the service can rely on, and the buttons silently fall back to their
    factory action until the next sync.
    """
    healed = []
    for cid in actions(serial):
        number = int(cid, 16)
        record = records.get(number)
        if number in PRIMARY or record is None or not record.divertable:
            continue
        reporting = device.request(index, 2, struct.pack("!H", number))
        if len(reporting) < 3 or not reporting[2] & 0x01:
            device.request(index, 3, hid.divert_params(number, True))
            healed.append(cid)
    if healed:
        log.info("Перехоплення кнопок відновлено: %s.", ", ".join(healed))
    return healed


@contextmanager
def _device(kind):
    with hid._scan_lock:
        for (receiver, slot, serial, model), (_, features, _) in hid._capabilities.items():
            if hid.MODELS[model][0] != kind or 0x1B04 not in features:
                continue
            key = receiver, slot, serial, model
            with hid.open_receiver(receiver) as fd:
                pair = hid.transact(fd, hid.encode_request(255, 0x83B5, bytes([80 + slot])))
                same = pair[4:8].hex().upper() == serial
                if not same or int.from_bytes(pair[2:4], "little") != model:
                    continue
                device = hid.Peripheral(fd, slot)
                yield device, serial, features[0x1B04], hid._records.get(key, {})
                return
    raise hid.HidError(t("api.button.bolt_unavailable"))


def _apply(device, index, serial, records, change):
    cid = int(change.cid, 16)
    record = records.get(cid)
    if record is None or not record.divertable:
        raise UnsupportedControl(t("api.button.unsupported_control"))
    device.request(index, 3, hid.divert_params(cid, change.action.kind != "default"))
    _save(serial, cid, change.action)


def page(kind, change=None):
    unavailable = serial = None
    records = {}
    try:
        with _device(kind) as (device, serial, index, records):
            if change:
                try:
                    _apply(device, index, serial, records, change)
                except (hid.HidError, OSError) as error:
                    unavailable = hid.device_error(error)
    except (hid.HidError, OSError) as error:
        unavailable = hid.device_error(error)
    button_actions.ensure_keyboard()
    saved = actions(serial) if serial else {}
    controls = [
        ButtonControl(
            cid=f"{cid:04X}",
            label=hid.key_labels().get(cid, t("api.button.fallback_label", cid=f"{cid:04X}")),
            action=saved.get(f"{cid:04X}", Default()),
        )
        for cid, record in sorted(records.items())
        if record.divertable
    ]
    return ButtonsPage(
        serial=serial,
        unavailable=unavailable,
        injection=button_actions.injection_status(),
        warning=t("api.button.solaar_warning"),
        controls=controls,
    )


def clear_nondefault():
    with hid._scan_lock:
        for (receiver, slot, serial, model), (_, features, _) in list(hid._capabilities.items()):
            cids = [int(cid, 16) for cid in actions(serial) if int(cid, 16) not in PRIMARY]
            if not cids or 0x1B04 not in features:
                continue
            try:
                with hid.open_receiver(receiver) as fd:
                    pair = hid.transact(fd, hid.encode_request(255, 0x83B5, bytes([80 + slot])))
                    if (
                        pair[4:8].hex().upper() != serial
                        or int.from_bytes(pair[2:4], "little") != model
                    ):
                        continue
                    device = hid.Peripheral(fd, slot)
                    for cid in cids:
                        device.request(features[0x1B04], 3, hid.divert_params(cid, False))
            except (hid.HidError, OSError) as error:
                log.warning("Зняття перехоплення кнопок не вдалося: %s", error)
