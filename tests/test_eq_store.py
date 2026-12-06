import json

import pytest

from backend import dock_protocol as protocol
from backend import eq_store


@pytest.fixture(autouse=True)
def state(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    return tmp_path


def write_raw(text):
    path = eq_store.state_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def test_missing_file_means_none():
    assert eq_store.load_custom() is None


def test_save_and_load_roundtrip():
    eq_store.save_custom((1, -2, 3, -4, 5))
    assert eq_store.load_custom() == (1, -2, 3, -4, 5)


@pytest.mark.parametrize(
    "text",
    [
        "{not json",
        json.dumps({"bands": [1, 2]}),
        json.dumps({"bands": [0, 0, 0, 0, 200]}),
        json.dumps([]),
        json.dumps({"bands": [True, 0, 0, 0, 0]}),
    ],
)
def test_invalid_file_means_none(text):
    write_raw(text)
    assert eq_store.load_custom() is None


@pytest.mark.parametrize("bands", [(0, 0, 0, 0), (0, 0, 0, 0, 200)])
def test_save_rejects_invalid_and_creates_nothing(bands):
    with pytest.raises(ValueError):
        eq_store.save_custom(bands)
    assert not eq_store.state_file().exists()


def test_state_directory_is_private():
    eq_store.save_custom((0, 0, 0, 0, 0))
    assert eq_store.state_file().parent.stat().st_mode & 0o777 == 0o700


def test_software_presets_are_distinct_and_in_range():
    tuples = list(protocol.SOFTWARE_PRESET_BANDS.values())
    for bands in tuples:
        assert len(bands) == protocol.BAND_COUNT
        assert all(protocol.BAND_MIN <= value <= protocol.BAND_MAX for value in bands)
    assert len(set(tuples)) == len(tuples)
    assert not set(tuples) & set(protocol.PRESET_BANDS.values())
