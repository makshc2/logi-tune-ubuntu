# Logitech Panel for Ubuntu: an unofficial Logi Tune alternative for Linux

English · [Українська](README.uk.md)

Logitech's Logi Tune app has no Linux version. **Logitech Panel** is an unofficial, open-source control panel for Logitech devices on Ubuntu (GNOME): the **Logi Dock**, the **C920 PRO** webcam, the **MX Master 3S** mouse and the **MX Keys S** keyboard. It talks to the hardware directly (HID++, vendor HID, V4L2, PipeWire) and does not need Logitech software or the cloud. Settings are applied immediately and read back from the device.

> **Unofficial.** This project is not affiliated with, endorsed by, or sponsored by Logitech. "Logitech", "Logi", "Logi Tune" and device names are trademarks of their owners and are used only to identify compatible hardware. No Logitech binaries, models or firmware are included.

## Screenshots

<p align="center">
  <img src="docs/screenshots/dock.png" alt="Logitech Panel: Logi Dock page with speaker and microphone volume and a five-band equalizer" width="230">
  <img src="docs/screenshots/calendar.png" alt="Logitech Panel: Google Calendar block with meetings and Join buttons" width="230">
  <img src="docs/screenshots/mouse.png" alt="Logitech Panel: MX Master 3S page with DPI, SmartShift and Easy-Switch hosts" width="230">
  <img src="docs/screenshots/keyboard.png" alt="Logitech Panel: MX Keys S page with F1-F12 mode and backlight settings" width="230">
</p>

*Logi Dock, calendar reminders, MX Master 3S and MX Keys S pages. The screenshots use sample data.*

## Supported devices

| Device | What you can do |
|---|---|
| Logi Dock | Speaker and microphone volume/mute (PipeWire), default input/output, digital-mic profile, headset capture level and mute. Dock name and equalizer (presets and five bands) over HID. Firmware version and serial number. "Test sound" plays a message through the dock speaker. |
| C920 PRO | V4L2 controls: zoom, brightness, focus, exposure, white balance and more (auto modes gate the manual ones). Live preview (640 × 480, ~15 fps), mirror, save frame as PNG. |
| MX Master 3S | Battery, Easy-Switch hosts, DPI, SmartShift mode and threshold, wheel direction and resolution. |
| MX Keys S | Battery, hosts, F1–F12 mode for the current host, backlight modes and manual brightness. |

Also included: a Google Calendar block on the dock page (read-only; secret iCal URL, system calendars, or your own OAuth Desktop client), dock-light reminders before meetings, experimental button assignment, and a tray indicator with battery levels.

Mouse and keyboard writes require the device to be active on this Easy-Switch host. Every write verifies the paired device first and reads the value back afterwards.

**Tested on:** ASUS ExpertBook B1502CVA, Ubuntu GNOME (Wayland), Logi Dock firmware 1.6.28, C920 PRO, MX Master 3S and MX Keys S over Bolt. Other hardware revisions and desktops are untested. Reports are welcome.

## Install

Requirements: Ubuntu with systemd, PipeWire/WirePlumber, Python 3.12+, [uv](https://docs.astral.sh/uv/), Node.js 22.12+ with npm (to build the UI), and the system packages `python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1` (plus `gir1.2-ayatanaappindicator3-0.1` for the tray indicator). GStreamer with `pipewiresrc`, `videorate`, `videoconvert`, `jpegenc` and `multipartmux` is needed for the camera preview.

```sh
git clone https://github.com/makshc2/logi-tune-ubuntu.git ~/logi-tune-ubuntu
cd ~/logi-tune-ubuntu
install/install.sh --with-udev      # --with-udev uses sudo to install USB access rules
gtk-launch logi-tune-ubuntu          # or open "Logitech Panel" from the GNOME app menu
```

`install/install.sh` options: `--no-build` (reuse existing venv/UI), `--with-udev`, `--no-start`, `--dock-fix` (see below). It installs a user systemd service (`logi-tune-ubuntu.service`) and a desktop entry pointing at the checkout, so keep the clone where it is. The path must contain only letters, digits and `._/+-`.

Uninstall: `install/uninstall.sh [--purge] [--with-udev]`.

Useful commands:

```sh
systemctl --user status logi-tune-ubuntu.service
journalctl --user -u logi-tune-ubuntu.service -b
systemctl --user restart logi-tune-ubuntu.service   # after updating the code
```

### Install from a .deb (Ubuntu 24.04+, amd64)

No Node.js, uv or build step is needed. Download `logi-tune-ubuntu_<version>_amd64.deb` from the [Releases](https://github.com/makshc2/logi-tune-ubuntu/releases) page and install it with apt, which pulls in the dependencies:

```sh
sudo apt install ./logi-tune-ubuntu_0.1.1-1_amd64.deb
```

The package installs the app under `/usr/lib/logi-tune-ubuntu` with its own Python 3.12 runtime, a user service and desktop entry, the USB udev rule, and the quiet-speaker workaround (PCM timer and WirePlumber rule). The service is enabled for every user at login and restarted for users who are logged in during the install. Find "Logitech Panel" in the application menu. `sudo apt remove logi-tune-ubuntu` stops and removes it; your settings in `~/.local/state/logi-tune-ubuntu` are never touched. To disable the quiet-speaker workaround: `systemctl --user disable --now logi-dock-pcm.timer`. Verify the file with `sha256sum` against the value in the release notes. Build it yourself with `packaging/deb/build.sh` (needs Docker; output in `dist/`). Do not mix the .deb with `install/install.sh`: use one or the other.

### USB access

`install/70-logi-tune-ubuntu.rules` grants the active session access (uaccess) to the hidraw nodes of the supported models, the C920 V4L2 node and `/dev/uinput` (needed for assigned key combinations). Install it with `--with-udev` or manually:

```sh
sudo install -m644 install/70-logi-tune-ubuntu.rules /etc/udev/rules.d/
sudo udevadm control --reload-rules
```

Reconnect the devices afterwards. For launching commands and `.desktop` files from button assignments, import the session environment before (re)starting the service: `systemctl --user import-environment WAYLAND_DISPLAY DBUS_SESSION_BUS_ADDRESS`.

### Quiet Logi Dock speaker workaround

The WirePlumber rule uses the 0.5 configuration format (Ubuntu 25.04 and newer); WirePlumber 0.4 (Ubuntu 24.04) ignores it, while the PCM timer still works there.

The dock's PCM control reports a 0.00–0.39 dB scale, so hardware volume can drop PCM to zero. `install/install.sh --dock-fix` installs:

- `~/.local/bin/logi-dock-pcm.sh` — sets PCM back to 100% (reads as 99) when it drifts;
- `logi-dock-pcm.service` / `.timer` — runs the script at start and every 2 minutes;
- `~/.config/wireplumber/wireplumber.conf.d/logi-dock.conf` — enables `api.alsa.soft-mixer` and `api.alsa.ignore-dB` for the dock card (any serial number).

Reconnect the dock or run `systemctl --user restart wireplumber` afterwards. For speakerphone use pick the "analog output + digital microphone" profile. Check the state with:

```sh
wpctl status -n
amixer -c Dock sget PCM          # Playback should be 99
wpctl inspect <dock card id>     # both ALSA properties should be true
```

The panel also shows a **Repair PCM** button when the value deviates.

### Optional

- Tray indicator: needs an AppIndicator host (default in Ubuntu GNOME). Without it, closing the window quits the GUI.
- `desktop/focus-monitor@logi-tune.local` — a GNOME Shell extension that reports the active window's monitor to the panel. It is not installed by `install.sh`.

## Updating

```sh
cd ~/logi-tune-ubuntu
git fetch --tags
git checkout v0.1.1        # pick a tag from the Releases page, or: git checkout main && git pull
install/install.sh         # add --with-udev / --dock-fix again only if you want them re-applied
```

`install/install.sh` is safe to re-run: it re-syncs the Python dependencies, rebuilds the UI when the frontend sources changed, regenerates the service unit and desktop entry, and restarts the service (reopen the panel window afterwards). Your settings in `~/.local/state/logi-tune-ubuntu` and the calendar selection are kept. Read [CHANGELOG.md](CHANGELOG.md) before updating. If you checked out a tag, you are in a detached HEAD state: that is expected, switch to another tag the same way. For a Python-only change, `git checkout` plus `systemctl --user restart logi-tune-ubuntu.service` is enough. `install/uninstall.sh --purge` removes the settings too.

## Google Calendar

The dock page can show meetings for the next seven days and open Meet, Teams or Zoom links. Access is read-only. Connect with a secret iCal address (no Google Cloud project) or your own OAuth Desktop client (`calendar.events.readonly`). Secrets are stored in GNOME Keyring, never in the repository, state files or logs. See [docs/calendar-google.md](docs/calendar-google.md) (Ukrainian).

This is the only part that talks to the cloud: `accounts.google.com`, `oauth2.googleapis.com` and `www.googleapis.com`; other hosts are rejected.

## Language

The panel, the tray indicator and the service messages support Ukrainian (`uk`) and English (`en`).

- By default the language comes from `LC_ALL`, `LC_MESSAGES`, `LANGUAGE` and `LANG` (the first non-empty one; `uk*` selects Ukrainian, anything else English).
- The **Language** selector in the panel (Auto, Українська, English) saves the choice to `$XDG_STATE_HOME/logi-tune-ubuntu/language.json` (`~/.local/state/...` by default).
- API: `GET /api/language` returns `{"preference", "language", "supported"}`; `PUT /api/language` takes `{"preference": "auto|uk|en"}` and requires the `X-Logi-Request: 1` header.
- The tray indicator and the GUI window pick up a change within 15 seconds.
- To add a new text, add the key to `frontend/src/i18n/uk.ts` and `en.ts` (panel) or `backend/locales/uk.json` and `en.json` (service, tray, window). Parity tests fail when a key or placeholder is missing in one catalog.

## Support and bug reports

Found a problem? [Open an issue](https://github.com/makshc2/logi-tune-ubuntu/issues/new/choose) and fill in the form (version, Ubuntu version, devices, logs). Useful commands:

```sh
dpkg -s logi-tune-ubuntu | grep ^Version        # or: git describe --tags
journalctl --user -u logi-tune-ubuntu.service -b --no-pager | tail -100
lsusb | grep 046d
```

Before posting, remove anything private from logs: iCal URLs, tokens, calendar or meeting names, device serial numbers. For security problems use the [private advisory form](https://github.com/makshc2/logi-tune-ubuntu/security/advisories/new) and read [SECURITY.md](SECURITY.md). This is a spare-time project: replies may take a while, and only the hardware listed above is supported.

## Security model

The service listens on `127.0.0.1:8765` only and has no authentication: any local process can use it. Write requests and the camera stream require the `X-Logi-Request: 1` header, which the app window sends automatically. Do not expose the port to the network.

## Development

```sh
uv sync --locked
npm --prefix frontend ci
uv run ruff check .
uv run pytest -q                                  # hardware (live) tests are excluded
npm --prefix frontend run typecheck
node --test frontend/tests/*.test.ts
npm --prefix frontend run build
```

`./install/check-resources` refuses to continue on a loaded or low-memory machine; run builds and tests one at a time. Live tests (`uv run pytest -m live -q`) change real device settings and restore them; they need the devices connected and the camera free. Protocol notes: [docs/dock-protocol.md](docs/dock-protocol.md), capturing dock traffic: [docs/capture-dock.md](docs/capture-dock.md). Most other documentation is currently in Ukrainian (see [README.uk.md](README.uk.md) for the full reference, including the HTTP API).

## Compatibility with Solaar

The HID++ client uses its own software ID `0x06`; Solaar uses `0x0B`, so their replies do not collide.

## License

[GNU GPL v3](LICENSE). Third-party dependencies keep their own licenses.
