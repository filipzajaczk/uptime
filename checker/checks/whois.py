"""Kontrola WHOIS celu (F4, rodzaj `whois`) na module checker.whois_lookup.

Pytamy o domenę zarejestrowaną, a nie o pełną nazwę hosta: dla `www.example.edu.pl` jest to
`example.edu.pl`. Hash migawki to `whois_hash` (docs/api.md, „Hash i wykrywanie zmian”), więc
różnice w zapisie rejestru (wielkość liter, kolejność NS) nie są zmianą.

Z linii poleceń (sporadycznie, serwery WHOIS mają limity zapytań):
python -m checker.checks whois example.edu.pl
"""

from __future__ import annotations

import whois

from checker.availability import DEFAULT_TIMEOUT
from checker.checks.dns import is_ip_address, normalize_domain
from checker.snapshots import Snapshot, SnapshotError, SnapshotKind, failed
from checker.whois_lookup import WhoisData, fetch_whois, whois_hash


def _iso_z(value) -> str | None:
    return value.isoformat().replace("+00:00", "Z") if value is not None else None


def registered_domain(host: str) -> str:
    """Domena zarejestrowana dla nazwy hosta, np. `example.edu.pl` dla `poczta.example.edu.pl`."""
    return whois.extract_domain(normalize_domain(host))


def whois_data(data: WhoisData) -> dict:
    """Pole `data` migawki `whois`: pola WhoisData bez `ok`, `fetched_at` i pól błędu."""
    return {
        "domain": data.domain,
        "registrar": data.registrar,
        "creation_date": _iso_z(data.creation_date),
        "expiration_date": _iso_z(data.expiration_date),
        "name_servers": list(data.name_servers),
    }


def whois_snapshot(data: WhoisData) -> Snapshot:
    if not data.ok:
        error = SnapshotError(data.error_type.value) if data.error_type else SnapshotError.OTHER
        return failed(SnapshotKind.WHOIS, error, data.error_message or error.value)
    return Snapshot(
        SnapshotKind.WHOIS, ok=True, data=whois_data(data), precomputed_hash=whois_hash(data)
    )


def check_whois(host: str, timeout: float = DEFAULT_TIMEOUT) -> Snapshot:
    """Pobiera WHOIS domeny celu. Dla adresu IP zwraca migawkę `not_applicable`."""
    if is_ip_address(host):
        return failed(
            SnapshotKind.WHOIS, SnapshotError.NOT_APPLICABLE, "whois tylko dla nazwy domeny"
        )
    # Biblioteka przyjmuje limit w pełnych sekundach.
    return whois_snapshot(fetch_whois(registered_domain(host), timeout=max(1, round(timeout))))
