import ast
import asyncio
import json
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import app as service
from backend import i18n, language_store
from backend.app import DeviceId

BACKEND = Path(__file__).resolve().parents[1] / "backend"
CYRILLIC = re.compile("[А-Яа-яІіЇїЄєҐґ]")
PLACEHOLDER = re.compile(r"\{(\w+)\}")
MIGRATED_MODULES: list[str] = [
    "secret_helper",
    "settings",
    "readings",
    "button_actions",
    "button_map",
    "secret_store",
    "ical_feed",
    "dock_call",
    "hid",
    "hid_settings",
    "app",
    "dock",
    "dock_hid",
    "dock_protocol",
    "dock_settings",
    "dock_reminder",
    "camera",
    "camera_settings",
    "preview",
    "google_calendar",
]


def catalog(lang):
    return json.loads((BACKEND / "locales" / f"{lang}.json").read_text(encoding="utf-8"))


def test_catalogs_have_same_keys_and_placeholders():
    uk, en = catalog("uk"), catalog("en")
    assert uk.keys() == en.keys()
    for key in uk:
        assert set(PLACEHOLDER.findall(uk[key])) == set(PLACEHOLDER.findall(en[key])), key


def test_english_catalog_has_no_cyrillic():
    assert [k for k, v in catalog("en").items() if CYRILLIC.search(v)] == []


def test_resolve_from_environment():
    assert i18n.resolve("auto", {"LC_ALL": "uk_UA.UTF-8"}) == "uk"
    assert i18n.resolve("auto", {"LANG": "en_US.UTF-8"}) == "en"
    assert i18n.resolve("auto", {"LANG": "de_DE.UTF-8"}) == "en"
    assert i18n.resolve("auto", {}) == "en"
    assert i18n.resolve("auto", {"LC_ALL": "", "LANG": "uk_UA.UTF-8"}) == "uk"
    assert i18n.resolve("en", {"LC_ALL": "uk_UA.UTF-8"}) == "en"


def test_translation_fallbacks(monkeypatch):
    uk, en = catalog("uk"), catalog("en")
    monkeypatch.setattr(
        i18n, "_catalog", lambda lang: {"uk": {"a": "A {x}"}, "en": {"b": "B"}}[lang]
    )
    assert i18n.t("a", x=1) == "A 1"
    assert i18n.t("a") == "A {x}"
    assert i18n.t("b") == "B"
    assert i18n.t("nope") == "nope"
    assert uk and en


def test_t_uses_selected_language(monkeypatch):
    assert i18n.t("api.language.invalid") == catalog("uk")["api.language.invalid"]
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.reset_cache()
    assert i18n.t("api.language.invalid") == catalog("en")["api.language.invalid"]


def test_preference_persists_across_cache_reset():
    i18n.set_preference("en")
    i18n.reset_cache()
    assert i18n.current_language() == "en"
    assert language_store.load_preference() == "en"


def test_corrupt_file_means_auto():
    path = language_store.state_file()
    path.parent.mkdir(parents=True)
    path.write_text("{not json", encoding="utf-8")
    assert language_store.load_preference() == "auto"
    path.write_text('{"preference": "fr"}', encoding="utf-8")
    assert language_store.load_preference() == "auto"


def test_set_language_override_wins_over_file():
    i18n.set_preference("en")
    i18n.set_language_override("uk")
    assert i18n.current_language() == "uk"
    i18n.set_language_override(None)
    assert i18n.current_language() == "en"


def _user_strings(tree):
    skipped = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                skipped.add(id(body[0].value))
        if isinstance(node, ast.Call):
            func = node.func
            if (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in {"log", "logging", "logger"}
            ):
                for child in ast.walk(node):
                    skipped.add(id(child))
    for node in ast.walk(tree):
        is_text = isinstance(node, ast.Constant) and isinstance(node.value, str)
        if is_text and id(node) not in skipped:
            yield node.value


def test_user_text_is_catalogued():
    for module in MIGRATED_MODULES:
        tree = ast.parse((BACKEND / f"{module}.py").read_text(encoding="utf-8"))
        bad = [s for s in _user_strings(tree) if CYRILLIC.search(s)]
        assert bad == [], f"{module}: {bad}"


def call(method, path, body=None, panel=True):
    payload = b"" if body is None else json.dumps(body).encode()
    headers = [(b"host", b"127.0.0.1"), (b"content-length", str(len(payload)).encode())]
    if body is not None:
        headers.append((b"content-type", b"application/json"))
    if panel:
        headers.append((b"x-logi-request", b"1"))
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method,
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 40000),
        "server": ("127.0.0.1", 80),
    }
    answer = {}

    async def run():
        async def receive():
            return {"type": "http.request", "body": payload, "more_body": False}

        async def send(message):
            if message["type"] == "http.response.start":
                answer["status"] = message["status"]
            else:
                answer["body"] = answer.get("body", b"") + message.get("body", b"")

        await service.app(scope, receive, send)

    asyncio.run(run())
    return answer["status"], json.loads(answer.get("body", b"null"))


@pytest.fixture
def probes(monkeypatch):
    invalidated = []
    stubs = {
        device: SimpleNamespace(invalidate=lambda device=device: invalidated.append(device))
        for device in DeviceId
    }
    monkeypatch.setattr(service.app.state, "probes", stubs, raising=False)
    return invalidated


def test_language_defaults_follow_locale(monkeypatch, probes):
    status, body = call("GET", "/api/language", panel=False)
    assert status == 200
    assert body == {"preference": "auto", "language": "uk", "supported": ["uk", "en"]}
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.reset_cache()
    assert call("GET", "/api/language", panel=False)[1]["language"] == "en"


def test_language_put_persists_and_invalidates(probes):
    status, body = call("PUT", "/api/language", {"preference": "en"})
    assert status == 200
    assert body["preference"] == "en" and body["language"] == "en"
    assert set(probes) == set(DeviceId)
    i18n.reset_cache()
    assert call("GET", "/api/language", panel=False)[1]["language"] == "en"


def test_language_put_rejects_unknown_value(probes):
    assert call("PUT", "/api/language", {"preference": "fr"})[0] == 422
    assert language_store.load_preference() == "auto"


def test_language_put_requires_panel_header(probes):
    status, _ = call("PUT", "/api/language", {"preference": "en"}, panel=False)
    assert status == 403
    assert language_store.load_preference() == "auto"


HTTP_ERRORS = [
    ("PUT", "/api/camera", {"key": "x", "value": 1}, False, 403, "api.panel_only"),
    ("GET", "/api/camera/buttons", None, True, 404, "api.button.no_buttons"),
    ("POST", "/api/dock/test-sound", None, False, 403, "api.panel_only"),
]


@pytest.mark.parametrize(("method", "path", "body", "panel", "status", "key"), HTTP_ERRORS)
def test_http_errors_follow_language(monkeypatch, probes, method, path, body, panel, status, key):
    got, answer = call(method, path, body, panel=panel)
    assert got == status
    assert answer["detail"] == catalog("uk")[key]
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.reset_cache()
    got, answer = call(method, path, body, panel=panel)
    assert got == status
    assert answer["detail"] == catalog("en")[key]
    assert not CYRILLIC.search(answer["detail"])


def test_dock_test_sound_message_follows_language(monkeypatch, probes):
    monkeypatch.setattr(service.dock_settings, "settings", lambda change=None, *, test=False: [])
    status, body = call("POST", "/api/dock/test-sound")
    assert status == 200
    assert body["message"] == catalog("uk")["api.dock.test_sound_done"]
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.reset_cache()
    body = call("POST", "/api/dock/test-sound")[1]
    assert body["message"] == catalog("en")["api.dock.test_sound_done"]
    assert not CYRILLIC.search(body["message"])


def used_keys(path, prefix):
    source = (Path(__file__).resolve().parents[1] / path).read_text(encoding="utf-8")
    return set(re.findall(rf'"({re.escape(prefix)}[\w.]+)"', source))


@pytest.mark.parametrize(
    ("path", "prefix"), [("desktop/main.py", "desktop."), ("desktop/tray.py", "tray.")]
)
def test_desktop_keys_exist_in_both_catalogs(path, prefix):
    keys = used_keys(path, prefix)
    assert keys
    for lang in ("uk", "en"):
        assert keys <= catalog(lang).keys(), (lang, keys - catalog(lang).keys())
    assert {k for k in catalog("uk") if k.startswith(prefix)} == {
        k for k in catalog("en") if k.startswith(prefix)
    }


def test_desktop_window_title_is_english_without_cyrillic(monkeypatch):
    assert i18n.t("desktop.window.title") == catalog("uk")["desktop.window.title"]
    monkeypatch.setenv("LC_ALL", "en_US.UTF-8")
    i18n.reset_cache()
    title = i18n.t("desktop.window.title")
    assert title == catalog("en")["desktop.window.title"]
    assert not CYRILLIC.search(title)
