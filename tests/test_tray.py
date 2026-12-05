import json
import re
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import Mock, call
from xml.etree import ElementTree

import pytest

from desktop import tray

SVG_NS = {"svg": "http://www.w3.org/2000/svg"}


def device(device_id, percent, state, status="ready"):
    return {
        "id": device_id,
        "status": status,
        "fields": [
            {"key": "battery", "numeric_value": percent, "value": f"{percent} %"},
            {"key": "battery_state", "numeric_value": state, "value": "Розряджається"},
        ],
    }


@pytest.mark.parametrize(
    ("percent", "color"),
    [
        (0, "#f07167"),
        (20, "#f07167"),
        (21, "#e6b35a"),
        (49, "#e6b35a"),
        (50, "#c9edaa"),
        (100, "#c9edaa"),
    ],
)
def test_battery_colors_and_level_fill(percent, color):
    batteries = tray.normalize_batteries({"devices": [device("mouse", percent, 0)]})
    root = ElementTree.fromstring(tray.battery_svg(batteries))
    mouse = root.find("svg:g[@id='mouse']", SVG_NS)
    outline = mouse.find("svg:rect[@fill='none']", SVG_NS)
    level = mouse.find("svg:rect[@class='level']", SVG_NS)

    assert batteries[0].text == f"Миша {percent}% · розряджається"
    assert outline.get("stroke") == color
    if percent == 0:
        assert level is None
    else:
        assert level.get("fill") == color
        interior_height = float(outline.get("height")) - float(outline.get("stroke-width"))
        assert float(level.get("height")) == pytest.approx(interior_height * percent / 100)


def rect_bounds(rect):
    x, y, width, height = (float(rect.get(key)) for key in ("x", "y", "width", "height"))
    return x, y, x + width, y + height


def path_points(path):
    x = y = 0.0
    for command, operands in re.findall(r"([a-zA-Z])([^a-zA-Z]*)", path):
        if command in {"M", "L"}:
            x, y = map(float, operands.split())
        elif command == "H":
            x = float(operands)
        else:
            assert command == "Z"
            continue
        yield x, y


@pytest.mark.parametrize("charging_device", ["mouse", "keyboard"])
@pytest.mark.parametrize("state", [1, 2, 4])
def test_charging_bolt_stays_inside_its_battery(charging_device, state):
    inventory = {
        "devices": [
            device(device_id, 70, state if device_id == charging_device else 0)
            for device_id in ("keyboard", "mouse")
        ]
    }
    batteries = tray.normalize_batteries(inventory)
    svg = ElementTree.fromstring(tray.battery_svg(batteries))
    groups = svg.findall("svg:g", SVG_NS)
    view_x, view_y, view_width, view_height = map(float, svg.get("viewBox").split())

    assert view_width == view_height
    assert [group.get("id") for group in groups] == ["mouse", "keyboard"]
    assert [battery.label for battery in batteries] == ["Миша", "Клавіатура"]
    assert len(svg.findall(".//svg:path[@class='charging']", SVG_NS)) == 1

    right_edge = view_x
    for group in groups:
        dx, dy = map(float, group.get("transform").removeprefix("translate(")[:-1].split())
        outline = group.find("svg:rect[@fill='none']", SVG_NS)
        left, top, right, bottom = rect_bounds(outline)
        stroke = float(outline.get("stroke-width")) / 2
        assert right_edge <= dx + left - stroke < dx + right + stroke <= view_x + view_width
        assert view_y <= dy + top - stroke < dy + bottom + stroke <= view_y + view_height
        right_edge = dx + right + stroke

        bolt = group.find("svg:path[@class='charging']", SVG_NS)
        if group.get("id") == charging_device:
            assert bolt is not None
            points = list(path_points(bolt.get("d")))
            inset = stroke + float(bolt.get("stroke-width")) / 2
            assert points
            for x, y in points:
                assert left + inset <= x <= right - inset
                assert top + inset <= y <= bottom - inset
        else:
            assert bolt is None


def test_legacy_inventory_keeps_numeric_percent_without_guessing_state():
    mouse = device("mouse", 72, 1)
    mouse["fields"][1] = {"key": None, "numeric_value": None, "value": "Заряджається"}

    mouse_battery, keyboard_battery = tray.normalize_batteries({"devices": [mouse]})

    assert mouse_battery.text == "Миша 72% · стан невідомий"
    assert not mouse_battery.charging
    assert keyboard_battery.text == "Клавіатура · пристрій недоступний"


@pytest.mark.parametrize("invalid_percent", [-1, 101, True, 72.5, "72", None])
def test_unknown_percent_and_state_have_separate_labels(invalid_percent):
    batteries = tray.normalize_batteries(
        {"devices": [device("mouse", invalid_percent, 1), device("keyboard", 72, 255)]}
    )
    mouse, keyboard = batteries

    assert mouse.text == "Миша · заряд невідомий · заряджається"
    assert mouse.color == "#9a9a9a"
    assert mouse.charging
    assert keyboard.text == "Клавіатура 72% · стан невідомий"
    assert not keyboard.charging


@pytest.mark.parametrize(
    ("status", "label"),
    [("reading", "зчитування"), ("offline", "від’єднано"), ("error", "помилка читання")],
)
def test_unready_device_drops_stale_battery_data(status, label):
    mouse, _ = tray.normalize_batteries({"devices": [device("mouse", 72, 1, status)]})

    assert mouse.text == f"Миша · {label}"
    assert mouse.color == "#9a9a9a"
    assert not mouse.charging


@pytest.mark.parametrize("status", [200, 503])
def test_inventory_request_uses_local_endpoint_and_closes_connection(monkeypatch, status):
    inventory = {"devices": [device("mouse", 72, 1)]}
    response = BytesIO(json.dumps(inventory).encode())
    response.status = status
    connection = Mock()
    connection.getresponse.return_value = response
    connect = Mock(return_value=connection)
    monkeypatch.setattr(tray, "HTTPConnection", connect)

    if status == 200:
        mouse, _ = tray.read_batteries()
        assert mouse.text == "Миша 72% · заряджається"
    else:
        with pytest.raises(ValueError, match="Device inventory unavailable"):
            tray.read_batteries()

    connect.assert_called_once_with("127.0.0.1", 8765, timeout=3)
    connection.request.assert_called_once_with("GET", "/api/devices")
    connection.close.assert_called_once_with()


def test_polling_waits_for_completion_recovers_and_cancels_timer(monkeypatch):
    ready = tray.normalize_batteries({"devices": [device("mouse", 70, 0)]})
    recovered = tray.normalize_batteries({"devices": [device("mouse", 84, 1)]})
    read = Mock(side_effect=[ready, TimeoutError(), recovered])
    glib = Mock()
    glib.timeout_add.return_value = 17
    publish = Mock()
    thread = Mock()
    monkeypatch.setattr(tray, "Thread", thread)
    poller = tray.BatteryPoller(glib, publish, read=read)

    poller.start()
    expected_mouse_texts = (
        "Миша 70% · розряджається",
        "Миша · служба недоступна",
        "Миша 84% · заряджається",
    )
    for index, expected_mouse_text in enumerate(expected_mouse_texts):
        assert thread.call_args.kwargs["daemon"]
        thread.call_args.kwargs["target"]()
        assert glib.timeout_add.call_count == index
        assert publish.call_count == index

        callback, batteries = glib.idle_add.call_args.args
        assert callback(batteries) is False
        assert publish.call_count == index + 1
        publish.assert_called_with(batteries)
        assert batteries[0].text == expected_mouse_text
        if batteries[0].percent is None:
            assert batteries[1].text == "Клавіатура · служба недоступна"
        assert glib.timeout_add.call_count == index + 1
        delay, tick = glib.timeout_add.call_args.args
        assert delay == 8000
        if index + 1 < len(expected_mouse_texts):
            assert tick() is False

    poller.stop()
    assert thread.call_count == read.call_count == glib.idle_add.call_count == 3
    glib.source_remove.assert_called_once_with(17)


def test_stopped_poller_ignores_late_results(monkeypatch):
    glib = Mock()
    publish = Mock()
    thread = Mock()
    monkeypatch.setattr(tray, "Thread", thread)
    poller = tray.BatteryPoller(glib, publish, read=lambda: (tray.Battery("Миша", 70),))
    poller.start()
    thread.call_args.kwargs["target"]()

    poller.stop()
    callback, batteries = glib.idle_add.call_args.args
    assert callback(batteries) is False

    publish.assert_not_called()
    glib.timeout_add.assert_not_called()


@pytest.mark.parametrize("visible", [False, True])
def test_host_disappearance_quits_only_with_hidden_panel(visible):
    application = Mock()
    presence = tray.TrayPresence(
        application.hold, application.release, application.quit, lambda: visible
    )

    presence.update(False)
    presence.update(True)
    presence.update(True)
    presence.update(False)
    presence.close()

    expected = [call.hold(), call.release()]
    if not visible:
        expected.append(call.quit())
    assert application.mock_calls == expected


@pytest.mark.parametrize(
    ("supported_signals", "expected_signal"),
    [
        ({"activate-event", "activate"}, "activate-event"),
        ({"activate"}, "activate"),
        (set(), None),
    ],
)
def test_optional_primary_activation_signal(supported_signals, expected_signal):
    indicator = Mock()
    indicator.__gtype__ = object()
    signal_lookup = Mock(side_effect=lambda signal, _: int(signal in supported_signals))
    toggle = Mock()

    tray.connect_activation(indicator, signal_lookup, toggle)

    if expected_signal is None:
        indicator.connect.assert_not_called()
        toggle.assert_not_called()
    else:
        indicator.connect.assert_called_once()
        signal, activate = indicator.connect.call_args.args
        assert signal == expected_signal
        if signal == "activate-event":
            activate(indicator, object())
        else:
            activate(indicator)
        toggle.assert_called_once_with()


def test_upstream_tooltip_uses_title_and_body_for_each_device():
    indicator = Mock(spec=["set_tooltip_title", "set_tooltip_body", "find_property"])
    mouse = "Миша 72% · заряджається"
    keyboard = "Клавіатура 84% · розряджається"

    tray.set_tooltip(indicator, f"{mouse}\n{keyboard}")

    indicator.set_tooltip_title.assert_called_once_with(mouse)
    indicator.set_tooltip_body.assert_called_once_with(keyboard)
    indicator.find_property.assert_not_called()


@pytest.mark.parametrize("api", ["property", "method", "none"])
def test_optional_tooltip_has_two_battery_rows(api):
    indicator = Mock(spec=["find_property", "set_property"])
    indicator.find_property.return_value = None
    if api == "property":
        indicator.find_property.return_value = SimpleNamespace(
            value_type=SimpleNamespace(name="gchararray")
        )
    if api == "method":
        indicator.set_tool_tip = Mock()
    text = "Миша 72% · заряджається\nКлавіатура 84% · розряджається"

    tray.set_tooltip(indicator, text)

    if api == "property":
        indicator.set_property.assert_called_once_with("tooltip", text)
    else:
        indicator.set_property.assert_not_called()
    if api == "method":
        indicator.set_tool_tip.assert_called_once_with(text)


def test_discharging_arrow_only_for_known_discharging_battery():
    batteries = tray.normalize_batteries(
        {"devices": [device("mouse", 60, 0), device("keyboard", 60, 1)]}
    )
    svg = ElementTree.fromstring(tray.battery_svg(batteries))
    mouse = svg.find("svg:g[@id='mouse']", SVG_NS)
    keyboard = svg.find("svg:g[@id='keyboard']", SVG_NS)

    assert mouse.find("svg:path[@class='discharging']", SVG_NS) is not None
    assert mouse.find("svg:path[@class='charging']", SVG_NS) is None
    assert keyboard.find("svg:path[@class='discharging']", SVG_NS) is None
    assert keyboard.find("svg:path[@class='charging']", SVG_NS) is not None
