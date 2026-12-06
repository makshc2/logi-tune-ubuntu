import array
import logging
import re
import signal
import subprocess
import tempfile
import time
import wave
from pathlib import Path

from . import dock_hid, dock_protocol, eq_store
from .dock import _repair_lock, audio_graph, read_pcm, run
from .i18n import t
from .settings import Change, Option, Setting, validate
from .usb import usb_devices

log = logging.getLogger(__name__)

EQ_PRESETS = {
    dock_protocol.PRESET_DEFAULT: "device.dock.eq.standard",
    dock_protocol.PRESET_BASS_BOOST: "device.dock.eq.bass_boost",
}
EQ_OPTIONS = {
    dock_protocol.PRESET_MUSIC: "device.dock.eq.music",
    dock_protocol.PRESET_PODCAST: "device.dock.eq.podcast",
    dock_protocol.PRESET_MOVIE: "device.dock.eq.movie",
    dock_protocol.PRESET_CUSTOM: "device.dock.eq.custom",
}
EQ_BANDS = (
    "device.dock.eq.band.low",
    "device.dock.eq.band.low_mid",
    "device.dock.eq.band.mid",
    "device.dock.eq.band.high_mid",
    "device.dock.eq.band.high",
)
PROFILES = {
    "output:analog-stereo+input:iec958-stereo": "device.dock.profile.analog_digital",
    "output:iec958-stereo+input:iec958-stereo": "device.dock.profile.digital_digital",
}


def snapshot(usb):
    card, objects = audio_graph(usb)
    read_pcm(usb)
    params = card["info"]["params"]
    profiles = [
        Option(value=p["index"], label=t(PROFILES[p["name"]]))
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
                label=t("device.dock.setting.profile"),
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
                    label=t(f"device.dock.setting.volume_{role}"),
                    kind="range",
                    value=round(float(level[1]) * 100),
                    maximum=100,
                    unit="%",
                ),
                Setting(
                    key=f"mute_{role}",
                    label=t(f"device.dock.setting.mute_{role}"),
                    kind="switch",
                    value=int(bool(level[2])),
                ),
                Setting(
                    key=f"default_{role}",
                    label=t(f"device.dock.setting.default_{role}"),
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
                    label=t("device.dock.setting.capture_level"),
                    kind="range",
                    value=int(headset[1]),
                    maximum=31,
                ),
                Setting(
                    key="capture_mute",
                    label=t("device.dock.setting.capture_mute"),
                    kind="switch",
                    value=int(headset[2] == "off"),
                ),
            ]
        )
    controls.extend(equalizer_controls(usb))
    return card, nodes, controls


def selected_preset(equalizer):
    if equalizer.preset == dock_protocol.PRESET_CUSTOM:
        for preset, bands in dock_protocol.SOFTWARE_PRESET_BANDS.items():
            if tuple(equalizer.bands) == bands:
                return preset
    return equalizer.preset


def save_custom_bands(bands):
    try:
        eq_store.save_custom(tuple(bands))
    except (OSError, ValueError) as error:
        log.warning("Не вдалося зберегти смуги еквалайзера (%s)", type(error).__name__)


def equalizer_controls(usb):
    try:
        equalizer = dock_hid.read_info(usb).equalizer
    except OSError as error:
        log.warning("Еквалайзер дока недоступний (%s)", type(error).__name__)
        return []
    selected = selected_preset(equalizer)
    options = [Option(value=preset, label=t(key)) for preset, key in EQ_OPTIONS.items()]
    if selected not in EQ_OPTIONS:
        label = (
            t(EQ_PRESETS[selected])
            if selected in EQ_PRESETS
            else t("device.dock.eq.preset", preset=selected)
        )
        options.append(Option(value=selected, label=label))
    controls = [
        Setting(
            key="eq_preset",
            label=t("device.dock.setting.equalizer"),
            kind="choice",
            value=selected,
            options=options,
        )
    ]
    controls.extend(
        Setting(
            key=f"eq_band_{number}",
            label=t("device.dock.setting.eq_band", band=t(band)),
            kind="range",
            value=value,
            minimum=dock_protocol.BAND_MIN,
            maximum=dock_protocol.BAND_MAX,
            unit=t("device.dock.unit.units"),
        )
        for number, (band, value) in enumerate(zip(EQ_BANDS, equalizer.bands), 1)
    )
    return controls


def write_equalizer(usb, controls, key, value):
    bands = [item.value for item in controls if item.key.startswith("eq_band_")]
    if len(bands) != dock_protocol.BAND_COUNT:
        raise ValueError(t("device.dock.error.eq_unavailable"))
    current = next((item.value for item in controls if item.key == "eq_preset"), None)
    if key == "eq_preset":
        if value in dock_protocol.SOFTWARE_PRESET_BANDS:
            preset, target = dock_protocol.PRESET_CUSTOM, dock_protocol.SOFTWARE_PRESET_BANDS[value]
        elif value == dock_protocol.PRESET_CUSTOM:
            preset = value
            target = eq_store.load_custom() or (0,) * dock_protocol.BAND_COUNT
        elif value in dock_protocol.PRESET_BANDS:
            preset, target = value, tuple(bands)
        else:
            raise ValueError(t("api.settings.unsupported_value"))
        if preset != dock_protocol.PRESET_CUSTOM and current == dock_protocol.PRESET_CUSTOM:
            save_custom_bands(bands)
        dock_hid.write_equalizer(usb, preset, target)
        return
    bands[int(key.removeprefix("eq_band_")) - 1] = value
    dock_hid.write_equalizer(usb, dock_protocol.PRESET_CUSTOM, tuple(bands))
    save_custom_bands(bands)


def rename(name: str):
    with _repair_lock:
        devices = usb_devices("0acc")
        if not devices:
            raise ValueError(t("device.dock.offline"))
        return dock_hid.write_name(devices[0], name)


def ensure_pcm(usb):
    pcm = read_pcm(usb)
    if pcm != 99:
        run(str(Path.home() / ".local/bin/logi-dock-pcm.sh"))
        pcm = read_pcm(usb)
        if pcm != 99:
            raise ValueError(t("device.dock.error.pcm_restore"))
    return pcm


def settings(change: Change | None = None, *, test=False):
    with _repair_lock:
        devices = usb_devices("0acc")
        if not devices:
            raise ValueError(t("device.dock.offline"))
        usb = devices[0]
        card, nodes, controls = snapshot(usb)
        if change is None and not test:
            return controls
        if test:
            if "sink" not in nodes:
                raise ValueError(t("device.dock.error.output_unavailable"))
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
                raise ValueError(t("device.dock.error.pcm_after_test"))
            return controls
        validate(controls, change)
        key, value = change.key, change.value
        if key.startswith("volume_") or key == "profile":
            props = card["info"]["props"]
            if any(
                str(props.get(k)).lower() != "true"
                for k in ("api.alsa.soft-mixer", "api.alsa.ignore-dB")
            ):
                raise ValueError(t("device.dock.error.pcm_protection"))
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
                    raise ValueError(t("device.dock.error.profile_unconfirmed"))
            elif key.startswith("eq_"):
                write_equalizer(usb, controls, key, value)
            elif key in {"capture_level", "capture_mute"}:
                parameter = str(value) if key == "capture_level" else ("nocap" if value else "cap")
                run("amixer", "-c", "Dock", "sset", "Headset", parameter)
            else:
                action, role = key.split("_")
                idx, name = nodes[role]
                if f'node.name = "{name}"' not in run("wpctl", "inspect", idx):
                    raise ValueError(t("device.dock.error.node_changed"))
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
                        raise ValueError(t("device.dock.error.default_unconfirmed"))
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
            raise ValueError(t("device.dock.offline"))
        _, nodes, controls = snapshot(devices[0])
        if "source" not in nodes:
            raise ValueError(t("device.dock.error.input_unavailable"))
        if any(item.key == "mute_source" and item.value for item in controls):
            raise ValueError(t("device.dock.error.mic_muted"))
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
            raise ValueError(t("device.dock.error.mic_silent"))
        return peak
