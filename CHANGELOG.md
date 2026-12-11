# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Screenshots (sample data) in the README and on the GitHub Pages site.
- Issue templates (bug report, unsupported device), `SECURITY.md` and a Support section in the README.

### Fixed
- Assigned mouse and keyboard buttons did nothing after a service start until the buttons page was opened: the virtual keyboard is now created at startup, and again on a press if it is missing.

## [0.1.1] - 2026-12-06

### Added
- `.deb` package (`packaging/deb/build.sh`, built in an Ubuntu 24.04 container) with a bundled Python 3.12 runtime; verified on Ubuntu 24.04 and 26.04 (install, upgrade, remove, purge).
- The PCM repair script is looked up in `~/.local/bin` first, then in the application's `install/` directory.

### Changed
- `install/install.sh` rebuilds the UI when the frontend sources are newer than the build, so re-running it after an update picks up UI changes.
- README: added an "Updating" section.

## [0.1.0] - 2026-12-06

First public release (pre-release / beta).

### Added
- English localization of the panel, tray, GUI window and service messages; language selector in the panel (`GET`/`PUT /api/language`), default from the system locale.
- Panel for Logi Dock: PipeWire volume/mute, default input/output, digital-mic profile, headset capture, name and equalizer over HID, firmware and serial, sound test.
- Panel for C920 PRO: V4L2 controls, live preview, mirror, save frame.
- Panel for MX Master 3S and MX Keys S over HID++: battery, Easy-Switch hosts, DPI, SmartShift, wheels, F1–F12 mode, backlight.
- Google Calendar block (secret iCal URL, system calendars or OAuth Desktop client; read-only), with secrets in GNOME Keyring.
- Dock-light reminders before calendar meetings.
- Experimental button assignment through `/dev/uinput`.
- GNOME window and tray indicator with battery levels; local FastAPI service on `127.0.0.1:8765`.
- `install/install.sh` and `install/uninstall.sh` (user systemd service, desktop entry, optional udev rules, optional `--dock-fix` for the quiet-speaker workaround).
- GitHub Actions CI (ruff, pytest, frontend typecheck/tests/build, shell syntax checks).
- English README; the full reference remains in `README.uk.md`.
- English installer messages; the desktop entry and systemd unit are localized (English default, Ukrainian translation).

### Known limitations
- Verified only on one machine (Ubuntu GNOME Wayland, one hardware set).
- The documentation is partly Ukrainian only.
- RightLight, RightSight, firmware updates, Logitech ID and telemetry are out of scope.

[Unreleased]: https://github.com/makshc2/logi-tune-ubuntu/compare/v0.1.1...HEAD
[0.1.1]: https://github.com/makshc2/logi-tune-ubuntu/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/makshc2/logi-tune-ubuntu/releases/tag/v0.1.0
