"""Migawki kontroli okresowych (F3–F5): wspólny format i hash dla wszystkich rodzajów.

Format i reguły są w docs/api.md, sekcja „Kontrole okresowe i migawki”. Hash liczymy tylko
tutaj, żeby worker sprawdzeń, worker zrzutów i testy liczyły go tak samo.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Any


class SnapshotKind(str, Enum):
    SSL = "ssl"
    HEADERS = "headers"
    CONTENT = "content"
    DNS = "dns"
    WHOIS = "whois"
    SCREENSHOT = "screenshot"


class SnapshotError(str, Enum):
    """Typy błędów migawki; pierwsze siedem jak w checker.availability.ErrorType."""

    TIMEOUT = "timeout"
    DNS = "dns"
    TLS = "tls"
    CONNECTION_REFUSED = "connection_refused"
    HTTP_4XX = "http_4xx"
    HTTP_5XX = "http_5xx"
    OTHER = "other"
    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    NOT_APPLICABLE = "not_applicable"


# Pola `data`, z których liczymy hash (docs/api.md, „Hash i wykrywanie zmian”). Zmiana pola
# spoza listy, np. `trusted` albo `status_code`, nie jest zmianą celu. WHOIS ma własny hash
# (checker.whois_lookup.whois_hash), a zrzut liczy go z bajtów obrazu.
HASHED_FIELDS: dict[SnapshotKind, tuple[str, ...]] = {
    SnapshotKind.SSL: ("issuer", "subject", "serial", "not_after", "san"),
    SnapshotKind.HEADERS: ("headers",),
    SnapshotKind.CONTENT: ("text",),
    SnapshotKind.DNS: ("records",),
}


def snapshot_hash(kind: SnapshotKind | str, data: dict[str, Any]) -> str:
    """SHA-256 (hex) z obiektu JSON z samymi polami z HASHED_FIELDS, kanonicznie zapisanego."""
    kind = SnapshotKind(kind)
    if kind not in HASHED_FIELDS:
        raise ValueError(f"hash dla rodzaju {kind.value} liczy jego moduł, nie snapshot_hash")
    fields = {name: data[name] for name in HASHED_FIELDS[kind]}
    raw = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Snapshot:
    """Wynik jednej kontroli okresowej. Przy ok=False data jest None, a error_type ustawiony."""

    kind: SnapshotKind
    ok: bool
    data: dict[str, Any] | None = None
    error_type: SnapshotError | None = None
    error_message: str | None = None
    # Hash policzony przez moduł rodzaju, gdy rodzaj ma własną regułę (WHOIS: whois_hash).
    precomputed_hash: str | None = None

    @property
    def hash(self) -> str | None:
        if not self.ok or self.data is None:
            return None
        if self.precomputed_hash is not None:
            return self.precomputed_hash
        return snapshot_hash(self.kind, self.data)

    def to_payload(self, target_id: str, captured_at: datetime) -> dict[str, Any]:
        """Treść POST /api/v1/worker/snapshots."""
        return {
            "target_id": target_id,
            "kind": self.kind.value,
            "captured_at": captured_at.isoformat(),
            "ok": self.ok,
            "error_type": self.error_type.value if self.error_type else None,
            "error_message": self.error_message,
            "hash": self.hash,
            "data": self.data if self.ok else None,
        }


def failed(kind: SnapshotKind, error_type: SnapshotError, message: str) -> Snapshot:
    return Snapshot(kind=kind, ok=False, error_type=error_type, error_message=message[:500])
