import difflib
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from app.models.settings import Settings
from app.models.snapshot import Snapshot
from app.services.target_state import as_utc

MAX_CHANGE_LINES = 200


def _format_value(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, list):
        return ", ".join(str(item) for item in value) if value else "[]"
    return str(value)


def _diff_flat_dict(old_map: dict[str, Any], new_map: dict[str, Any], keys: list[str]) -> list[str]:
    changes: list[str] = []
    for key in keys:
        old_val = old_map.get(key)
        new_val = new_map.get(key)
        if old_val != new_val:
            changes.append(f"{key}: {_format_value(old_val)} → {_format_value(new_val)}")
    return changes[:MAX_CHANGE_LINES]


def compute_snapshot_changes(
    kind: str,
    old_data: dict[str, Any] | None,
    new_data: dict[str, Any] | None,
) -> list[str]:
    """Oblicza opis zmian między dwiema udanymi migawkami (docs/api.md)."""
    if not old_data or not new_data:
        return []

    if kind == "content":
        old_text = str(old_data.get("text") or "")
        new_text = str(new_data.get("text") or "")
        diff_lines = list(
            difflib.unified_diff(
                old_text.splitlines(),
                new_text.splitlines(),
                fromfile="before",
                tofile="after",
                lineterm="",
            )
        )
        return diff_lines[:MAX_CHANGE_LINES]

    if kind == "ssl":
        fields = [
            "issuer",
            "subject",
            "serial",
            "not_before",
            "not_after",
            "san",
            "trusted",
            "verify_error",
        ]
        return _diff_flat_dict(old_data, new_data, fields)

    if kind == "headers":
        old_headers = old_data.get("headers") or {}
        new_headers = new_data.get("headers") or {}
        all_keys = list(dict.fromkeys([*old_headers.keys(), *new_headers.keys()]))
        return _diff_flat_dict(old_headers, new_headers, all_keys)

    if kind == "dns":
        old_records = old_data.get("records") or {}
        new_records = new_data.get("records") or {}
        record_types = ["A", "AAAA", "CNAME", "MX", "NS", "TXT"]
        extra_types = [k for k in new_records if k not in record_types]
        return _diff_flat_dict(old_records, new_records, record_types + extra_types)

    if kind == "whois":
        fields = ["registrar", "creation_date", "expiration_date", "name_servers"]
        return _diff_flat_dict(old_data, new_data, fields)

    return []


def _parse_iso_utc(raw: Any) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return None
    return as_utc(dt)


def _ssl_alert_for_snapshot(
    db: Session,
    target_id: UUID,
    captured_at: datetime,
    data: dict[str, Any] | None,
    cert_warning_days: int,
) -> dict[str, Any] | None:
    """Alert cert_expiring wysyłany jest raz na parę (serial, not_after) w oknie cert_warning_days."""
    if not data:
        return None

    not_after = _parse_iso_utc(data.get("not_after"))
    serial = data.get("serial")
    if not_after is None or not serial:
        return None

    captured_utc = as_utc(captured_at)
    assert captured_utc is not None
    days_left = int((not_after - captured_utc).total_seconds() // 86400)

    if days_left > cert_warning_days:
        return None

    # Sprawdź wszystkie wcześniejsze udane migawki ssl tego celu z tym samym certyfikatem
    previous_ssl_snapshots = (
        db.query(Snapshot)
        .filter(
            Snapshot.target_id == target_id,
            Snapshot.kind == "ssl",
            Snapshot.ok.is_(True),
            Snapshot.captured_at < captured_utc,
        )
        .order_by(Snapshot.captured_at.asc())
        .all()
    )

    for prev in previous_ssl_snapshots:
        prev_data = prev.data or {}
        if (
            prev_data.get("serial") == serial
            and _parse_iso_utc(prev_data.get("not_after")) == not_after
        ):
            prev_captured = as_utc(prev.captured_at)
            if prev_captured is not None:
                prev_days_left = int((not_after - prev_captured).total_seconds() // 86400)
                if prev_days_left <= cert_warning_days:
                    # Alert dla tego certyfikatu został już wcześniej wygenerowany
                    return None

    return {
        "type": "cert_expiring",
        "not_after": not_after,
        "days_left": days_left,
    }


def build_snapshot_alert(
    db: Session,
    snapshot: Snapshot,
    settings_row: Settings,
) -> dict[str, Any] | None:
    """Zwraca alert dla danej migawki (zarówno nowej, jak i przy idempotentnym ponowieniu)."""
    if not snapshot.ok:
        return None

    if snapshot.kind in ("dns", "whois") and snapshot.changed:
        return {
            "type": "change",
            "kind": snapshot.kind,
            "changes": list(snapshot.changes or []),
        }

    if snapshot.kind == "ssl":
        return _ssl_alert_for_snapshot(
            db=db,
            target_id=snapshot.target_id,
            captured_at=snapshot.captured_at,
            data=snapshot.data,
            cert_warning_days=settings_row.cert_warning_days,
        )

    return None


def find_previous_successful_snapshot(
    db: Session,
    target_id: UUID,
    kind: str,
    before_captured_at: datetime,
) -> Snapshot | None:
    return (
        db.query(Snapshot)
        .filter(
            Snapshot.target_id == target_id,
            Snapshot.kind == kind,
            Snapshot.ok.is_(True),
            Snapshot.captured_at < before_captured_at,
        )
        .order_by(Snapshot.captured_at.desc())
        .first()
    )
