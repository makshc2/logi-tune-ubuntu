#!/bin/sh
# Removes the Logitech panel for the current user.
# Usage: install/uninstall.sh [--purge] [--with-udev]
#   --purge      also remove settings and state (~/.config|~/.local/state/logi-tune-ubuntu)
#   --with-udev  remove the udev rule (needs sudo)
# The quiet-speaker workaround (PCM script, timer, WirePlumber config) is always removed.
# The code directory and GNOME Keyring entries (calendar) are left untouched.
set -eu

purge=0 udev=0
for arg in "$@"; do
    case "$arg" in
        --purge) purge=1 ;;
        --with-udev) udev=1 ;;
        -h|--help) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
done

systemctl --user disable --now logi-tune-ubuntu.service 2>/dev/null || true
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/logi-tune-ubuntu.service"
systemctl --user disable --now logi-dock-pcm.timer 2>/dev/null || true
rm -f "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/logi-dock-pcm.service" \
    "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/logi-dock-pcm.timer" \
    "${XDG_CONFIG_HOME:-$HOME/.config}/wireplumber/wireplumber.conf.d/logi-dock.conf" \
    "$HOME/.local/bin/logi-dock-pcm.sh"
rm -f "${XDG_DATA_HOME:-$HOME/.local/share}/applications/logi-tune-ubuntu.desktop"
systemctl --user daemon-reload

if [ "$purge" = 1 ]; then
    rm -rf "${XDG_CONFIG_HOME:-$HOME/.config}/logi-tune-ubuntu" "${XDG_STATE_HOME:-$HOME/.local/state}/logi-tune-ubuntu"
fi
if [ "$udev" = 1 ]; then
    sudo rm -f /etc/udev/rules.d/70-logi-tune-ubuntu.rules
    sudo udevadm control --reload-rules
fi
echo "Removed."
