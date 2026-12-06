from typing import Literal, TypedDict

from .i18n import t

Status = Literal["ready", "offline", "busy", "denied", "error", "reading"]


class Reading(TypedDict):
    label: str
    value: str
    group: str
    key: str | None
    numeric_value: int | float | None


def field(
    label: str,
    value: object,
    group: str | None = None,
    *,
    key: str | None = None,
    numeric_value: float | None = None,
) -> Reading:
    if numeric_value is None and isinstance(value, (int, float)):
        numeric_value = value
    return {
        "label": label,
        "value": str(value),
        "group": group if group is not None else t("device.group.connection"),
        "key": key,
        "numeric_value": numeric_value,
    }
