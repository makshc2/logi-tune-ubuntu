from uuid import UUID

import pytest

from backend.camera import extension_units


def test_only_video_control_extension_units():
    guid = UUID("ffe52d21-8030-4e2c-82d9-f587d00540bd")
    extension = bytes((26, 0x24, 6, 11)) + guid.bytes_le + bytes(6)
    video_control = bytes.fromhex("09 04 00 00 01 0e 01 00 00")
    video_stream = bytes.fromhex("09 04 01 00 00 0e 02 00 00")
    descriptors = video_stream + extension + video_control + extension
    assert extension_units(descriptors) == [f"№ 11 · {guid}"]


def test_incomplete_usb_descriptor():
    with pytest.raises(ValueError):
        extension_units(b"\x1a\x24\x06")
