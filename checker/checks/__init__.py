"""Kontrole okresowe workera sprawdzeń (F3, F4): certyfikat, nagłówki, treść, DNS, WHOIS.

Każda kontrola dostaje zadanie z GET /api/v1/worker/checks i zwraca Snapshot. Błędy sieci
i celu zamienia na nieudaną migawkę, a nie na wyjątek, żeby nie przerywać pracy workera.
Nowy rodzaj to nowy wpis w CHECKS: pętla kontroli okresowych w checker/worker.py pyta
backend o wszystkie rodzaje z CHECKS.

`ca_file` to dodatkowe zaufane CA (WORKER_CA_FILE, CA symulatora na VM2). Dotyczy kontroli,
które łączą się po HTTPS: certyfikatu, nagłówków i treści.
"""

from __future__ import annotations

from collections.abc import Callable
from urllib.parse import urlsplit

from checker.availability import DEFAULT_TIMEOUT, classify_exception, tls_verify
from checker.checks.certificate import check_certificate
from checker.checks.content import check_content
from checker.checks.dns import check_dns
from checker.checks.headers import check_headers
from checker.checks.whois import check_whois
from checker.snapshots import Snapshot, SnapshotError, SnapshotKind, failed

__all__ = [
    "CHECKS",
    "check_certificate",
    "check_content",
    "check_dns",
    "check_headers",
    "check_whois",
    "run_periodic_check",
]


def _certificate(job: dict, timeout: float, ca_file: str | None) -> Snapshot:
    parts = urlsplit(job["url"])
    if parts.scheme != "https":
        return failed(SnapshotKind.SSL, SnapshotError.NOT_APPLICABLE, "certyfikat tylko dla https")
    return check_certificate(job["host"], parts.port or 443, timeout=timeout, cafile=ca_file)


def _headers(job: dict, timeout: float, ca_file: str | None) -> Snapshot:
    return check_headers(job["url"], timeout=timeout, verify=tls_verify(ca_file))


def _content(job: dict, timeout: float, ca_file: str | None) -> Snapshot:
    return check_content(job["url"], timeout=timeout, verify=tls_verify(ca_file))


def _dns(job: dict, timeout: float, _ca_file: str | None) -> Snapshot:
    return check_dns(job["host"], timeout=timeout)


def _whois(job: dict, timeout: float, _ca_file: str | None) -> Snapshot:
    return check_whois(job["host"], timeout=timeout)


# Rodzaje obsługiwane przez ten worker. O te rodzaje pyta GET /worker/checks?kinds=...
CHECKS: dict[SnapshotKind, Callable[[dict, float, str | None], Snapshot]] = {
    SnapshotKind.SSL: _certificate,
    SnapshotKind.HEADERS: _headers,
    SnapshotKind.CONTENT: _content,
    SnapshotKind.DNS: _dns,
    SnapshotKind.WHOIS: _whois,
}


def run_periodic_check(
    job: dict, timeout: float = DEFAULT_TIMEOUT, ca_file: str | None = None
) -> Snapshot:
    """Wykonuje kontrolę z zadania. Wyjątek kontroli daje nieudaną migawkę.

    Rodzaj spoza umowy API to błąd zadania, a nie celu, więc rzuca ValueError.
    """
    kind = SnapshotKind(job["kind"])
    check = CHECKS.get(kind)
    if check is None:
        return failed(kind, SnapshotError.NOT_APPLICABLE, f"worker nie obsługuje rodzaju {kind.value}")
    try:
        return check(job, timeout, ca_file)
    except Exception as exc:
        return failed(kind, SnapshotError(classify_exception(exc).value), str(exc) or type(exc).__name__)
