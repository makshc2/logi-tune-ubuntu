import json
import os
import re
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import URLError
from urllib.request import Request, urlopen

import pytest

from backend.dock import parse_pcm

pytestmark = [
    pytest.mark.live,
    pytest.mark.skipif(bool(os.environ.get("CI")), reason="Потрібна локальна сесія GNOME."),
]


def command(*args):
    return subprocess.run(
        args,
        text=True,
        check=True,
        capture_output=True,
        timeout=110,
        env={**os.environ, "LC_ALL": "C.UTF-8", "LANGUAGE": "C"},
    ).stdout


@pytest.fixture(scope="module")
def devices():
    until = time.monotonic() + 35
    while time.monotonic() < until:
        with urlopen("http://127.0.0.1:8765/api/devices", timeout=6) as response:
            rows = json.load(response)["devices"]
        if all(row["status"] != "reading" for row in rows):
            assert {row["id"] for row in rows} == {"dock", "camera", "mouse", "keyboard"}
            return {row["id"]: {f["key"]: f for f in row["fields"] if f["key"]} for row in rows}
        time.sleep(0.5)
    pytest.fail("Демон не завершив читання комплекту.")


def test_solaar_still_sees_both_devices(devices):
    assert "battery" in devices["mouse"] and "battery" in devices["keyboard"], (
        "Пробудіть обидва пристрої Bolt на поточному хості."
    )
    output = command("solaar", "show")
    assert re.search(r"^\s*\d+: MX Keys S\s*$", output, re.MULTILINE)
    mouse = re.search(
        r"^[ \t]*\d+: MX Master 3S[ \t]*\n(.*?)(?=^[ \t]*\d+: MX Keys S[ \t]*$|\Z)",
        output,
        re.MULTILINE | re.DOTALL,
    )
    assert mouse
    battery = re.search(r"Battery:\s*(\d+)%", mouse[1])
    dpi = re.search(r"^\s*Sensitivity \(DPI\)\s*:\s*(\d+)", mouse[1], re.MULTILINE)
    assert battery and dpi
    assert abs(devices["mouse"]["battery"]["numeric_value"] - int(battery[1])) <= 1
    assert devices["mouse"]["dpi"]["numeric_value"] == int(dpi[1])
    assert (
        devices["mouse"]["receiver_serial"]["value"]
        != devices["keyboard"]["receiver_serial"]["value"]
    )


def test_audio_workaround_and_camera(devices):
    dock = devices["dock"]
    assert dock["profile"]["value"] == "output:analog-stereo+input:iec958-stereo"
    assert (
        dock["pcm"]["numeric_value"]
        == parse_pcm(command("amixer", "-c", "Dock", "sget", "PCM"))
        == 99
    )
    assert (
        dock["api.alsa.soft-mixer"]["value"] == dock["api.alsa.ignore-dB"]["value"] == "Увімкнено"
    )
    assert command("systemctl", "--user", "is-enabled", "logi-dock-pcm.timer").strip() == "enabled"
    nodes = command("wpctl", "status", "-n")
    assert "__Headphones__sink" in nodes and re.search(r"__HDMI\d+__sink", nodes)
    assert devices["camera"]["control_count"]["numeric_value"] > 0
    assert devices["camera"]["capture_node"]["value"].startswith("/dev/video")


def controls(device):
    with urlopen(f"http://127.0.0.1:8765/api/{device}/settings", timeout=30) as response:
        return {s["key"]: s for s in json.load(response)["controls"]}


def wait_for_setting(device, key, value):
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        try:
            if controls(device).get(key, {}).get("value") == value:
                return
        except URLError:
            pass
        time.sleep(0.4)
    pytest.fail(f"Пристрій {device} не підтвердив {key} = {value}.")


def native_control(device, key, value):
    helper = Path(__file__).with_name("native_controls.py")
    command("/usr/bin/python3", str(helper), device, key, str(value))


def restore(device, key, value):
    request = Request(
        f"http://127.0.0.1:8765/api/{device}",
        method="PUT",
        headers={"Content-Type": "application/json", "X-Logi-Request": "1"},
        data=json.dumps({"key": key, "value": value}).encode(),
    )
    with urlopen(request, timeout=30) as response:
        result = json.load(response)
        assert not result["unavailable"], result["unavailable"]
        assert next(s for s in result["controls"] if s["key"] == key)["value"] == value


def test_native_dpi_and_daemon_restart(devices):
    mouse = devices["mouse"]
    assert "dpi" in mouse, "Для перевірки повзунка пробудіть MX Master 3S на поточному хості."
    serial = mouse["serial"]["value"]
    setting = controls("mouse")["dpi"]
    original = setting["value"]
    target = original + setting["step"]
    if target > setting["maximum"]:
        target = original - setting["step"]
    command("gtk-launch", "logi-tune-ubuntu")
    try:
        native_control("MX Master 3S", "dpi", target)
        wait_for_setting("mouse", "dpi", target)
        output = command("solaar", "show", serial)
        actual = re.search(r"^\s*Sensitivity \(DPI\)\s*:\s*(\d+)", output, re.MULTILINE)
        assert actual and int(actual[1]) == target
        command("systemctl", "--user", "restart", "logi-tune-ubuntu.service")
        wait_for_setting("mouse", "dpi", target)
    finally:
        with urlopen("http://127.0.0.1:8765/api/mouse", timeout=30) as response:
            fields = json.load(response)["fields"]
        if any(f["key"] == "serial" and f["value"] == serial for f in fields) and (
            controls("mouse").get("dpi", {}).get("value") == target
        ):
            restore("mouse", "dpi", original)


def keyboard_identity():
    with urlopen("http://127.0.0.1:8765/api/keyboard", timeout=30) as response:
        fields = {f["key"]: f["value"] for f in json.load(response)["fields"]}
    return fields["serial"], fields["current_host"]


@contextmanager
def temporary_keyboard_setting(identity, key, value):
    assert keyboard_identity() == identity
    initial = controls("keyboard")[key]["value"]
    try:
        if initial != value:
            native_control("MX Keys S", key, value)
            wait_for_setting("keyboard", key, value)
        yield
    finally:
        if (
            initial != value
            and keyboard_identity() == identity
            and controls("keyboard")[key]["value"] == value
        ):
            restore("keyboard", key, initial)


def solaar_keyboard(serial, key=None):
    args = [key] if key else []
    output = command("solaar", "config", serial, *args)
    return dict(re.findall(r"^(fn-swap|backlight[\w]*) = (.+)$", output, re.MULTILINE))


def test_native_keyboard_settings(devices):
    assert "battery" in devices["keyboard"], "Пробудіть MX Keys S на поточному хості."
    identity = keyboard_identity()
    serial = identity[0]
    command("gtk-launch", "logi-tune-ubuntu")
    initial = controls("keyboard")
    before = solaar_keyboard(serial)
    fn = not initial["fn_swap"]["value"]
    assert before["fn-swap"] == str(not fn)
    with temporary_keyboard_setting(identity, "fn_swap", int(fn)):
        assert solaar_keyboard(serial, "fn-swap")["fn-swap"] == str(fn)
    with temporary_keyboard_setting(identity, "backlight", 3):
        assert solaar_keyboard(serial, "backlight")["backlight"] == "Manual"
        level = controls("keyboard")["light_level"]
        assert not level["disabled"]
        step = level["step"] if level["value"] < level["maximum"] else -level["step"]
        target = level["value"] + step
        with temporary_keyboard_setting(identity, "light_level", target):
            assert int(solaar_keyboard(serial, "backlight_level")["backlight_level"]) == target
    for mode, name in ((255, "Disabled"), (1, "Automatic")):
        with temporary_keyboard_setting(identity, "backlight", mode):
            assert solaar_keyboard(serial, "backlight")["backlight"] == name
            assert controls("keyboard")["light_level"]["disabled"]
    after = solaar_keyboard(serial)
    if before.get("backlight") != "Manual":
        # In Automatic/Disabled modes the firmware reports an ambient-driven level, so it is not comparable.
        before.pop("backlight_level", None)
        after.pop("backlight_level", None)
    assert after == before


def test_camera_preview_framerate(devices):
    assert devices["camera"]["capture_node"]
    request = Request("http://127.0.0.1:8765/api/camera/stream", headers={"X-Logi-Request": "1"})
    arrival = []
    with urlopen(request, timeout=10) as response:
        assert response.getheader("Content-Type", "").startswith("multipart/x-mixed-replace")
        for _ in range(46):
            length = 0
            for _ in range(12):
                line = response.readline(1024)
                if line.lower().startswith(b"content-length:"):
                    length = int(line.split(b":", 1)[1])
                if length and line == b"\r\n":
                    break
            assert 0 < length < 2_000_000
            jpeg = response.read(length)
            assert jpeg.startswith(b"\xff\xd8") and jpeg.endswith(b"\xff\xd9")
            arrival.append(time.monotonic())
    fps = (len(arrival) - 1) / (arrival[-1] - arrival[0])
    assert 10 <= fps <= 18, f"Фактична частота MJPEG {fps:.1f} кадрів/с."


def rename_dock(name):
    request = Request(
        "http://127.0.0.1:8765/api/dock/name",
        method="PUT",
        headers={"Content-Type": "application/json", "X-Logi-Request": "1"},
        data=json.dumps({"name": name}).encode(),
    )
    with urlopen(request, timeout=30) as response:
        result = json.load(response)
    assert not result["unavailable"], result["unavailable"]


def test_dock_equalizer_and_name_roundtrip(devices):
    from backend import dock_hid
    from backend.usb import usb_devices

    usb = usb_devices("0acc")[0]
    original = dock_hid.read_info(usb)
    assert devices["dock"]["dock_name"]["value"] == original.name
    assert original.serial == usb.joinpath("serial").read_text().strip()
    assert "eq_preset" in controls("dock")
    try:
        restore("dock", "eq_preset", 8)
        assert dock_hid.read_info(usb).equalizer.preset == 8
        restore("dock", "eq_band_5", 20)
        assert dock_hid.read_info(usb).equalizer == (4, (0, 0, 0, 0, 20))
        rename_dock("Logi Dock Test")
        assert dock_hid.read_info(usb).name == "Logi Dock Test"
    finally:
        rename_dock(original.name)
        dock_hid.write_equalizer(usb, original.equalizer.preset, original.equalizer.bands)
    after = dock_hid.read_info(usb)
    assert (after.name, after.equalizer) == (original.name, original.equalizer)
    assert parse_pcm(command("amixer", "-c", "Dock", "sget", "PCM")) == 99
