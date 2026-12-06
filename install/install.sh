#!/bin/sh
# Installs the Logitech panel for the current user.
# The application directory is the checkout this script lives in (its path is substituted automatically).
#
# Usage: install/install.sh [--no-build] [--with-udev] [--no-start] [--dock-fix]
#   --no-build   do not build the Python environment and frontend (reuse existing ones)
#   --with-udev  install the udev rule (needs sudo)
#   --no-start   do not enable or start the service
#   --dock-fix   quiet Logi Dock speaker workaround: PCM script, timer and WirePlumber config
set -eu

build=1 udev=0 start=1 dockfix=0
for arg in "$@"; do
    case "$arg" in
        --no-build) build=0 ;;
        --with-udev) udev=1 ;;
        --no-start) start=0 ;;
        --dock-fix) dockfix=1 ;;
        -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

APP_DIR=$(cd "$(dirname "$0")/.." && pwd -P)
case "$APP_DIR" in
    *[!A-Za-z0-9._/+-]*)
        echo "The path $APP_DIR contains spaces or special characters. Move the project to a simpler directory (letters, digits and ._/+- only)." >&2
        exit 1 ;;
esac

need() { command -v "$1" >/dev/null 2>&1 || { echo "Required program: $1. $2" >&2; exit 1; }; }
need systemctl "systemd is required."
need python3 "Install python3."
python3 - <<'PY' || { echo "python3-gi, gir1.2-gtk-3.0 and gir1.2-webkit2-4.1 are required (sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1)." >&2; exit 1; }
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
PY

if [ "$build" = 1 ]; then
    need uv "See https://docs.astral.sh/uv/."
    (cd "$APP_DIR" && uv sync --locked --no-dev)
    dist="$APP_DIR/frontend/dist/index.html"
    # Build the UI when it is missing or any frontend source is newer than the build (e.g. after an update).
    if [ ! -f "$dist" ] || [ -n "$(find "$APP_DIR/frontend/src" "$APP_DIR/frontend/index.html" "$APP_DIR/frontend/package-lock.json" -newer "$dist" -print -quit)" ]; then
        need npm "Node.js 22.12+ is required to build the UI."
        npm --prefix "$APP_DIR/frontend" ci
        npm --prefix "$APP_DIR/frontend" run build
    fi
fi
[ -x "$APP_DIR/.venv/bin/python" ] || { echo "$APP_DIR/.venv is missing. Run without --no-build." >&2; exit 1; }
[ -f "$APP_DIR/frontend/dist/index.html" ] || { echo "The built UI frontend/dist is missing. Run without --no-build." >&2; exit 1; }

unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
apps_dir="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$unit_dir" "$apps_dir"
sed "s#@APP_DIR@#$APP_DIR#g" "$APP_DIR/install/logi-tune-ubuntu.service.in" > "$unit_dir/logi-tune-ubuntu.service"
sed "s#@APP_DIR@#$APP_DIR#g" "$APP_DIR/install/logi-tune-ubuntu.desktop.in" > "$apps_dir/logi-tune-ubuntu.desktop"
chmod 644 "$unit_dir/logi-tune-ubuntu.service" "$apps_dir/logi-tune-ubuntu.desktop"
command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$apps_dir" || true

if [ "$udev" = 1 ]; then
    sudo install -m644 "$APP_DIR/install/70-logi-tune-ubuntu.rules" /etc/udev/rules.d/70-logi-tune-ubuntu.rules
    sudo udevadm control --reload-rules
    sudo udevadm trigger
    echo "udev rule installed. Reconnect your Logitech devices."
fi

if [ "$dockfix" = 1 ]; then
    install -Dm755 "$APP_DIR/install/logi-dock-pcm.sh" "$HOME/.local/bin/logi-dock-pcm.sh"
    install -Dm644 "$APP_DIR/install/logi-dock-pcm.service" "$unit_dir/logi-dock-pcm.service"
    install -Dm644 "$APP_DIR/install/logi-dock-pcm.timer" "$unit_dir/logi-dock-pcm.timer"
    install -Dm644 "$APP_DIR/install/wireplumber/logi-dock.conf" \
        "${XDG_CONFIG_HOME:-$HOME/.config}/wireplumber/wireplumber.conf.d/logi-dock.conf"
fi

systemctl --user daemon-reload
if [ "$dockfix" = 1 ] && [ "$start" = 1 ]; then
    systemctl --user enable --now logi-dock-pcm.timer
    echo "For the WirePlumber config to take effect, reconnect the dock or run: systemctl --user restart wireplumber"
fi
if [ "$start" = 1 ]; then
    systemctl --user enable logi-tune-ubuntu.service
    systemctl --user restart logi-tune-ubuntu.service
fi

echo "Done. Application: $APP_DIR"
echo "Launch: find \"Logitech Panel\" in the application menu or run: gtk-launch logi-tune-ubuntu"
[ "$udev" = 1 ] || echo "If you have no access to the devices: install/install.sh --no-build --with-udev"
