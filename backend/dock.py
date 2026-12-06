import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

from . import dock_hid
from .i18n import t
from .readings import field
from .usb import attribute, nodes_for, usb_devices

log = logging.getLogger(__name__)

PCM_SCRIPT = "logi-dock-pcm.sh"


def pcm_script() -> str:
    """Path of the PCM repair script: a user copy in ~/.local/bin wins, else the one shipped with the app."""
    user = Path.home() / ".local/bin" / PCM_SCRIPT
    bundled = Path(__file__).resolve().parents[1] / "install" / PCM_SCRIPT
    return str(user if user.is_file() or not bundled.is_file() else bundled)



def run(*command: str) -> str:
    return subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True,
        timeout=3,
        env={**os.environ, "LC_ALL": "C"},
    ).stdout


def parse_pcm(output: str) -> int:
    match = re.search(r"^\s*[^:\n]+:\s*Playback\s+(\d+)\s+\[\d+%\]", output, re.MULTILINE)
    if not match or not 0 <= int(match[1]) <= 99:
        raise ValueError(t("device.dock.error.pcm_unreadable"))
    return int(match[1])


def read_pcm(usb: Path) -> int:
    if not any(attribute(node, "id") == "Dock" for node in nodes_for("sound", usb)):
        raise ValueError(t("device.dock.error.alsa_card"))
    return parse_pcm(run("amixer", "-c", "Dock", "sget", "PCM"))


def alsa_fields(usb: Path) -> list:
    pcm = read_pcm(usb)
    fields = [
        field(
            t("device.dock.field.pcm"),
            f"{pcm} / 99",
            t("device.dock.group.sound_protection"),
            key="pcm",
            numeric_value=pcm,
        )
    ]
    if pcm != 99:
        fields.append(
            field(
                t("device.dock.field.warning"),
                t("device.dock.value.pcm_restore"),
                t("device.dock.group.sound_protection"),
                key="warning",
            )
        )
    capture = re.search(
        r": Capture (\d+) \[(\d+)%\].*?\[(on|off)\]", run("amixer", "-c", "Dock", "sget", "Headset")
    )
    if capture:
        state = t("device.dock.state.on" if capture[3] == "on" else "device.dock.state.off")
        fields.append(
            field(
                t("device.dock.field.headset_capture"),
                t("device.dock.value.capture", level=capture[1], percent=capture[2], state=state),
                t("device.dock.group.microphone"),
            )
        )
    return fields


EQ_LABEL_KEYS = {
    3: "device.dock.eq.standard",
    4: "device.dock.eq.custom",
    5: "device.dock.eq.bass_boost",
    8: "device.dock.eq.podcast",
}


def hid_fields(usb: Path) -> list:
    info = dock_hid.read_info(usb)
    return [
        field(
            t("device.dock.field.name"), info.name, t("device.dock.group.device"), key="dock_name"
        ),
        field(t("device.dock.field.firmware"), info.firmware, t("device.dock.group.device")),
        field(t("device.dock.field.serial"), info.serial, t("device.dock.group.device")),
        field(
            t("device.dock.field.equalizer"),
            t(EQ_LABEL_KEYS[info.equalizer.preset])
            if info.equalizer.preset in EQ_LABEL_KEYS
            else t("device.dock.eq.preset", preset=info.equalizer.preset),
            t("device.dock.group.device"),
        ),
    ]


def audio_graph(usb: Path):
    objects = json.loads(run("pw-dump"))
    card = next(
        (
            item
            for item in objects
            if item.get("type") == "PipeWire:Interface:Device"
            and (path := item["info"]["props"].get("device.sysfs.path"))
            and (Path("/sys") / path.lstrip("/")).resolve().is_relative_to(usb)
            and item["info"]["props"].get("media.class") == "Audio/Device"
        ),
        None,
    )
    if card is None:
        raise ValueError(t("device.dock.error.pipewire_device"))
    return card, objects


def pipewire_fields(usb: Path) -> list:
    card, objects = audio_graph(usb)
    props = card["info"]["props"]
    fields = [
        field(t("device.dock.field.profile"), profile["name"], key="profile")
        for profile in card["info"]["params"].get("Profile", [])
    ]
    for key, label in (
        ("api.alsa.soft-mixer", t("device.dock.field.soft_mixer")),
        ("api.alsa.ignore-dB", t("device.dock.field.ignore_db")),
    ):
        enabled = str(props.get(key, "")).lower() == "true"
        fields.append(
            field(
                label,
                t("device.dock.value.enabled") if enabled else t("device.dock.value.disabled"),
                t("device.dock.group.sound_protection"),
                key=key,
            )
        )
        if not enabled:
            fields.append(
                field(
                    t("device.dock.field.warning"),
                    t("device.dock.value.wireplumber_rule", key=key),
                    t("device.dock.group.sound_protection"),
                    key="warning",
                )
            )
    defaults = {
        meta["value"]["name"]
        for obj in objects
        if obj.get("props", {}).get("metadata.name") == "default"
        for meta in obj.get("metadata", [])
        if meta.get("key") in {"default.audio.sink", "default.audio.source"}
        and meta.get("subject") == 0
        and isinstance(meta.get("value"), dict)
    }
    for item in objects:
        node = (item.get("info") or {}).get("props") or {}
        if node.get("device.id") != card["id"] or node.get("media.class") not in {
            "Audio/Sink",
            "Audio/Source",
        }:
            continue
        sink = node["media.class"] == "Audio/Sink"
        group = t("device.dock.group.speaker") if sink else t("device.dock.group.microphone")
        role = "sink" if sink else "source"
        name = node["node.name"]
        fields.append(
            field(
                t("device.dock.field.output") if sink else t("device.dock.field.input"),
                node.get("node.description", name),
                group,
            )
        )
        fields.append(field(t(f"device.dock.field.node_{role}"), name, group, key=role))
        fields.append(
            field(
                t(f"device.dock.field.default_{role}"),
                t("device.dock.value.yes") if name in defaults else t("device.dock.value.no"),
                group,
                key=f"default_{role}",
            )
        )
        volume = re.fullmatch(
            r"Volume: (\d+(?:\.\d+)?)(?: \[(MUTED)\])?\s*",
            run("wpctl", "get-volume", str(item["id"])),
        )
        if volume:
            fields.append(
                field(
                    t(f"device.dock.field.volume_{role}"),
                    f"{float(volume[1]) * 100:.0f} %",
                    group,
                    key=f"volume_{role}",
                    numeric_value=float(volume[1]),
                )
            )
            fields.append(
                field(
                    t(f"device.dock.field.sound_{role}"),
                    t("device.dock.value.disabled" if volume[2] else "device.dock.value.enabled"),
                    group,
                )
            )
    return fields


def read_dock() -> dict:
    devices = usb_devices("0acc")
    page = {"name": "Logi Dock", "unavailable": None, "fields": []}
    if not devices:
        page["status"] = "offline"
        page["unavailable"] = t("device.dock.offline")
        return page
    usb = devices[0]
    page["fields"].append(field(t("device.field.usb_port"), usb.name))
    try:
        page["fields"].extend(hid_fields(usb))
    except (OSError, ValueError) as error:
        log.warning("Керівний інтерфейс дока недоступний (%s)", type(error).__name__)
        page["fields"].append(
            field(
                t("device.dock.field.control_interface"),
                t("device.dock.value.interface_unavailable"),
                t("device.dock.group.device"),
            )
        )
    errors = []
    for reader, message in (
        (alsa_fields, t("device.dock.error.alsa_read")),
        (pipewire_fields, t("device.dock.error.pipewire_read")),
    ):
        try:
            page["fields"].extend(reader(usb))
        except (OSError, subprocess.SubprocessError, ValueError, KeyError):
            errors.append(message)
    page["status"] = "error" if errors else "ready"
    page["unavailable"] = " ".join(errors) or None
    return page


_repair_lock = threading.Lock()


def repair_pcm() -> dict:
    with _repair_lock:
        devices = usb_devices("0acc")
        if not devices:
            return {**read_dock(), "message": t("device.dock.offline")}
        error = None
        try:
            if read_pcm(devices[0]) == 99:
                message = t("device.dock.repair.already")
            else:
                run(pcm_script())
                message = t("device.dock.repair.restored")
        except (OSError, subprocess.SubprocessError, ValueError):
            error = t("device.dock.repair.hint")
            message = t("device.dock.repair.failed")
        page = read_dock()
        if not error and not any(
            row["key"] == "pcm" and row["numeric_value"] == 99 for row in page["fields"]
        ):
            message = t("device.dock.repair.unconfirmed")
            error = page["unavailable"] or message
        if error:
            page.update(status="error", unavailable=error)
        return {**page, "message": message}
