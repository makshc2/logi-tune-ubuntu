import unittest

from backend.dock import parse_pcm


class PcmTest(unittest.TestCase):
    def test_playback_after_limits(self):
        output = """Simple mixer control 'PCM',0
  Playback channels: Mono
  Limits: Playback 0 - 99
  Mono: Playback 99 [100%] [0.39dB] [on]
"""
        self.assertEqual(parse_pcm(output), 99)

    def test_silent_dock(self):
        self.assertEqual(parse_pcm("  Mono: Playback 0 [0%] [0.00dB] [on]"), 0)

    def test_never_uses_limits_or_capture(self):
        for line in ("Limits: Playback 0 - 99", "Mono: Capture 31 [100%] [on]", ""):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_pcm(line)


def test_repair_checks_actual_playback_before_invoking_script(monkeypatch):
    from backend import dock

    usb = object()
    volume = [99]
    commands = []
    monkeypatch.setattr(dock, "usb_devices", lambda _: [usb])
    monkeypatch.setattr(dock, "read_pcm", lambda _: volume[0])
    monkeypatch.setattr(
        dock,
        "read_dock",
        lambda: {"fields": [{"key": "pcm", "numeric_value": volume[0]}], "unavailable": None},
    )

    def run(*command):
        commands.append(command)
        volume[0] = 99

    monkeypatch.setattr(dock, "run", run)
    assert dock.repair_pcm()["unavailable"] is None
    assert not commands
    volume[0] = 0
    assert dock.repair_pcm()["unavailable"] is None
    assert commands == [(dock.pcm_script(),)]


def test_pcm_script_prefers_user_copy_then_bundled(tmp_path, monkeypatch):
    from pathlib import Path

    from backend import dock

    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    bundled = Path(dock.__file__).resolve().parents[1] / "install" / dock.PCM_SCRIPT
    assert bundled.is_file()
    assert dock.pcm_script() == str(bundled)
    user = tmp_path / ".local/bin" / dock.PCM_SCRIPT
    user.parent.mkdir(parents=True)
    user.write_text("#!/bin/sh\n")
    assert dock.pcm_script() == str(user)
