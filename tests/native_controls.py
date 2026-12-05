import sys
import time

import gi

gi.require_version("Atspi", "2.0")
from gi.repository import Atspi


def descendants(node):
    yield node
    for index in range(node.get_child_count()):
        child = node.get_child_at_index(index)
        if child is not None:
            yield from descendants(child)


def wait_for(get):
    deadline = time.monotonic() + 25
    while time.monotonic() < deadline:
        result = get()
        if result is not None:
            return result
        time.sleep(0.15)
    raise TimeoutError("У вікні GNOME не з’явився очікуваний елемент керування.")


def set_control(device, key, value):
    root = Atspi.get_desktop(0)

    def application():
        for index in range(root.get_child_count()):
            app = root.get_child_at_index(index)
            if app is not None and app.get_name() == "logi-tune-ubuntu":
                return app
        return None

    app = wait_for(application)

    def control(role, label):
        return next(
            (
                node
                for node in descendants(app)
                if node.get_role_name() == role and (node.get_name() or "").split("\n")[0] == label
            ),
            None,
        )

    page = wait_for(lambda: control("button", device))
    if not page.do_action(0):
        raise RuntimeError(f"Панель не відкрила {device}.")
    if key in {"dpi", "light_level"}:
        label = "Чутливість сенсора" if key == "dpi" else "Рівень ручного підсвічування"
        slider = wait_for(lambda: control("slider", label))
        accepted = slider.set_current_value(value)
    elif key == "fn_swap":
        switch = wait_for(lambda: control("toggle button", "Мультимедійні функції на F1–F12"))
        state = switch.get_state_set()
        checked = state.contains(Atspi.StateType.CHECKED) or state.contains(Atspi.StateType.PRESSED)
        accepted = checked == bool(value) or switch.do_action(0)
    elif key == "backlight":
        label = {255: "Вимкнено", 1: "Автоматично", 3: "Вручну"}[value]
        box = wait_for(lambda: control("combo box", "Підсвічування"))
        if not box.do_action(0):
            raise RuntimeError("Вікно не відкрило меню підсвічування.")
        item = wait_for(lambda: control("table cell", label))
        activate = next(
            i for i in range(item.get_n_actions()) if item.get_action_name(i) == "activate"
        )
        accepted = item.do_action(activate)
    else:
        raise ValueError(key)
    if not accepted:
        raise RuntimeError(f"Вікно відхилило зміну {key}.")


if __name__ == "__main__":
    set_control(sys.argv[1], sys.argv[2], int(sys.argv[3]))
