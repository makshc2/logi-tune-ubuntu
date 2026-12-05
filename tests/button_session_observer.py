import sys

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk

NAME = "org.mpris.MediaPlayer2.LogiTuneButtonsTest"
LOOP = GLib.MainLoop()
PATH = "/org/mpris/MediaPlayer2"
TEXT = "Logi Tune: Ctrl+A has to select this whole line"
INTROSPECTION = """<node>
  <interface name="org.mpris.MediaPlayer2">
    <method name="Raise"/><method name="Quit"/>
    <property name="CanQuit" type="b" access="read"/>
    <property name="CanRaise" type="b" access="read"/>
    <property name="HasTrackList" type="b" access="read"/>
    <property name="Identity" type="s" access="read"/>
    <property name="DesktopEntry" type="s" access="read"/>
    <property name="SupportedUriSchemes" type="as" access="read"/>
    <property name="SupportedMimeTypes" type="as" access="read"/>
  </interface>
  <interface name="org.mpris.MediaPlayer2.Player">
    <method name="Next"/><method name="Previous"/><method name="Pause"/>
    <method name="PlayPause"/><method name="Stop"/><method name="Play"/>
    <property name="PlaybackStatus" type="s" access="read"/>
    <property name="LoopStatus" type="s" access="readwrite"/>
    <property name="Rate" type="d" access="readwrite"/>
    <property name="Shuffle" type="b" access="readwrite"/>
    <property name="Metadata" type="a{sv}" access="read"/>
    <property name="Volume" type="d" access="readwrite"/>
    <property name="Position" type="x" access="read"/>
    <property name="MinimumRate" type="d" access="read"/>
    <property name="MaximumRate" type="d" access="read"/>
    <property name="CanGoNext" type="b" access="read"/>
    <property name="CanGoPrevious" type="b" access="read"/>
    <property name="CanPlay" type="b" access="read"/>
    <property name="CanPause" type="b" access="read"/>
    <property name="CanSeek" type="b" access="read"/>
    <property name="CanControl" type="b" access="read"/>
  </interface>
</node>"""


def report(text):
    print(text, flush=True)


class Observer:
    status = "Playing"

    def __init__(self):
        self.window = Gtk.Window(title="Logi Tune buttons")
        self.window.set_default_size(520, 90)
        self.entry = Gtk.Text()
        self.entry.set_text(TEXT)
        self.armed = False
        self.observing = False
        GLib.io_add_watch(sys.stdin, GLib.IO_IN, self.arm)
        GLib.timeout_add(25, self.observe)
        self.window.set_child(self.entry)

        self.window.connect("close-request", lambda *_: LOOP.quit())
        self.bus = Gio.bus_get_sync(Gio.BusType.SESSION, None)
        self.media_keys_owner = self.bus.call_sync(
            "org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus",
            "GetNameOwner",
            GLib.Variant("(s)", ("org.gnome.SettingsDaemon.MediaKeys",)),
            GLib.VariantType.new("(s)"),
            Gio.DBusCallFlags.NONE,
            5000,
            None,
        ).unpack()[0]
        for interface in Gio.DBusNodeInfo.new_for_xml(INTROSPECTION).interfaces:
            self.bus.register_object(PATH, interface, self.called, self.property, self.changed)
        Gio.bus_own_name(
            Gio.BusType.SESSION,
            NAME,
            Gio.BusNameOwnerFlags.DO_NOT_QUEUE,
            None,
            lambda *_: report("ready"),
            lambda *_: (report("name-lost"), LOOP.quit()),
        )

    def called(self, connection, sender, path, interface, method, parameters, invocation):
        if method in ("PlayPause", "Pause") and sender == self.media_keys_owner:
            self.status = "Paused"
            report(f"paused {method}")
        elif method == "Play":
            self.status = "Playing"
        elif method == "Quit":
            report("quit")
            LOOP.quit()
        invocation.return_value(None)

    def property(self, connection, sender, path, interface, name):
        values = {
            "PlaybackStatus": GLib.Variant("s", self.status),
            "LoopStatus": GLib.Variant("s", "None"),
            "Rate": GLib.Variant("d", 1.0),
            "Shuffle": GLib.Variant("b", False),
            "Metadata": GLib.Variant("a{sv}", {}),
            "Volume": GLib.Variant("d", 1.0),
            "Position": GLib.Variant("x", 0),
            "MinimumRate": GLib.Variant("d", 1.0),
            "MaximumRate": GLib.Variant("d", 1.0),
            "CanGoNext": GLib.Variant("b", False),
            "CanGoPrevious": GLib.Variant("b", False),
            "CanPlay": GLib.Variant("b", True),
            "CanPause": GLib.Variant("b", True),
            "CanSeek": GLib.Variant("b", False),
            "CanControl": GLib.Variant("b", True),
            "CanQuit": GLib.Variant("b", True),
            "CanRaise": GLib.Variant("b", True),
            "HasTrackList": GLib.Variant("b", False),
            "Identity": GLib.Variant("s", "Logi Tune buttons test"),
            "DesktopEntry": GLib.Variant("s", ""),
            "SupportedUriSchemes": GLib.Variant("as", []),
            "SupportedMimeTypes": GLib.Variant("as", []),
        }
        return values.get(name)

    def changed(self, connection, sender, path, interface, name, value):
        pass

    def arm(self, *_):
        self.armed = sys.stdin.readline().strip() == "arm"
        return False

    def observe(self):
        if self.armed and self.window.is_active() and self.entry.has_focus():
            if not self.observing:
                self.entry.set_position(-1)
                self.entry.select_region(-1, -1)
                self.observing = True
                report("focused")
            elif self.entry.get_selection_bounds() == (0, len(TEXT)):
                report("selected")
                self.armed = False
        return True


observer = Observer()
observer.window.present()
LOOP.run()
