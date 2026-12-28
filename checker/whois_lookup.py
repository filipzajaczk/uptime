"""Pobieranie WHOIS i wykrywanie zmian (funkcja F4).

`fetch_whois` zwraca `WhoisData` także przy błędzie (pole `error_type`), tak jak
`CheckResult` w `checker.availability`. `whois_hash` i `diff_whois` porównują dwa odczyty:
hash mówi, czy coś się zmieniło, diff opisuje co.

Uruchomienie na przykładowych domenach (sporadycznie, serwery WHOIS mają limity zapytań):

    python -m checker.whois_lookup
    python -m checker.whois_lookup onet.pl python.org
"""

from __future__ import annotations

import hashlib
import json
import re
import socket
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import Enum

import whois
from whois.exceptions import WhoisDomainNotFoundError, WhoisQuotaExceededError

DEFAULT_TIMEOUT_S = 10

# Domyślna lista domen przykładowych
DOMAINS = [
    "google.com",
    "onet.pl",
    "wikipedia.org",
    "python.org",
    "nask.pl",
]

# Biblioteka nie rzuca WhoisQuotaExceededError z żadnego parsera: rejestr przy limicie
# odpowiada tekstem, z którego nie da się odczytać pól, więc rozpoznajemy go po treści.
_RATE_LIMIT_TEXT = re.compile(
    r"limit exceeded|quota|too many (requests|queries)|rate limit|try again later",
    re.IGNORECASE,
)


class WhoisErrorType(str, Enum):
    """Typy błędów; wspólne nazwy jak w checker.availability.ErrorType."""

    NOT_FOUND = "not_found"
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    DNS = "dns"
    CONNECTION_REFUSED = "connection_refused"
    OTHER = "other"


@dataclass(frozen=True)
class WhoisData:
    domain: str
    ok: bool
    fetched_at: datetime
    registrar: str | None = None
    creation_date: datetime | None = None
    expiration_date: datetime | None = None
    name_servers: tuple[str, ...] = ()
    error_type: WhoisErrorType | None = None
    error_message: str | None = None

    def to_dict(self) -> dict:
        data = asdict(self)
        for key in ("fetched_at", "creation_date", "expiration_date"):
            if data[key] is not None:
                data[key] = data[key].isoformat()
        data["name_servers"] = list(self.name_servers)
        if self.error_type is not None:
            data["error_type"] = self.error_type.value
        return data


def _first(value):
    # Biblioteka zwraca czasem pojedynczą wartość, a czasem listę (np. kilka dat z różnych sekcji)
    return value[0] if isinstance(value, list) else value


def _to_utc(value) -> datetime | None:
    """Data w UTC. Rejestry nie podają strefy, więc datę bez strefy traktujemy jako UTC.

    NASK (.pl) podaje czas lokalny, więc przesunięcie do 2 h jest możliwe. Dla wykrywania
    zmian nie ma to znaczenia, bo ta sama data zawsze daje ten sam wynik.
    """
    value = _first(value)
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


def _clean_text(value) -> str | None:
    value = _first(value)
    if not isinstance(value, str):
        return None
    value = " ".join(value.split())
    return value or None


def normalize_name_servers(name_servers) -> tuple[str, ...]:
    """Serwery NS bez względu na wielkość liter i kolejność.

    Rejestry zwracają je różnie (np. .com wielkimi literami), więc bez normalizacji
    porównanie dwóch odczytów zgłaszałoby fałszywą zmianę NS.
    """
    if not name_servers:
        return ()
    if isinstance(name_servers, str):
        name_servers = [name_servers]
    return tuple(
        sorted({ns.strip().lower().rstrip(".") for ns in name_servers if ns and ns.strip()})
    )


def _first_line(text: str, limit: int = 200) -> str:
    # Przy braku domeny biblioteka wkłada do wyjątku całą odpowiedź rejestru.
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    return (lines[0] if lines else text.strip())[:limit]


def classify_error(exc: BaseException) -> WhoisErrorType:
    if isinstance(exc, WhoisQuotaExceededError) or _RATE_LIMIT_TEXT.search(str(exc)):
        return WhoisErrorType.RATE_LIMITED
    if isinstance(exc, WhoisDomainNotFoundError):
        return WhoisErrorType.NOT_FOUND
    # TimeoutError i socket.gaierror dziedziczą po OSError, więc sprawdzamy je przed ogólnymi.
    if isinstance(exc, TimeoutError):
        return WhoisErrorType.TIMEOUT
    if isinstance(exc, socket.gaierror):
        return WhoisErrorType.DNS
    if isinstance(exc, ConnectionRefusedError):
        return WhoisErrorType.CONNECTION_REFUSED
    return WhoisErrorType.OTHER


def fetch_whois(domain: str, timeout: int = DEFAULT_TIMEOUT_S) -> WhoisData:
    """Pobiera WHOIS domeny. Każdy błąd zamieniamy na wynik, żeby nie przerwać pracy workera."""
    fetched_at = datetime.now(UTC)
    try:
        # Domyślnie biblioteka połyka błędy sieci i zwraca pusty rekord,
        # przez co timeout wyglądałby jak brak domeny.
        w = whois.whois(domain, ignore_socket_errors=False, timeout=timeout, quiet=True)
    except Exception as exc:
        return WhoisData(
            domain=domain,
            ok=False,
            fetched_at=fetched_at,
            error_type=classify_error(exc),
            error_message=_first_line(str(exc)) or type(exc).__name__,
        )

    data = WhoisData(
        domain=domain,
        ok=True,
        fetched_at=fetched_at,
        registrar=_clean_text(w.registrar),
        creation_date=_to_utc(w.creation_date),
        expiration_date=_to_utc(w.expiration_date),
        name_servers=normalize_name_servers(w.name_servers),
    )
    if data.registrar or data.creation_date or data.expiration_date or data.name_servers:
        return data
    # Rejestr odpowiedział, ale bez żadnego z pól: limit zapytań albo nieznany format odpowiedzi.
    text = getattr(w, "text", "") or ""
    limited = _RATE_LIMIT_TEXT.search(text)
    return WhoisData(
        domain=domain,
        ok=False,
        fetched_at=fetched_at,
        error_type=WhoisErrorType.RATE_LIMITED if limited else WhoisErrorType.NOT_FOUND,
        error_message=_first_line(text) or "odpowiedź WHOIS bez danych",
    )


def _canonical(data: WhoisData) -> dict:
    """Pola istotne dla wykrywania zmian, w postaci niezależnej od zapisu w rejestrze."""
    registrar = _clean_text(data.registrar)
    return {
        "registrar": registrar.casefold() if registrar else None,
        "creation_date": data.creation_date.astimezone(UTC).isoformat() if data.creation_date else None,
        "expiration_date": (
            data.expiration_date.astimezone(UTC).isoformat() if data.expiration_date else None
        ),
        "name_servers": list(normalize_name_servers(data.name_servers)),
    }


def whois_hash(data: WhoisData) -> str:
    """SHA-256 stanu rekordu WHOIS: rejestrator, daty utworzenia i wygaśnięcia, serwery NS.

    Czas pobrania i treść błędów nie wchodzą do hasha, więc dwa odczyty niezmienionej
    domeny dają ten sam hash.
    """
    if not data.ok:
        raise ValueError(f"brak danych WHOIS dla {data.domain}: {data.error_type}")
    payload = json.dumps(_canonical(data), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


_FIELD_LABELS = {
    "registrar": "rejestrator",
    "creation_date": "data utworzenia",
    "expiration_date": "data wygaśnięcia",
    "name_servers": "serwery NS",
}


def _show(value) -> str:
    if value is None or value == ():
        return "brak"
    if isinstance(value, datetime):
        return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")
    if isinstance(value, tuple):
        return ", ".join(value)
    return str(value)


def diff_whois(old: WhoisData, new: WhoisData) -> list[str]:
    """Lista zmian w postaci „pole: stara → nowa”; pusta, gdy rekord się nie zmienił."""
    old_canonical, new_canonical = _canonical(old), _canonical(new)
    return [
        f"{label}: {_show(getattr(old, field))} → {_show(getattr(new, field))}"
        for field, label in _FIELD_LABELS.items()
        if old_canonical[field] != new_canonical[field]
    ]


def print_whois(domain: str) -> None:
    print(f"\n[+] Pobieranie WHOIS dla: {domain}")
    data = fetch_whois(domain)
    if not data.ok:
        print(f"    [!] {data.error_type.value}: {data.error_message}")
        return
    print(f"    - Rejestrator:     {_show(data.registrar)}")
    print(f"    - Data utworzenia: {_show(data.creation_date)}")
    print(f"    - Data wygaśnięcia:{_show(data.expiration_date)}")
    print(f"    - Serwery NS:      {_show(data.name_servers)}")
    print(f"    - Hash:            {whois_hash(data)}")


if __name__ == "__main__":
    print("=== POBIERANIE WHOIS (F4) ===")
    for d in sys.argv[1:] or DOMAINS:
        print_whois(d)
