import base64
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import urlopen

# GTK3 can position a toplevel on a specific monitor through X11/XWayland.
if __name__ == "__main__" and os.environ.get("DISPLAY"):
    os.environ.setdefault("GDK_BACKEND", "x11,wayland")

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("WebKit2", "4.1")
from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend import i18n
from backend.i18n import t

if __package__:
    from .tray import Tray, TrayPresence
else:
    from tray import Tray, TrayPresence

ADDRESS = "http://127.0.0.1:8765/"
ORIGIN = ADDRESS.rstrip("/")
BRIDGE_WORLD = "logi-panel"
TRANSITION_MS = 180


def local_origin(uri):
    parsed = urlsplit(uri or "")
    return (parsed.scheme, parsed.netloc) == ("http", "127.0.0.1:8765")


class Panel(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="ua.local.LogiTune", flags=Gio.ApplicationFlags.FLAGS_NONE)
        self.window = None
        self.generation = 0
        self.visible = False
        self.hide_timer = None
        self.tray = None
        self.tray_presence = TrayPresence(
            self.hold, self.release, self.exit_panel, lambda: self.visible
        )
        self.quitting = False
        self.message_key = None

    def do_activate(self):
        if not self.window:
            i18n.set_language_override(i18n.resolve("auto"))
            self.create_window()
            self.tray = Tray.create(
                self.toggle_panel,
                self.exit_panel,
                self.tray_presence.update,
                self.show_panel,
                language_changed=self.refresh_language,
            )
            self.show_panel()
            self.start()
        else:
            self.show_panel()

    def show_message(self, key):
        self.message_key = key
        self.message.set_text(t(key))

    def refresh_language(self, lang=None):
        if not self.window:
            return
        self.window.set_title(t("desktop.window.title"))
        self.retry_button.set_label(t("desktop.retry"))
        GLib.set_application_name(t("desktop.app_name"))
        if self.message_key:
            self.message.set_text(t(self.message_key))

    def create_window(self):
        self.window = Gtk.ApplicationWindow(application=self, title=t("desktop.window.title"))
        self.pending_position = None
        self.window.connect("configure-event", self.finish_position)
        self.window.set_decorated(False)
        self.window.set_icon_name("preferences-desktop-peripherals")
        self.window.connect("destroy", self.closed)
        self.window.connect("delete-event", self.request_close)
        self.window.connect("key-press-event", self.key_pressed)
        self.settings = self.window.get_settings()
        self.animation_handler = self.settings.connect(
            "notify::gtk-enable-animations", self.animation_changed
        )
        self.revealer = Gtk.Revealer()
        self.revealer.set_transition_type(Gtk.RevealerTransitionType.SLIDE_LEFT)
        self.revealer.connect("notify::child-revealed", self.transition_finished)
        self.stack = Gtk.Stack()
        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        panel.set_valign(Gtk.Align.CENTER)
        panel.set_halign(Gtk.Align.CENTER)
        self.message = Gtk.Label()
        self.message.set_line_wrap(True)
        self.message.set_max_width_chars(32)
        self.message.set_justify(Gtk.Justification.CENTER)
        self.retry_button = Gtk.Button.new_with_label(t("desktop.retry"))
        self.retry_button.connect("clicked", lambda *_: self.start())
        panel.pack_start(self.message, False, False, 0)
        panel.pack_start(self.retry_button, False, False, 0)
        manager = WebKit2.UserContentManager()
        manager.connect("script-message-received::saveFrame", self.save_frame)
        manager.register_script_message_handler("saveFrame")
        self.install_close_bridge(manager)
        self.view = WebKit2.WebView.new_with_user_content_manager(manager)
        self.view.get_settings().set_enable_developer_extras(False)
        self.view.connect("decide-policy", self.navigation)
        self.view.connect("load-changed", self.loaded)
        self.view.connect("load-failed", self.failed)
        self.view.connect("web-process-terminated", self.terminated)
        self.stack.add_named(panel, "service")
        self.stack.add_named(self.view, "app")
        self.revealer.add(self.stack)
        self.window.add(self.revealer)
        self.window.set_name("logi-panel")
        css = Gtk.CssProvider()
        css.load_from_data(b"#logi-panel { background-color: #121212; color: #ddd; }")
        self.window.get_style_context().add_provider(css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

    def install_close_bridge(self, manager):
        manager.connect("script-message-received::closePanel", self.close_from_web)
        manager.register_script_message_handler_in_world("closePanel", BRIDGE_WORLD)
        frame = WebKit2.UserContentInjectedFrames.TOP_FRAME
        start = WebKit2.UserScriptInjectionTime.START
        # WebKit's native message handlers also exist in subframes. Only the
        # trusted top-level document gets a relay into the isolated handler.
        manager.add_script(
            WebKit2.UserScript.new_for_world(
                f"""
            if (location.origin === "{ORIGIN}") {{
                window.addEventListener("logi-close-panel", (event) => {{
                    if (event.target === window) {{
                        window.webkit.messageHandlers.closePanel.postMessage(null);
                    }}
                }});
            }}
            """,
                frame,
                start,
                BRIDGE_WORLD,
                None,
                None,
            )
        )
        # The page's entry point must survive navigation within the same document.
        manager.add_script(
            WebKit2.UserScript.new(
                f"""
            if (location.origin === "{ORIGIN}") {{
                    Object.defineProperty(window, "logiPanel", {{
                        value: {{
                            closePanel: () => window.dispatchEvent(new Event("logi-close-panel"))
                        }}
                }});
            }}
            """,
                frame,
                start,
                None,
                None,
            )
        )

    def focused_monitor(self, display):
        if os.environ.get("XDG_SESSION_TYPE") == "wayland":
            try:
                reply = self.get_dbus_connection().call_sync(
                    "org.gnome.Shell",
                    "/ua/local/LogiTune/Focus",
                    "ua.local.LogiTune.Focus",
                    "GetMonitor",
                    None,
                    GLib.VariantType.new("(ii)"),
                    Gio.DBusCallFlags.NO_AUTO_START,
                    300,
                    None,
                )
                return display.get_monitor_at_point(*reply.unpack())
            except GLib.Error:
                pass
        if display.__gtype__.name == "GdkX11Display":
            focused = self.window.get_screen().get_active_window()
            if focused is not None:
                return display.get_monitor_at_window(focused)
        return None

    def position_panel(self, monitor=None):
        display = self.window.get_display()
        x11 = display.__gtype__.name == "GdkX11Display"
        seat = display.get_default_seat()
        pointer = seat.get_pointer() if seat is not None else None
        if monitor is None:
            monitor = self.focused_monitor(display)
        if monitor is None and pointer is not None:
            if x11:
                _, x, y = pointer.get_position()
                monitor = display.get_monitor_at_point(x, y)
            else:
                surface, _, _ = pointer.get_window_at_position()
                if surface is not None:
                    monitor = display.get_monitor_at_window(surface)
        monitor = monitor or display.get_primary_monitor() or display.get_monitor(0)
        if monitor is None:
            return
        area = monitor.get_workarea()
        width = min(440, area.width)
        self.window.set_default_size(width, area.height)
        self.window.resize(width, area.height)
        if x11:
            target = (area.x + area.width - width, area.y)
            self.pending_position = (width, area.height, target)
            self.window.move(*target)

    def finish_position(self, window, event):
        if self.pending_position:
            width, height, target = self.pending_position
            if (event.width, event.height) == (width, height):
                self.pending_position = None
                window.move(*target)
        return False

    def show_panel(self, monitor=None):
        self.position_panel(monitor)
        if not self.visible:
            self.visible = True
            self.cancel_hide_timer()
            if not self.window.get_visible():
                self.window.show_all()
            self.revealer.set_transition_duration(self.transition_duration())
            self.revealer.set_reveal_child(True)
            self.send_visibility()
        self.window.present()
        if self.tray:
            self.tray.set_visible(True)

    def hide_panel(self):
        if not self.visible:
            return
        self.visible = False
        self.send_visibility()
        if not self.tray_presence.available:
            self.exit_panel()
            return
        self.tray.set_visible(False)
        duration = self.transition_duration()
        self.revealer.set_transition_duration(duration)
        if duration:
            # A reversal before opening completes can leave child-revealed
            # false throughout the close. The timer covers that transition.
            self.hide_timer = GLib.timeout_add(duration + 32, self.finish_hide)
        self.revealer.set_reveal_child(False)
        if not duration:
            self.finish_hide()

    def transition_duration(self):
        # GTK3 WebKit also derives prefers-reduced-motion from this setting.
        return TRANSITION_MS if self.settings.get_property("gtk-enable-animations") else 0

    def animation_changed(self, *_):
        self.revealer.set_transition_duration(self.transition_duration())
        if not self.visible and self.hide_timer is not None and not self.transition_duration():
            self.cancel_hide_timer()
            self.finish_hide()

    def transition_finished(self, revealer, *_):
        if not self.visible and not revealer.get_child_revealed():
            self.cancel_hide_timer()
            self.finish_hide()

    def cancel_hide_timer(self):
        if self.hide_timer is not None:
            GLib.source_remove(self.hide_timer)
            self.hide_timer = None

    def finish_hide(self):
        self.hide_timer = None
        if self.window and not self.visible:
            self.window.hide()
        return False

    def toggle_panel(self):
        if self.visible:
            self.hide_panel()
        else:
            self.show_panel()

    def request_close(self, *_):
        self.hide_panel()
        return True

    def key_pressed(self, window, event):
        if self.stack.get_visible_child_name() == "service" and event.keyval == Gdk.KEY_Escape:
            return self.request_close()
        return False

    def close_from_web(self, *_):
        if self.window and local_origin(self.view.get_uri()):
            self.hide_panel()

    def loaded(self, view, event):
        if event == WebKit2.LoadEvent.FINISHED:
            self.send_visibility()

    def send_visibility(self):
        if not local_origin(self.view.get_uri()):
            return
        visible = "true" if self.visible else "false"
        self.view.evaluate_javascript(
            f'window.dispatchEvent(new CustomEvent("logi-panel-visibility", '
            f"{{detail: {{visible: {visible}}}}}))",
            -1,
            None,
            None,
            None,
            None,
        )

    def exit_panel(self):
        if self.quitting:
            return
        self.quitting = True
        if self.visible:
            self.visible = False
            self.send_visibility()
        if self.tray:
            self.tray.close()
            self.tray = None
        self.tray_presence.close()
        if self.window:
            self.window.destroy()
        self.quit()

    def start(self):
        self.generation += 1
        self.stack.set_visible_child_name("service")
        self.show_message("desktop.connecting")
        try:
            subprocess.Popen(
                ["systemctl", "--user", "start", "--no-block", "logi-tune-ubuntu.service"]
            )
        except FileNotFoundError:
            self.show_message("desktop.service_missing")
            return
        GLib.timeout_add(200, self.ready, self.generation, time.monotonic() + 10)

    def ready(self, generation, deadline):
        if generation != self.generation or not self.window:
            return False
        try:
            with urlopen(ADDRESS, timeout=0.3) as response:
                if response.status != 200:
                    raise ValueError
        except (OSError, URLError, ValueError):
            if time.monotonic() < deadline:
                return True
            self.show_message("desktop.service_unavailable")
            return False
        self.stack.set_visible_child_name("app")
        self.view.load_uri(ADDRESS)
        return False

    def navigation(self, view, decision, kind):
        if kind in (
            WebKit2.PolicyDecisionType.NAVIGATION_ACTION,
            WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION,
        ):
            uri = urlsplit(decision.get_navigation_action().get_request().get_uri())
            if uri.netloc == "127.0.0.1:8765" and uri.path == "/docs/capture-dock.md":
                decision.ignore()
                self.capture_guide()
                return True
            if kind == WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION or (
                (uri.scheme, uri.netloc) != ("http", "127.0.0.1:8765")
                and not uri.geturl().startswith("blob:" + ADDRESS)
            ):
                decision.ignore()
                return True
        return False

    def capture_guide(self):
        dialog = Gtk.Dialog(title=t("desktop.capture.title"), transient_for=self.window, modal=True)
        dialog.add_button(t("desktop.close"), Gtk.ResponseType.CLOSE)
        dialog.set_default_size(680, 480)
        text = Gtk.TextView(editable=False, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR)
        text.set_left_margin(16)
        text.set_right_margin(16)
        contents = Path(__file__).resolve().parents[1] / "docs" / "capture-dock.md"
        text.get_buffer().set_text(contents.read_text(encoding="utf-8"))
        scroll = Gtk.ScrolledWindow()
        scroll.add(text)
        dialog.get_content_area().pack_start(scroll, True, True, 0)
        dialog.show_all()
        dialog.connect("response", lambda window, _: window.destroy())

    def failed(self, view, event, uri, error):
        if uri.startswith(ADDRESS):
            self.show_message("desktop.panel_failed")
            self.stack.set_visible_child_name("service")
        return True

    def terminated(self, *_):
        self.show_message("desktop.web_terminated")
        self.stack.set_visible_child_name("service")

    def save_frame(self, manager, result):
        if not self.window or not (self.view.get_uri() or "").startswith(ADDRESS):
            return
        encoded = result.get_js_value().to_string()
        if len(encoded) > 4_000_000:
            return
        try:
            frame = base64.b64decode(encoded, validate=True)
        except ValueError:
            return
        if not frame.startswith(b"\x89PNG\r\n\x1a\n"):
            return
        chooser = Gtk.FileChooserNative.new(
            t("desktop.frame.title"),
            self.window,
            Gtk.FileChooserAction.SAVE,
            t("desktop.save"),
            t("desktop.cancel"),
        )
        chooser.set_current_name(datetime.now().strftime("C920-%Y%m%d-%H%M%S.png"))
        chooser.set_do_overwrite_confirmation(True)
        try:
            if chooser.run() == Gtk.ResponseType.ACCEPT:
                chooser.get_file().replace_contents(
                    frame, None, False, Gio.FileCreateFlags.PRIVATE, None
                )
        except GLib.Error as error:
            dialog = Gtk.MessageDialog(
                transient_for=self.window,
                modal=True,
                message_type=Gtk.MessageType.ERROR,
                buttons=Gtk.ButtonsType.CLOSE,
                text=t("desktop.frame.error"),
            )
            dialog.format_secondary_text(error.message)
            dialog.run()
            dialog.destroy()
        finally:
            chooser.destroy()

    def closed(self, *_):
        self.cancel_hide_timer()
        self.settings.disconnect(self.animation_handler)
        self.window = None
        self.generation += 1
        self.exit_panel()


if __name__ == "__main__":
    GLib.set_prgname("logi-tune-ubuntu")
    GLib.set_application_name(t("desktop.app_name"))
    Gdk.set_program_class("logi-tune-ubuntu")
    sys.exit(Panel().run(sys.argv))
