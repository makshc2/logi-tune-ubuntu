import asyncio
import os
from contextlib import ExitStack

from . import button_actions, button_map
from .hid import REPORT_LENGTHS, HidError, Receiver, forget_slot, open_receiver, pressed_controls

Routes = dict[Receiver, set[tuple[int, int]]]
Buttons = dict[tuple[Receiver, int], tuple[int, str]]


def matches_notification(packet: bytes, routes: set[tuple[int, int]]) -> bool:
    return bool(
        packet
        and len(packet) == REPORT_LENGTHS.get(packet[0])
        and packet[3] & 0x0F == 0
        and (packet[1], packet[2]) in routes
    )


def is_link_up(packet: bytes) -> bool:
    return (
        len(packet) >= 5
        and packet[0] in REPORT_LENGTHS
        and len(packet) == REPORT_LENGTHS[packet[0]]
        and packet[2] == 0x41
        and not packet[4] & 0x40
    )


def button_press_packet(packet: bytes, slot: int, feature_index: int) -> bytes | None:
    if len(packet) == 20 and packet[:4] == bytes((0x11, slot, feature_index, 0x00)):
        return packet[4:12]
    return None


class BoltNotifications:
    def __init__(self, on_change):
        self.loop = asyncio.get_running_loop()
        self.on_change = on_change
        self.handles: dict[Receiver, ExitStack] = {}
        self.routes: Routes = {}
        self.button_routes: Buttons = {}
        self.pressed: dict[tuple[Receiver, int], set[int]] = {}

    def subscribe(self, routes: Routes):
        self.loop.call_soon_threadsafe(self.sync, routes)

    def set_button_routes(self, routes: Buttons):
        self.loop.call_soon_threadsafe(self.sync_buttons, routes)

    def sync_buttons(self, routes: Buttons):
        self.button_routes = routes
        for key in self.pressed.keys() - routes.keys():
            del self.pressed[key]

    def sync(self, routes: Routes):
        self.routes = routes
        for receiver in self.handles.keys() - routes.keys():
            self.handles.pop(receiver).close()
        for receiver in routes.keys() - self.handles.keys():
            with ExitStack() as stack:
                try:
                    fd = stack.enter_context(open_receiver(receiver, os.O_RDONLY))
                    self.loop.add_reader(fd, self.receive, receiver, fd)
                except (HidError, OSError):
                    continue
                stack.callback(self.loop.remove_reader, fd)
                self.handles[receiver] = stack.pop_all()

    def receive_buttons(self, receiver: Receiver, packet: bytes) -> bool:
        if len(packet) < 2:
            return False
        slot = packet[1]
        key = (receiver, slot)
        route = self.button_routes.get(key)
        if route is None:
            return False
        feature_index, serial = route
        payload = button_press_packet(packet, slot, feature_index)
        if payload is None:
            return False

        for cid in dict.fromkeys(pressed_controls(self.pressed.get(key, set()), payload)):
            action = button_map.action_for(serial, cid)
            if action is not None and action.kind != "default":
                button_actions.schedule(action)
        self.pressed[key] = set(pressed_controls((), payload))
        return True

    def receive(self, receiver: Receiver, fd: int):
        try:
            packet = os.read(fd, 64)
        except BlockingIOError:
            return
        except OSError:
            packet = b""
        if not packet:
            self.handles.pop(receiver).close()
            self.on_change()
        elif self.receive_buttons(receiver, packet):
            return
        elif is_link_up(packet):
            forget_slot(receiver, packet[1])
            self.on_change()
        elif matches_notification(packet, self.routes[receiver]):
            self.on_change()

    def close(self):
        self.sync({})
