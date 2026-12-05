import json
import logging
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

DEVICE_LABELS = {"mouse": "Миша", "keyboard": "Клавіатура"}
DEVICE_STATES = {
    "reading": "зчитування",
    "offline": "від’єднано",
    "error": "помилка читання",
}
BATTERY_STATES = {
    0: "розряджається",
    1: "заряджається",
    2: "майже заряджено",
    3: "заряджено",
    4: "повільно заряджається",
    5: "помилка батареї",
    6: "температурна помилка",
}
WATCHER = "org.kde.StatusNotifierWatcher"
HOST_PROPERTY = "IsStatusNotifierHostRegistered"
log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Battery:
    label: str
    percent: int | None = None
    state: int | None = None
    unavailable: str | None = None

    @property
    def charging(self):
        return self.state in (1, 2, 4)

    @property
    def discharging(self):
        return self.state == 0 and self.percent is not None

    @property
    def color(self):
        if self.percent is None:
            return "#9a9a9a"
        if self.charging:
            return "#38bdf8"
        if self.percent <= 20:
            return "#f07167"
        if self.percent <= 49:
            return "#e6b35a"
        return "#c9edaa"

    @property
    def text(self):
        if self.unavailable:
            return f"{self.label} · {self.unavailable}"
        charge = f"{self.percent}%" if self.percent is not None else "· заряд невідомий"
        state_text = BATTERY_STATES.get(self.state, "стан невідомий")
        return f"{self.label} {charge} · {state_text}"


def unavailable_batteries(reason):
    return tuple(Battery(label, unavailable=reason) for label in DEVICE_LABELS.values())


def normalize_batteries(payload):
    if not isinstance(payload, dict) or not isinstance(payload.get("devices"), list):
        raise TypeError("Invalid device inventory")
    devices = {
        device["id"]: device
        for device in payload["devices"]
        if isinstance(device, dict) and isinstance(device.get("id"), str)
    }
    batteries = []
    for device_id, label in DEVICE_LABELS.items():
        device = devices.get(device_id, {})
        status = device.get("status")
        if status != "ready":
            reason = DEVICE_STATES.get(status) if isinstance(status, str) else None
            batteries.append(Battery(label, unavailable=reason or "пристрій недоступний"))
            continue
        raw_fields = device.get("fields")
        fields = {
            field["key"]: field.get("numeric_value")
            for field in (raw_fields if isinstance(raw_fields, list) else [])
            if isinstance(field, dict) and isinstance(field.get("key"), str)
        }
        percent = fields.get("battery")
        state = fields.get("battery_state")
        batteries.append(
            Battery(
                label,
                percent if type(percent) is int and 0 <= percent <= 100 else None,
                state if type(state) is int and state in BATTERY_STATES else None,
            )
        )
    return tuple(batteries)


def battery_svg(batteries):
    parts = ['<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24">']
    for x, device_id, battery in zip((1, 13), DEVICE_LABELS, batteries, strict=True):
        color = battery.color
        parts.extend(
            (
                f'<g id="{device_id}" transform="translate({x} 0)">',
                f'<rect x="3" y="1.5" width="4" height="2" rx="0.5" fill="{color}"/>',
                (
                    f'<rect x="0.75" y="3.5" width="8.5" height="15" rx="1.5" '
                    f'fill="none" stroke="{color}" stroke-width="1.5"/>'
                ),
            )
        )
        if battery.percent:
            height = 13.5 * battery.percent / 100
            parts.append(
                f'<clipPath id="{device_id}-slot">'
                '<rect x="1.5" y="4.25" width="7" height="13.5" rx="0.75"/></clipPath>'
                f'<rect class="level" x="1.5" y="{17.75 - height:g}" width="7" height="{height:g}" '
                f'fill="{color}" clip-path="url(#{device_id}-slot)"/>'
            )
        if battery.charging:
            parts.append(
                '<path class="charging" d="M6.3 5.5 L2.3 11.5 H4.6 L3.9 16.5 L7.7 10 '
                'H5.3 Z" fill="#fff" stroke="#0b1220" stroke-width="0.8" stroke-linejoin="round"/>'
            )
        if battery.discharging:
            parts.append(
                '<path class="discharging" d="M3.5 6 H6.5 V10.5 H8 L5 16 L2 10.5 H3.5 Z" '
                'fill="#fff" stroke="#0b1220" stroke-width="0.8" stroke-linejoin="round"/>'
            )
        meter = 8.5 * (battery.percent or 0) / 100
        parts.append(
            '<rect class="track" x="0.75" y="20.5" width="8.5" height="3" fill="#5a5a5a"/>'
        )
        if meter:
            parts.append(
                f'<rect class="meter" x="0.75" y="20.5" width="{meter:g}" height="3" fill="{color}"/>'
            )
        parts.append("</g>")
    parts.append("</svg>")
    return "".join(parts)


def read_batteries():
    connection = HTTPConnection("127.0.0.1", 8765, timeout=3)
    try:
        connection.request("GET", "/api/devices")
        with connection.getresponse() as response:
            if response.status != 200:
                raise ValueError("Device inventory unavailable")
            return normalize_batteries(json.load(response))
    finally:
        connection.close()


class BatteryPoller:
    def __init__(self, glib, publish, read=read_batteries):
        self.glib = glib
        self.publish = publish
        self.read = read
        self.timer = None
        self.running = False
        self.closed = False

    def start(self):
        if not self.closed and not self.running and self.timer is None:
            self.running = True
            Thread(target=self.fetch, daemon=True).start()

    def fetch(self):
        try:
            batteries = self.read()
        except (OSError, HTTPException, TypeError, ValueError):
            batteries = unavailable_batteries("служба недоступна")
        self.glib.idle_add(self.completed, batteries)

    def completed(self, batteries):
        self.running = False
        if not self.closed:
            self.publish(batteries)
            self.timer = self.glib.timeout_add(8000, self.tick)
        return False

    def tick(self):
        self.timer = None
        self.start()
        return False

    def stop(self):
        self.closed = True
        if self.timer is not None:
            self.glib.source_remove(self.timer)
            self.timer = None


class TrayPresence:
    def __init__(self, hold, release, quit, is_visible):
        self.hold = hold
        self.release = release
        self.quit = quit
        self.is_visible = is_visible
        self.available = False

    def update(self, available):
        if available == self.available:
            return
        self.available = available
        if available:
            self.hold()
        else:
            self.release()
            if not self.is_visible():
                self.quit()

    def close(self):
        if self.available:
            self.available = False
            self.release()


def connect_activation(indicator, signal_lookup, toggle):
    for signal in ("activate-event", "activate"):
        if signal_lookup(signal, indicator.__gtype__):
            return indicator.connect(signal, lambda *_: toggle())
    return None


def set_tooltip(indicator, text):
    if hasattr(indicator, "set_tooltip_title") and hasattr(indicator, "set_tooltip_body"):
        title, _, body = text.partition("\n")
        indicator.set_tooltip_title(title)
        indicator.set_tooltip_body(body)
        return
    for name in ("tooltip", "tool-tip"):
        prop = indicator.find_property(name)
        if prop is not None and prop.value_type.name == "gchararray":
            indicator.set_property(name, text)
            return
    setter = getattr(indicator, "set_tooltip", None) or getattr(indicator, "set_tool_tip", None)
    if setter is not None:
        setter(text)


class Tray:
    @classmethod
    def create(cls, toggle, quit, host_changed, show_panel):
        import gi

        try:
            gi.require_version("AyatanaAppIndicator3", "0.1")
            from gi.repository import AyatanaAppIndicator3, Gio, GLib, GObject, Gtk
        except (ImportError, ValueError):
            return None
        try:
            return cls(
                AyatanaAppIndicator3,
                Gio,
                GLib,
                GObject,
                Gtk,
                toggle,
                quit,
                host_changed,
                show_panel,
            )
        except (GLib.Error, OSError) as error:
            log.warning("Індикатор батарей недоступний: %s", error)
            return None

    def __init__(self, ayatana, gio, glib, gobject, gtk, toggle, quit, host_changed, show_panel):
        self.gio = gio
        self.glib = glib
        self.host_changed = host_changed
        self.closed = False
        self.host_registered = False
        self.indicator_connected = False
        self.watcher = gio.DBusProxy.new_for_bus_sync(
            gio.BusType.SESSION,
            gio.DBusProxyFlags.DO_NOT_AUTO_START,
            None,
            WATCHER,
            "/StatusNotifierWatcher",
            WATCHER,
            None,
        )
        self.host_query = None
        self.icons = TemporaryDirectory(prefix="logi-tune-", dir=glib.get_user_runtime_dir())
        self.icon = None
        self.svg = None
        self.revision = 0
        self.active = ayatana.IndicatorStatus.ACTIVE
        self.passive = ayatana.IndicatorStatus.PASSIVE
        self.indicator = ayatana.Indicator.new(
            "logi-tune", "preferences-desktop-peripherals", ayatana.IndicatorCategory.HARDWARE
        )
        self.indicator.set_title("Панель Logitech")
        self.indicator.set_icon_theme_path(self.icons.name)

        menu = gtk.Menu()
        self.status_items = [gtk.MenuItem() for _ in DEVICE_LABELS]
        for item in self.status_items:
            item.set_sensitive(False)
            menu.append(item)
        menu.append(gtk.SeparatorMenuItem())
        self.toggle_item = gtk.MenuItem.new_with_label("Сховати панель")
        self.toggle_item.connect("activate", lambda *_: toggle())
        menu.append(self.toggle_item)
        self.display = menu.get_display()
        monitor_items = []

        def update_monitors(*_):
            for item in monitor_items:
                item.destroy()
            monitor_items.clear()
            if self.display.get_n_monitors() < 2:
                return
            for index in range(self.display.get_n_monitors()):
                monitor = self.display.get_monitor(index)
                area = monitor.get_geometry()
                label = f"Показати на моніторі {index + 1} ({area.width}×{area.height})"
                item = gtk.MenuItem.new_with_label(label)
                item.connect("activate", lambda _, target=monitor: show_panel(target))
                menu.insert(item, len(self.status_items) + 2 + index)
                item.show()
                monitor_items.append(item)

        self.monitor_handlers = [
            self.display.connect_after(signal, update_monitors)
            for signal in ("monitor-added", "monitor-removed")
        ]
        update_monitors()
        exit_item = gtk.MenuItem.new_with_label("Вийти")
        exit_item.connect("activate", lambda *_: quit())
        menu.append(exit_item)
        menu.show_all()
        self.indicator.set_menu(menu)
        self.activation_handler = connect_activation(self.indicator, gobject.signal_lookup, toggle)
        self.connection_handler = self.indicator.connect("connection-changed", self.connected)
        self.watcher_handlers = (
            self.watcher.connect("notify::g-name-owner", self.refresh_host),
            self.watcher.connect("g-properties-changed", self.refresh_host),
            self.watcher.connect("g-signal", self.watcher_signal),
        )
        self.publish(unavailable_batteries("зчитування"))
        self.poller = BatteryPoller(glib, self.publish)
        self.poller.start()
        self.refresh_host()

    def watcher_signal(self, proxy, sender, signal, parameters):
        if signal in ("StatusNotifierHostRegistered", "StatusNotifierHostUnregistered"):
            self.refresh_host()

    def refresh_host(self, *_):
        if self.closed:
            return
        if self.host_query is not None:
            self.host_query.cancel()
            self.host_query = None
        if not self.watcher.get_name_owner():
            self.host_registered = False
            self.indicator.set_status(self.passive)
            self.update_presence()
            return
        self.host_query = self.gio.Cancellable()
        self.watcher.call(
            "org.freedesktop.DBus.Properties.Get",
            self.glib.Variant("(ss)", (WATCHER, HOST_PROPERTY)),
            self.gio.DBusCallFlags.NO_AUTO_START,
            3000,
            self.host_query,
            self.host_replied,
            self.host_query,
        )

    def host_replied(self, proxy, result, query):
        try:
            (registered,) = proxy.call_finish(result).unpack()
        except self.glib.Error:
            registered = False
        if self.closed or query != self.host_query:
            return
        self.host_query = None
        self.host_registered = registered is True
        self.indicator.set_status(self.active if self.host_registered else self.passive)
        self.update_presence()

    def connected(self, indicator, connected):
        self.indicator_connected = connected
        self.update_presence()

    def update_presence(self):
        if not self.closed:
            self.host_changed(self.host_registered and self.indicator_connected)

    def set_visible(self, visible):
        self.toggle_item.set_label("Сховати панель" if visible else "Показати панель")

    def publish(self, batteries):
        text = "\n".join(battery.text for battery in batteries)
        for item, battery in zip(self.status_items, batteries, strict=True):
            item.set_label(battery.text)
        set_tooltip(self.indicator, text)
        svg = battery_svg(batteries)
        if svg != self.svg:
            self.revision += 1
            icon = Path(self.icons.name) / f"battery-{self.revision}.svg"
            try:
                icon.write_text(svg, encoding="utf-8")
            except OSError as error:
                log.warning("Не вдалося оновити іконку батарей: %s", error)
                return
            self.indicator.set_icon_full(str(icon), "Заряд миші та клавіатури")
            if self.icon is not None:
                self.icon.unlink(missing_ok=True)
            self.icon = icon
            self.svg = svg

    def close(self):
        self.closed = True
        for handler in self.monitor_handlers:
            self.display.disconnect(handler)
        self.poller.stop()
        if self.host_query is not None:
            self.host_query.cancel()
        for handler in self.watcher_handlers:
            self.watcher.disconnect(handler)
        self.indicator.disconnect(self.connection_handler)
        if self.activation_handler is not None:
            self.indicator.disconnect(self.activation_handler)
        self.indicator.set_status(self.passive)
        self.icons.cleanup()
