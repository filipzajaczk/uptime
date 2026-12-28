"""Kontrola rekordów DNS celu (F3, rodzaj `dns`).

Pytamy o rekordy A, AAAA, CNAME, MX, NS i TXT nazwy hosta celu. Każdy typ to osobne
zapytanie, ale wszystkie razem mieszczą się w jednym limicie czasu kontroli. Wartości są
znormalizowane (małe litery, bez kropki na końcu, posortowane), żeby ta sama strefa zawsze
dawała ten sam hash, niezależnie od kolejności odpowiedzi serwera.

Z linii poleceń: python -m checker.checks dns example.com
"""

from __future__ import annotations

import ipaddress
import time

import dns.exception
import dns.name
import dns.rdatatype
import dns.resolver

from checker.availability import DEFAULT_TIMEOUT
from checker.snapshots import Snapshot, SnapshotError, SnapshotKind, failed

RECORD_TYPES: tuple[str, ...] = ("A", "AAAA", "CNAME", "MX", "NS", "TXT")


def is_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        return False
    return True


def normalize_domain(host: str) -> str:
    """Nazwa hosta w postaci do zapytań i do `data.domain`: małe litery, bez kropki na końcu."""
    return host.strip().lower().rstrip(".")


def _name(value: dns.name.Name) -> str:
    return value.to_text(omit_final_dot=True).lower()


def format_record(rdata) -> str:
    """Jeden rekord jako tekst, według docs/api.md (MX jako „priorytet nazwa”)."""
    rdtype = rdata.rdtype
    if rdtype in (dns.rdatatype.A, dns.rdatatype.AAAA):
        return rdata.address
    if rdtype in (dns.rdatatype.CNAME, dns.rdatatype.NS):
        return _name(rdata.target)
    if rdtype == dns.rdatatype.MX:
        return f"{rdata.preference} {_name(rdata.exchange)}"
    if rdtype == dns.rdatatype.TXT:
        # Długi TXT (np. SPF, DKIM) jest dzielony na kawałki po 255 bajtów; sklejamy je.
        return b"".join(rdata.strings).decode("utf-8", errors="replace")
    return rdata.to_text()


def dns_data(domain: str, records: dict[str, list[str]]) -> dict:
    """Pole `data` migawki `dns`: wszystkie typy z RECORD_TYPES, wartości bez powtórzeń, posortowane."""
    return {
        "domain": domain,
        "records": {rtype: sorted(set(records.get(rtype, []))) for rtype in RECORD_TYPES},
    }


def make_resolver(nameservers: list[str] | None = None, port: int = 53) -> dns.resolver.Resolver:
    """Resolver systemowy, a gdy podano nameservers, tylko te serwery (np. serwer DNS na VM2)."""
    if nameservers:
        resolver = dns.resolver.Resolver(configure=False)
        resolver.nameservers = list(nameservers)
        resolver.port = port
        return resolver
    return dns.resolver.Resolver()


def _query(resolver: dns.resolver.Resolver, domain: str, rtype: str, deadline: float) -> list[str]:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise dns.exception.Timeout(timeout=0)
    answer = resolver.resolve(
        domain, rtype, lifetime=remaining, raise_on_no_answer=False, search=False
    )
    if answer.rrset is None:
        return []
    # Gdy nazwa jest aliasem, rrset dla A/MX/... to rekordy nazwy docelowej (np. adresy
    # serwera CDN), a sam alias widać w typie CNAME.
    return [format_record(rdata) for rdata in answer.rrset]


def classify_dns_error(exc: BaseException) -> tuple[SnapshotError, str]:
    """Typ błędu migawki i krótki opis dla człowieka."""
    if isinstance(exc, dns.resolver.NXDOMAIN):
        return SnapshotError.NOT_FOUND, "NXDOMAIN: domena nie istnieje"
    if isinstance(exc, dns.exception.Timeout):
        return SnapshotError.TIMEOUT, "brak odpowiedzi serwera DNS w limicie czasu"
    if isinstance(exc, dns.resolver.NoNameservers):
        # Każdy serwer odpowiedział błędem (np. SERVFAIL, REFUSED) albo był nieosiągalny.
        return SnapshotError.DNS, f"serwery DNS nie zwróciły odpowiedzi: {exc}"
    return SnapshotError.OTHER, str(exc) or type(exc).__name__


def check_dns(
    host: str,
    timeout: float = DEFAULT_TIMEOUT,
    resolver: dns.resolver.Resolver | None = None,
) -> Snapshot:
    """Pobiera rekordy DNS hosta. Dla adresu IP zwraca migawkę `not_applicable`.

    Brak rekordów danego typu to pusta lista, a nie błąd. Błąd któregokolwiek zapytania
    (NXDOMAIN, timeout, SERVFAIL) daje nieudaną migawkę, bo niepełne rekordy wyglądałyby
    jak zmiana strefy.
    """
    if is_ip_address(host):
        return failed(SnapshotKind.DNS, SnapshotError.NOT_APPLICABLE, "dns tylko dla nazwy domeny")
    domain = normalize_domain(host)
    resolver = resolver or make_resolver()
    deadline = time.monotonic() + timeout
    records: dict[str, list[str]] = {}
    try:
        for rtype in RECORD_TYPES:
            records[rtype] = _query(resolver, domain, rtype, deadline)
    except Exception as exc:
        error_type, message = classify_dns_error(exc)
        return failed(SnapshotKind.DNS, error_type, message)
    return Snapshot(SnapshotKind.DNS, ok=True, data=dns_data(domain, records))
