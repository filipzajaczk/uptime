from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.settings import UtcDatetime

SnapshotKindAny = Literal["ssl", "headers", "content", "dns", "whois", "screenshot"]


class SnapshotResponse(BaseModel):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "e5a1c2d4-1111-4222-8333-444455556666",
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "kind": "dns",
                    "captured_at": "2026-11-05T12:00:03Z",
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
                    "changed": True,
                    "changes": [
                        "NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"
                    ],
                }
            ]
        },
    )

    id: UUID
    target_id: UUID
    kind: SnapshotKindAny
    captured_at: UtcDatetime
    ok: bool
    error_type: str | None
    error_message: str | None
    hash: str | None
    data: dict[str, Any] | None
    changed: bool
    changes: list[str]


class ChangeResponse(SnapshotResponse):
    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "examples": [
                {
                    "id": "e5a1c2d4-1111-4222-8333-444455556666",
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "target_name": "Example",
                    "kind": "dns",
                    "captured_at": "2026-11-05T12:00:03Z",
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
                    "changed": True,
                    "changes": [
                        "NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"
                    ],
                }
            ]
        },
    )

    target_name: str


class CertificateResponse(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "target_id": "6efadee8-800f-416f-baa8-f39f63c527e9",
                    "target_name": "Example",
                    "snapshot_id": "f1a1c2d4-1111-4222-8333-444455556666",
                    "captured_at": "2026-11-05T06:00:03Z",
                    "issuer": "CN=R11, O=Let's Encrypt, C=US",
                    "subject": "CN=example.com",
                    "not_after": "2026-11-30T23:59:59Z",
                    "days_left": 25,
                    "trusted": True,
                }
            ]
        }
    )

    target_id: UUID
    target_name: str
    snapshot_id: UUID
    captured_at: UtcDatetime
    issuer: str
    subject: str
    not_after: UtcDatetime
    days_left: int
    trusted: bool
