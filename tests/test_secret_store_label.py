import ast
import re
from pathlib import Path
from types import SimpleNamespace

import pytest

from backend import i18n, secret_store
from backend.secret_store import run as real_run

CASES = [
    ("refresh-token", "refresh_token"),
    ("ical-url", "ical_url"),
]


def capture(monkeypatch):
    calls = []

    def fake(args, **kwargs):
        calls.append((args, kwargs))
        return SimpleNamespace(returncode=0, stdout="")

    monkeypatch.setattr(secret_store.subprocess, "run", fake)
    return calls


@pytest.mark.parametrize("lang", ["uk", "en"])
@pytest.mark.parametrize(("kind", "key"), CASES)
def test_store_passes_localized_label(monkeypatch, lang, kind, key):
    i18n.set_language_override(lang)
    calls = capture(monkeypatch)
    real_run("store", "s3cret", kind)
    args, kwargs = calls[0]
    assert args[-1] == i18n.t(f"api.secret.label.{key}")
    assert args[3:5] == ["store", kind]
    assert kwargs["input"] == "s3cret"
    assert "s3cret" not in args


@pytest.mark.parametrize("action", ["lookup", "clear"])
def test_lookup_and_clear_have_no_label(monkeypatch, action):
    calls = capture(monkeypatch)
    real_run(action, "", "ical-url")
    assert len(calls[0][0]) == 5


def test_helper_fallback_labels_are_english():
    path = Path(secret_store.HELPER)
    source = path.read_text(encoding="utf-8")
    assert not re.search("[А-Яа-яІіЇїЄєҐґ]", source)
    kinds = next(
        ast.literal_eval(node.value)
        for node in ast.parse(source).body
        if isinstance(node, ast.Assign) and node.targets[0].id == "KINDS"
    )
    assert set(kinds) == {"refresh-token", "ical-url"}
    assert all(label.isascii() for _, label in kinds.values())
