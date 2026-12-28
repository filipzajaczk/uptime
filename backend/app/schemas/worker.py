import re
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from app.schemas.settings import UtcDatetime

# Wartości checker.availability.ErrorType.
ErrorType = Literal["timeout", "dns", "tls", "connection_refused", "http_4xx", "http_5xx", "other"]

# Rodzaje kontroli okresowych (docs/api.md)
CheckKind = Literal["ssl", "headers", "content", "dns", "whois", "screenshot"]
SnapshotKind = Literal["ssl", "headers", "content", "dns", "whois"]

SnapshotErrorType = Literal[
    "timeout",
    "dns",
    "tls",
    "connection_refused",
    "http_4xx",
    "http_5xx",
    "not_found",
    "rate_limited",
    "not_applicable",
    "other",
]

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


def _validate_captured_at_utc(v: datetime) -> datetime:
    if v > datetime.now(UTC) + timedelta(seconds=60):
        raise ValueError("captured_at cannot be more than 60 seconds in the future")
    return v.astimezone(UTC)


class WorkerJobResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "url": "https://example.com",
                    "protocol": "https",
                    "status": "up",
                    "claimed_until": "2026-11-05T12:02:00+00:00",
                }
            ]
        },
    )

    target_id: UUID
    url: str
    protocol: str
    status: str
    claimed_until: datetime


class WorkerResultCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "checked_at": "2026-11-05T12:00:03+00:00",
                    "target": "https://example.com",
                    "ok": False,
                    "status_code": 503,
                    "response_time_ms": 412.7,
                    "error_type": "http_5xx",
                    "error_message": "Service Unavailable",
                    "confirmed": True,
                }
            ]
        }
    )

    target_id: UUID
    checked_at: AwareDatetime
    target: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
    ok: bool
    status_code: int | None = None
    response_time_ms: float | None = None
    error_type: ErrorType | None = None
    error_message: str | None = None
    # Czy ponowienia też się nie udały. Bez tego porażka nie zmienia stanu celu.
    confirmed: bool = False

    @field_validator("checked_at")
    @classmethod
    def validate_checked_at(cls, v: datetime) -> datetime:
        if v > datetime.now(UTC) + timedelta(seconds=60):
            raise ValueError("checked_at cannot be more than 60 seconds in the future")
        return v.astimezone(UTC)


class WorkerAlert(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    type: Literal["down", "up"]
    downtime_seconds: int | None = None


class WorkerResultResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "b3a1c2d4-1111-4222-8333-444455556666",
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "next_check_at": "2026-11-05T12:01:03+00:00",
                    "alert": {"type": "down", "downtime_seconds": None},
                }
            ]
        },
    )

    id: UUID
    target_id: UUID
    next_check_at: datetime | None = None
    alert: WorkerAlert | None = None


class WorkerCheckJobResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "kind": "dns",
                    "url": "https://example.com",
                    "host": "example.com",
                    "claimed_until": "2026-11-05T12:02:00Z",
                    "previous_screenshot_id": None,
                }
            ]
        }
    )

    target_id: UUID
    kind: CheckKind
    url: str
    host: str
    claimed_until: UtcDatetime
    previous_screenshot_id: UUID | None = None


class WorkerSnapshotCreate(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "kind": "dns",
                    "captured_at": "2026-11-05T12:00:03+00:00",
                    "ok": True,
                    "error_type": None,
                    "error_message": None,
                    "hash": "f0170eebbec8314b46d0a80eff7de5c3189c5eb296d494462c88e4fd2f59e31f",
                    "data": {
                        "domain": "example.com",
                        "records": {
                            "A": ["93.184.215.14"],
                            "AAAA": [],
                            "CNAME": [],
                            "MX": ["10 mail.example.com"],
                            "NS": ["a.iana-servers.net", "c.iana-servers.net"],
                            "TXT": ["v=spf1 -all"],
                        },
                    },
                }
            ]
        }
    )

    target_id: UUID
    kind: SnapshotKind
    captured_at: AwareDatetime
    ok: bool
    error_type: SnapshotErrorType | None = None
    error_message: str | None = None
    hash: str | None = None
    data: dict[str, Any] | None = None

    @field_validator("captured_at")
    @classmethod
    def validate_captured_at(cls, v: datetime) -> datetime:
        return _validate_captured_at_utc(v)

    @model_validator(mode="after")
    def validate_payload_consistency(self) -> "WorkerSnapshotCreate":
        if self.ok:
            if not self.hash or not SHA256_RE.match(self.hash):
                raise ValueError("hash musi być 64-znakowym ciągiem hex przy ok: true")
            if self.data is None or not isinstance(self.data, dict):
                raise ValueError("data jest wymagane przy ok: true")
        else:
            if self.hash is not None or self.data is not None:
                raise ValueError("hash i data muszą być null przy ok: false")
        return self


class WorkerScreenshotMeta(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "captured_at": "2026-11-05T12:00:03+00:00",
                    "ok": True,
                    "error_type": None,
                    "error_message": None,
                    "hash": "1b4f0e9851971998e732078544c96b36c3d01cedf7caa332359d6f1d83567014",
                    "width": 1280,
                    "height": 800,
                    "previous_screenshot_id": "c9a1c2d4-1111-4222-8333-444455556666",
                    "diff_percent": 12.4,
                }
            ]
        }
    )

    target_id: UUID
    captured_at: AwareDatetime
    ok: bool
    error_type: SnapshotErrorType | None = None
    error_message: str | None = None
    hash: str | None = None
    width: int | None = Field(default=None, ge=1)
    height: int | None = Field(default=None, ge=1)
    previous_screenshot_id: UUID | None = None
    diff_percent: float | None = Field(default=None, ge=0.0, le=100.0)

    @field_validator("captured_at")
    @classmethod
    def validate_captured_at(cls, v: datetime) -> datetime:
        return _validate_captured_at_utc(v)

    @model_validator(mode="after")
    def validate_screenshot_meta(self) -> "WorkerScreenshotMeta":
        if self.ok:
            if not self.hash or not SHA256_RE.match(self.hash):
                raise ValueError("hash musi być 64-znakowym ciągiem hex przy ok: true")
            if self.width is None or self.height is None:
                raise ValueError("width i height są wymagane przy ok: true")
        else:
            if self.hash is not None:
                raise ValueError("hash musi być null przy ok: false")
        return self


class WorkerSnapshotChangeAlert(BaseModel):
    type: Literal["change"] = "change"
    kind: Literal["dns", "whois"]
    changes: list[str]


class WorkerCertExpiringAlert(BaseModel):
    type: Literal["cert_expiring"] = "cert_expiring"
    not_after: UtcDatetime
    days_left: int


WorkerSnapshotAlert = WorkerSnapshotChangeAlert | WorkerCertExpiringAlert


class WorkerSnapshotResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "e5a1c2d4-1111-4222-8333-444455556666",
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "kind": "dns",
                    "changed": True,
                    "changes": [
                        "NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"
                    ],
                    "next_at": "2026-11-05T13:00:03Z",
                    "alert": {
                        "type": "change",
                        "kind": "dns",
                        "changes": [
                            "NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"
                        ],
                    },
                }
            ]
        },
    )

    id: UUID
    target_id: UUID
    kind: CheckKind
    changed: bool
    changes: list[str]
    next_at: UtcDatetime | None = None
    alert: WorkerSnapshotAlert | None = None
