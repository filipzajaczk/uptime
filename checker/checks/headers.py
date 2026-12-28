"""Kontrola nagłówków bezpieczeństwa HTTP (F3, rodzaj `headers`).

Bierzemy nagłówki odpowiedzi końcowej (po przekierowaniach). Lista nagłówków jest stała
(docs/api.md), więc zmiana innych nagłówków, np. daty albo ciasteczek, nie jest zmianą celu.
"""

from __future__ import annotations

import ssl

from checker.availability import DEFAULT_TIMEOUT
from checker.checks._http import fetch, fetch_failure, status_failure
from checker.snapshots import Snapshot, SnapshotKind

SECURITY_HEADERS: tuple[str, ...] = (
    "strict-transport-security",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
    "server",
)


def headers_data(status_code: int, headers) -> dict:
    """Pole `data` migawki `headers`: nazwy małymi literami, brakujący nagłówek to None."""
    values = {name: headers.get(name) for name in SECURITY_HEADERS}
    return {
        "status_code": status_code,
        "headers": values,
        "missing": sorted(name for name, value in values.items() if value is None),
    }


def check_headers(url: str, timeout: float = DEFAULT_TIMEOUT, verify: bool | ssl.SSLContext = True) -> Snapshot:
    try:
        # Treść nie jest potrzebna, czytamy tylko jej początek, żeby zamknąć odpowiedź.
        page = fetch(url, timeout, max_bytes=1, verify=verify)
    except Exception as exc:
        return fetch_failure(SnapshotKind.HEADERS, exc)
    failure = status_failure(SnapshotKind.HEADERS, page)
    if failure is not None:
        return failure
    return Snapshot(SnapshotKind.HEADERS, ok=True, data=headers_data(page.status_code, page.headers))
