import array
import logging
import re
import signal
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from . import dock_hid, dock_protocol
from .dock import _repair_lock, audio_graph, read_pcm, run
from .settings import Change, Option, Setting, validate
from .usb import usb_devices

log = logging.getLogger(__name__)

EQ_PRESETS = {
    dock_protocol.PRESET_DEFAULT: "Стандартний",
    dock_protocol.PRESET_PODCAST: "Подкаст",
    dock_protocol.PRESET_BASS_BOOST: "Підсилення басів",
    dock_protocol.PRESET_CUSTOM: "Користувацький",
}
EQ_BANDS = ("низькі", "нижні середні", "середні", "верхні середні", "високі")
PROFILES = {
    "output:analog-stereo+input:iec958-stereo": "Аналоговий вихід і цифровий мікрофон",
    "output:iec958-stereo+input:iec958-stereo": "Цифровий вихід і цифровий мікрофон",
}


def snapshot(usb):
    card, objects = audio_graph(usb)
    read_pcm(usb)
    params = card["info"]["params"]
    profiles = [
        Option(value=p["index"], label=PROFILES[p["name"]])
        for p in params.get("EnumProfile", [])
        if p["name"] in PROFILES and p.get("available") != "no"
    ]
    controls = []
    if profiles and params.get("Profile"):
        active = params["Profile"][0]
        if active["index"] not in {p.value for p in profiles}:
            profiles.append(Option(value=active["index"], label=active["name"]))
        controls.append(
            Setting(
                key="profile",
                label="Профіль дока",
                kind="choice",
                value=active["index"],
                options=profiles,
            )
        )
    nodes = {}
    for obj in objects:
        props = (obj.get("info") or {}).get("props") or {}
        if props.get("device.id") != card["id"] or props.get("media.class") not in {
            "Audio/Sink",
            "Audio/Source",
        }:
            continue
        sink = props["media.class"] == "Audio/Sink"
        role = "sink" if sink else "source"
        idx = str(obj["id"])
        name = props["node.name"]
        level = re.fullmatch(
            r"Volume: (\d+(?:\.\d+)?)(?: \[(MUTED)\])?\s*", run("wpctl", "get-volume", idx)
        )
        if not level:
            continue
        nodes[role] = (idx, name)
        controls.extend(
            [
                Setting(
                    key=f"volume_{role}",
                    label="Гучність динаміка" if sink else "Гучність мікрофона",
                    kind="range",
                    value=round(float(level[1]) * 100),
                    maximum=100,
                    unit="%",
                ),
                Setting(
                    key=f"mute_{role}",
                    label="Вимкнути динамік" if sink else "Вимкнути мікрофон",
                    kind="switch",
                    value=int(bool(level[2])),
                ),
                Setting(
                    key=f"default_{role}",
                    label="Зробити типовим виходом" if sink else "Зробити типовим входом",
                    kind="action",
                    value=0,
                ),
            ]
        )
    headset = re.search(
        r": Capture (\d+) \[\d+%\].*?\[(on|off)\]", run("amixer", "-c", "Dock", "sget", "Headset")
    )
    if headset:
        controls.extend(
            [
                Setting(
                    key="capture_level",
                    label="Апаратний рівень захоплення Headset",
                    kind="range",
                    value=int(headset[1]),
                    maximum=31,
                ),
                Setting(
                    key="capture_mute",
                    label="Вимкнути захоплення Headset",
                    kind="switch",
                    value=int(headset[2] == "off"),
                ),
            ]
        )
    controls.extend(equalizer_controls(usb))
    return card, nodes, controls


def equalizer_controls(usb):
    try:
        equalizer = dock_hid.read_info(usb).equalizer
    except OSError as error:
        log.warning("Еквалайзер дока недоступний (%s)", type(error).__name__)
        return []
    options = [
        Option(value=preset, label=label)
        for preset, label in EQ_PRESETS.items()
        if preset != dock_protocol.PRESET_CUSTOM or equalizer.preset == preset
    ]
    if equalizer.preset not in EQ_PRESETS:
        options.append(Option(value=equalizer.preset, label=f"Пресет {equalizer.preset}"))
    controls = [
        Setting(
            key="eq_preset",
            label="Еквалайзер дока",
            kind="choice",
            value=equalizer.preset,
            options=options,
        )
    ]
    controls.extend(
        Setting(
            key=f"eq_band_{number}",
            label=f"Еквалайзер: {label}",
            kind="range",
            value=value,
            minimum=dock_protocol.BAND_MIN,
            maximum=dock_protocol.BAND_MAX,
            unit="ум. од.",
        )
        for number, (label, value) in enumerate(zip(EQ_BANDS, equalizer.bands), 1)
    )
    return controls


def write_equalizer(usb, controls, key, value):
    bands = [item.value for item in controls if item.key.startswith("eq_band_")]
    if len(bands) != dock_protocol.BAND_COUNT:
        raise ValueError("Еквалайзер дока недоступний.")
    if key == "eq_preset":
        preset = value
        if preset not in dock_protocol.PRESET_BANDS and preset != dock_protocol.PRESET_CUSTOM:
            raise ValueError("Пристрій не підтримує вибране значення.")
    else:
        preset = dock_protocol.PRESET_CUSTOM
        bands[int(key.removeprefix("eq_band_")) - 1] = value
    dock_hid.write_equalizer(usb, preset, tuple(bands))


def rename(name: str):
    with _repair_lock:
        devices = usb_devices("0acc")
        if not devices:
            raise ValueError("Док від’єднано.")
        return dock_hid.write_name(devices[0], name)


def ensure_pcm(usb):
    pcm = read_pcm(usb)
    if pcm != 99:
        run(str(Path.home() / ".local/bin/logi-dock-pcm.sh"))
        pcm = read_pcm(usb)
        if pcm != 99:
            raise ValueError("Не вдалося відновити апаратний PCM до 99.")
    return pcm


def settings(change: Change | None = None, *, test=False):
    with _repair_lock:
        devices = usb_devices("0acc")
        if not devices:
            raise ValueError("Док від’єднано.")
        usb = devices[0]
        card, nodes, controls = snapshot(usb)
        if change is None and not test:
            return controls
        if test:
            if "sink" not in nodes:
                raise ValueError("Вихід дока недоступний.")
            ensure_pcm(usb)
            run(
                "pw-cat",
                "--playback",
                "--target",
                nodes["sink"][1],
                "/usr/share/sounds/Yaru/stereo/message.oga",
            )
            if read_pcm(usb) != 99:
                ensure_pcm(usb)
                raise ValueError("Після тесту PCM потребував відновлення. Зараз PCM 99.")
            return controls
        validate(controls, change)
        key, value = change.key, change.value
        if key.startswith("volume_") or key == "profile":
            props = card["info"]["props"]
            if any(
                str(props.get(k)).lower() != "true"
                for k in ("api.alsa.soft-mixer", "api.alsa.ignore-dB")
            ):
                raise ValueError("Зміна недоступна, доки не застосовано захист PCM у WirePlumber.")
        try:
            if key == "profile":
                run("wpctl", "set-profile", str(card["id"]), str(value))
                for _ in range(20):
                    time.sleep(0.1)
                    current, _ = audio_graph(usb)
                    if any(
                        profile["index"] == value
                        for profile in current["info"]["params"].get("Profile", [])
                    ):
                        break
                else:
                    raise ValueError("Док не підтвердив зміну профілю.")
            elif key.startswith("eq_"):
                write_equalizer(usb, controls, key, value)
            elif key in {"capture_level", "capture_mute"}:
                parameter = str(value) if key == "capture_level" else ("nocap" if value else "cap")
                run("amixer", "-c", "Dock", "sset", "Headset", parameter)
            else:
                action, role = key.split("_")
                idx, name = nodes[role]
                if f'node.name = "{name}"' not in run("wpctl", "inspect", idx):
                    raise ValueError("Аудіовузол змінився. Оновіть дані.")
                if action == "volume":
                    run("wpctl", "set-volume", idx, f"{value}%")
                elif action == "mute":
                    run("wpctl", "set-mute", idx, str(value))
                elif action == "default":
                    run("wpctl", "set-default", idx)
                    default = "@DEFAULT_AUDIO_SINK@" if role == "sink" else "@DEFAULT_AUDIO_SOURCE@"
                    for _ in range(12):
                        if f'node.name = "{name}"' in run("wpctl", "inspect", default):
                            break
                        time.sleep(0.1)
                    else:
                        raise ValueError("WirePlumber не підтвердив вибір типового пристрою.")
        finally:
            ensure_pcm(usb)
        return snapshot(usb)[2]


MIC_SECONDS = 3


def recorded_peak(path: Path) -> int:
    """Peak level of a 16-bit mono recording, 0–100 %."""
    try:
        with wave.open(str(path)) as clip:
            raw = clip.readframes(clip.getnframes())
    except (wave.Error, EOFError):
        raw = path.read_bytes()[44:]
    samples = array.array("h", raw[: len(raw) // 2 * 2])
    return round(100 * max((abs(v) for v in samples), default=0) / 32768)


def test_microphone():
    with _repair_lock:
        devices = usb_devices("0acc")
        if not devices:
            raise ValueError("Док від’єднано.")
        _, nodes, controls = snapshot(devices[0])
        if "source" not in nodes:
            raise ValueError("Вхід дока недоступний.")
        if any(item.key == "mute_source" and item.value for item in controls):
            raise ValueError("Мікрофон дока вимкнено. Увімкніть його й повторіть перевірку.")
        with tempfile.TemporaryDirectory() as folder:
            clip = Path(folder) / "mic.wav"
            recorder = subprocess.Popen(
                [
                    "pw-record",
                    "--target",
                    nodes["source"][1],
                    "--rate",
                    "16000",
                    "--channels",
                    "1",
                    "--format",
                    "s16",
                    str(clip),
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            try:
                time.sleep(MIC_SECONDS)
            finally:
                recorder.send_signal(signal.SIGINT)
                try:
                    recorder.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    recorder.kill()
                    recorder.wait()
            peak = recorded_peak(clip) if clip.is_file() else 0
        if peak < 1:
            raise ValueError("Мікрофон не передав звуку. Скажіть щось і повторіть перевірку.")
        return peak
