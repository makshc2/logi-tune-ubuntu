#!/bin/sh
# Видалення панелі Logitech для поточного користувача.
# Використання: install/uninstall.sh [--purge] [--with-udev]
#   --purge      видалити також налаштування й стан (~/.config|~/.local/state/logi-tune-ubuntu)
#   --with-udev  видалити udev-правило (потребує sudo)
# Обхід тихого динаміка Logi Dock (скрипт PCM, таймер, конфіг WirePlumber) видаляється завжди.
# Каталог із кодом і GNOME Keyring (календар) не чіпаються.
set -eu

purge=0 udev=0
for arg in "$@"; do
    case "$arg" in
        --purge) purge=1 ;;
        --with-udev) udev=1 ;;
        -h|--help) sed -n '2,7p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Невідомий параметр: $arg" >&2; exit 2 ;;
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
echo "Видалено."
