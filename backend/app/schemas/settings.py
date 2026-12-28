from datetime import UTC, datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator


def _to_utc(value: datetime) -> datetime:
    # SQLite zwraca czas bez strefy, choć zapisujemy UTC. Odpowiedzi API są zawsze w UTC (docs/api.md).
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


UtcDatetime = Annotated[datetime, AfterValidator(_to_utc)]
"""Czas w odpowiedzi API: UTC, serializowany z sufiksem Z."""

CheckKind = Literal["ssl", "headers", "content", "dns", "whois", "screenshot"]
CheckIntervalSeconds = Annotated[int, Field(ge=300, le=604_800)]

# Ten sam przykład co tests/contract/settings_response.json (zgodność sprawdza test).
SETTINGS_EXAMPLE = {
    "check_budget_per_minute": 60,
    "optimizer_enabled": False,
    "check_intervals": {
        "ssl": 21600,
        "headers": 3600,
        "content": 1800,
        "dns": 3600,
        "whois": 43200,
        "screenshot": 3600,
    },
    "screenshot_diff_threshold": 5.0,
    "cert_warning_days": 14,
    "updated_at": "2026-11-05T12:00:00Z",
}


class SettingsResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True, json_schema_extra={"examples": [SETTINGS_EXAMPLE]}
    )

    check_budget_per_minute: int
    optimizer_enabled: bool
    check_intervals: dict[str, int]
    screenshot_diff_threshold: float
    cert_warning_days: int
    updated_at: UtcDatetime


class SettingsUpdate(BaseModel):
    """PATCH: dowolny podzbiór pól. check_intervals scala się z obecnymi (można podać jeden rodzaj)."""

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [{"check_budget_per_minute": 120, "check_intervals": {"dns": 1800}}]
        }
    )

    check_budget_per_minute: int | None = Field(default=None, ge=1, le=10_000)
    optimizer_enabled: bool | None = None
    check_intervals: dict[CheckKind, CheckIntervalSeconds] | None = None
    screenshot_diff_threshold: float | None = Field(default=None, ge=0, le=100)
    cert_warning_days: int | None = Field(default=None, ge=1, le=90)

    @field_validator("*")
    @classmethod
    def reject_null(cls, value):
        # Pominięte pole nie zmienia ustawienia. Jawne null byłoby niejednoznaczne, więc to błąd.
        if value is None:
            raise ValueError("wartość nie może być null")
        return value
