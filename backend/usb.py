from pathlib import Path


def attribute(node: Path, name: str) -> str:
    try:
        return (node / name).read_text().strip()
    except (FileNotFoundError, NotADirectoryError):
        return ""


def usb_devices(product: str) -> list[Path]:
    return [
        entry.resolve()
        for entry in sorted(Path("/sys/bus/usb/devices").glob("*"))
        if attribute(entry, "idVendor") == "046d" and attribute(entry, "idProduct") == product
    ]


def nodes_for(subsystem: str, usb: Path) -> list[Path]:
    return [
        node
        for node in sorted((Path("/sys/class") / subsystem).glob("*"))
        if node.resolve().is_relative_to(usb)
    ]
