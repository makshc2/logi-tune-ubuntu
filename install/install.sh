#!/bin/sh
# Встановлення панелі Logitech для поточного користувача.
# Каталог застосунку — це каталог, з якого клонований репозиторій (шлях підставляється автоматично).
#
# Використання: install/install.sh [--no-build] [--with-udev] [--no-start] [--dock-fix]
#   --no-build   не збирати Python-середовище й фронтенд (використати наявні)
#   --with-udev  встановити udev-правило (потребує sudo)
#   --no-start   не вмикати та не запускати службу
#   --dock-fix   обхід тихого динаміка Logi Dock: скрипт PCM, таймер і конфіг WirePlumber
set -eu

build=1 udev=0 start=1 dockfix=0
for arg in "$@"; do
    case "$arg" in
        --no-build) build=0 ;;
        --with-udev) udev=1 ;;
        --no-start) start=0 ;;
        --dock-fix) dockfix=1 ;;
        -h|--help) sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Невідомий параметр: $arg" >&2; exit 2 ;;
    esac
done

APP_DIR=$(cd "$(dirname "$0")/.." && pwd -P)
case "$APP_DIR" in
    *[!A-Za-z0-9._/+-]*)
        echo "Шлях $APP_DIR містить пробіли чи спеціальні символи. Перенесіть проєкт у простіший каталог." >&2
        exit 1 ;;
esac

need() { command -v "$1" >/dev/null 2>&1 || { echo "Потрібна програма: $1. $2" >&2; exit 1; }; }
need systemctl "Потрібен systemd."
need python3 "Встановіть python3."
python3 - <<'PY' || { echo "Потрібні python3-gi, gir1.2-gtk-3.0 та gir1.2-webkit2-4.1 (sudo apt install python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1)." >&2; exit 1; }
import gi
gi.require_version("Gtk", "3.0")
gi.require_version("WebKit2", "4.1")
PY

if [ "$build" = 1 ]; then
    need uv "Див. https://docs.astral.sh/uv/."
    (cd "$APP_DIR" && uv sync --locked --no-dev)
    if [ ! -f "$APP_DIR/frontend/dist/index.html" ]; then
        need npm "Потрібен Node.js 22.12+ для збірки інтерфейсу."
        npm --prefix "$APP_DIR/frontend" ci
        npm --prefix "$APP_DIR/frontend" run build
    fi
fi
[ -x "$APP_DIR/.venv/bin/python" ] || { echo "Немає $APP_DIR/.venv. Запустіть без --no-build." >&2; exit 1; }
[ -f "$APP_DIR/frontend/dist/index.html" ] || { echo "Немає зібраного інтерфейсу frontend/dist. Запустіть без --no-build." >&2; exit 1; }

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
    echo "Правило udev встановлено. Перепідключіть пристрої Logitech."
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
    echo "Щоб конфіг WirePlumber набув чинності, перепідключіть дока або виконайте: systemctl --user restart wireplumber"
fi
if [ "$start" = 1 ]; then
    systemctl --user enable logi-tune-ubuntu.service
    systemctl --user restart logi-tune-ubuntu.service
fi

echo "Готово. Застосунок: $APP_DIR"
echo "Запуск: знайдіть «Панель Logitech» у меню застосунків або виконайте gtk-launch logi-tune-ubuntu"
[ "$udev" = 1 ] || echo "Якщо немає доступу до пристроїв: install/install.sh --no-build --with-udev"
