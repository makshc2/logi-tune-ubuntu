from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Option(BaseModel):
    value: int
    label: str


class Setting(BaseModel):
    key: str
    label: str
    kind: Literal["range", "choice", "switch", "action"]
    value: int
    minimum: int = 0
    maximum: int = 1
    step: int = 1
    unit: str = ""
    options: list[Option] = Field(default_factory=list)
    disabled: bool = False

    def validate_write(self, value: int):
        if self.disabled:
            raise ValueError("Параметр зараз недоступний для зміни.")
        if self.kind == "choice":
            valid = any(option.value == value for option in self.options)
        elif self.kind == "action":
            valid = value == 1
        else:
            valid = (
                self.minimum <= value <= self.maximum and (value - self.minimum) % self.step == 0
            )
        if not valid:
            raise ValueError("Пристрій не підтримує вибране значення.")


class Change(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    key: str = Field(min_length=1, max_length=64)
    value: int


class SettingsPage(BaseModel):
    controls: list[Setting] = Field(default_factory=list)
    unavailable: str | None = None


def validate(controls: list[Setting], change: Change) -> Setting:
    setting = next((item for item in controls if item.key == change.key), None)
    if setting is None:
        raise ValueError("Цей параметр недоступний для пристрою.")
    setting.validate_write(change.value)
    return setting
