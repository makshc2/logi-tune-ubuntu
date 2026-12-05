import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

from . import dock_hid
from .readings import field
from .usb import attribute, nodes_for, usb_devices

log = logging.getLogger(__name__)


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
        raise ValueError("Не вдалося прочитати апаратний PCM.")
    return int(match[1])


def read_pcm(usb: Path) -> int:
    if not any(attribute(node, "id") == "Dock" for node in nodes_for("sound", usb)):
        raise ValueError("Картка ALSA Dock недоступна.")
    return parse_pcm(run("amixer", "-c", "Dock", "sget", "PCM"))


def alsa_fields(usb: Path) -> list:
    pcm = read_pcm(usb)
    fields = [field("Апаратний PCM", f"{pcm} / 99", "Захист звуку", key="pcm", numeric_value=pcm)]
    if pcm != 99:
        fields.append(
            field(
                "Попередження",
                "Відновіть PCM наявним скриптом logi-dock-pcm.sh.",
                "Захист звуку",
                key="warning",
            )
        )
    capture = re.search(
        r": Capture (\d+) \[(\d+)%\].*?\[(on|off)\]", run("amixer", "-c", "Dock", "sget", "Headset")
    )
    if capture:
        state = "увімкнено" if capture[3] == "on" else "вимкнено"
        fields.append(
            field("Захоплення ALSA Headset", f"{capture[1]} ({capture[2]} %), {state}", "Мікрофон")
        )
    return fields


EQ_LABELS = {3: "Стандартний", 4: "Користувацький", 5: "Підсилення басів", 8: "Подкаст"}


def hid_fields(usb: Path) -> list:
    info = dock_hid.read_info(usb)
    return [
        field("Назва дока", info.name, "Пристрій", key="dock_name"),
        field("Прошивка", info.firmware, "Пристрій"),
        field("Серійний номер", info.serial, "Пристрій"),
        field(
            "Еквалайзер",
            EQ_LABELS.get(info.equalizer.preset, f"Пресет {info.equalizer.preset}"),
            "Пристрій",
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
        raise ValueError("Док підключено, але аудіопристрій PipeWire недоступний.")
    return card, objects


def pipewire_fields(usb: Path) -> list:
    card, objects = audio_graph(usb)
    props = card["info"]["props"]
    fields = [
        field("Профіль", profile["name"], key="profile")
        for profile in card["info"]["params"].get("Profile", [])
    ]
    for key, label in (
        ("api.alsa.soft-mixer", "Програмний мікшер"),
        ("api.alsa.ignore-dB", "Ігнорування шкали дБ"),
    ):
        enabled = str(props.get(key, "")).lower() == "true"
        fields.append(field(label, "Увімкнено" if enabled else "Вимкнено", "Захист звуку", key=key))
        if not enabled:
            fields.append(
                field(
                    "Попередження",
                    f"Перевірте правило WirePlumber для {key}.",
                    "Захист звуку",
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
        direction = "виходу" if sink else "входу"
        group = "Динамік" if sink else "Мікрофон"
        role = "sink" if sink else "source"
        name = node["node.name"]
        fields.append(field("Вихід" if sink else "Вхід", node.get("node.description", name), group))
        fields.append(field(f"Вузол {direction}", name, group, key=role))
        fields.append(
            field(
                f"Типовий для {direction}",
                "Так" if name in defaults else "Ні",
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
                    f"Гучність {direction}",
                    f"{float(volume[1]) * 100:.0f} %",
                    group,
                    key=f"volume_{role}",
                    numeric_value=float(volume[1]),
                )
            )
            fields.append(
                field(f"Звук {direction}", "Вимкнено" if volume[2] else "Увімкнено", group)
            )
    return fields


def read_dock() -> dict:
    devices = usb_devices("0acc")
    page = {"name": "Logi Dock", "unavailable": None, "fields": []}
    if not devices:
        page["status"] = "offline"
        page["unavailable"] = "Док від’єднано."
        return page
    usb = devices[0]
    page["fields"].append(field("USB-порт", usb.name))
    try:
        page["fields"].extend(hid_fields(usb))
    except (OSError, ValueError) as error:
        log.warning("Керівний інтерфейс дока недоступний (%s)", type(error).__name__)
        page["fields"].append(
            field(
                "Керівний інтерфейс", "Недоступний, налаштування еквалайзера вимкнено", "Пристрій"
            )
        )
    errors = []
    for reader, message in (
        (alsa_fields, "Не вдалося прочитати стан ALSA."),
        (pipewire_fields, "Не вдалося отримати стан PipeWire."),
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
            return {**read_dock(), "message": "Док від’єднано."}
        error = None
        try:
            if read_pcm(devices[0]) == 99:
                message = "PCM уже дорівнює 99."
            else:
                run(str(Path.home() / ".local/bin/logi-dock-pcm.sh"))
                message = "Апаратний PCM відновлено."
        except (OSError, subprocess.SubprocessError, ValueError):
            error = "Перевірте доступ до ALSA та скрипта ~/.local/bin/logi-dock-pcm.sh."
            message = "Не вдалося відновити PCM."
        page = read_dock()
        if not error and not any(
            row["key"] == "pcm" and row["numeric_value"] == 99 for row in page["fields"]
        ):
            message = "Не вдалося підтвердити PCM 99 після перевірки."
            error = page["unavailable"] or message
        if error:
            page.update(status="error", unavailable=error)
        return {**page, "message": message}
