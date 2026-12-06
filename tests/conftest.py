import pytest

from backend import google_calendar as cal
from backend import i18n, secret_store


class Vault:
    def __init__(self):
        self.secret = None
        self.ical = None
        self.cleared = 0

    def store(self, value):
        self.secret = value

    def lookup(self):
        return self.secret

    def clear(self):
        self.secret = None
        self.cleared += 1

    def store_ical(self, value):
        self.ical = value

    def lookup_ical(self):
        return self.ical

    def clear_ical(self):
        self.ical = None


@pytest.fixture
def isolated(monkeypatch, tmp_path):
    vault = Vault()
    monkeypatch.setattr(secret_store, "store", vault.store)
    monkeypatch.setattr(secret_store, "lookup", vault.lookup)
    monkeypatch.setattr(secret_store, "clear", vault.clear)
    monkeypatch.setattr(secret_store, "store_ical", vault.store_ical)
    monkeypatch.setattr(secret_store, "lookup_ical", vault.lookup_ical)
    monkeypatch.setattr(secret_store, "clear_ical", vault.clear_ical)
    monkeypatch.setattr(cal, "_feed", None)
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(cal, "_flow", None)
    monkeypatch.setattr(cal, "_access", None)
    monkeypatch.setattr(cal, "_snapshot", None)
    monkeypatch.setattr(cal, "_system_cache", {})
    yield vault
    if cal._flow:
        cal.close_flow(cal._flow)


@pytest.fixture(autouse=True)
def fixed_language(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "lang-state"))
    for name in ("LC_MESSAGES", "LANGUAGE", "LANG"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LC_ALL", "uk_UA.UTF-8")
    i18n.set_language_override(None)
    i18n.reset_cache()
    yield
    i18n.set_language_override(None)
    i18n.reset_cache()
