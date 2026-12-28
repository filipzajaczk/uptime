"""Testy kontroli DNS i WHOIS bez zapytań do cudzych serwerów.

DNS: lokalny serwer UDP na 127.0.0.1 odpowiada ze słownika stref, więc kontrola przechodzi
prawdziwą drogę przez dnspython (zapytanie, odpowiedź, NXDOMAIN, SERVFAIL, brak odpowiedzi).
WHOIS: biblioteka python-whois jest zamockowana, tak jak w test_whois_lookup.py.
"""

from __future__ import annotations

import json
import socket
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import dns.flags
import dns.message
import dns.name
import dns.rcode
import dns.rdatatype
import dns.rrset
import pytest

from checker import whois_lookup
from checker.checks import CHECKS, run_periodic_check
from checker.checks import dns as checks_dns
from checker.checks.dns import RECORD_TYPES, check_dns, make_resolver
from checker.checks.whois import check_whois, registered_domain, whois_snapshot
from checker.snapshots import Snapshot, SnapshotError, SnapshotKind, snapshot_hash
from checker.whois_lookup import WhoisData, WhoisErrorType, whois_hash

CONTRACT = Path(__file__).resolve().parents[1] / "contract"
NOW = datetime(2026, 11, 12, 12, 0, tzinfo=UTC)


def contract(name: str):
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


# --- Lokalny serwer DNS --------------------------------------------------------------------


class DnsServer:
    """Serwer DNS na UDP. `zones`: nazwa → typ → lista rekordów w zapisie strefy.

    Nazwa spoza `zones` daje NXDOMAIN, nazwa z `servfail` daje SERVFAIL, a nazwa
    z `silent` zostaje bez odpowiedzi (timeout). CNAME jest rozwijany jak w prawdziwym serwerze.
    """

    def __init__(self) -> None:
        self.zones: dict[str, dict[str, list[str]]] = {}
        self.servfail: set[str] = set()
        self.silent: set[str] = set()
        self.queries: list[tuple[str, str]] = []
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.bind(("127.0.0.1", 0))
        self.sock.settimeout(0.1)
        self.port = self.sock.getsockname()[1]
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._serve, daemon=True)
        self._thread.start()

    def resolver(self):
        return make_resolver(["127.0.0.1"], port=self.port)

    def _answer(self, response: dns.message.Message, qname: dns.name.Name, rdtype: int) -> None:
        name = qname.to_text(omit_final_dot=True).lower()
        rtype = dns.rdatatype.to_text(rdtype)
        zone = self.zones[name]
        if rtype in zone:
            response.answer.append(dns.rrset.from_text_list(qname, 300, "IN", rtype, zone[rtype]))
        elif "CNAME" in zone:
            [target] = zone["CNAME"]
            response.answer.append(dns.rrset.from_text_list(qname, 300, "IN", "CNAME", [target]))
            target_name = dns.name.from_text(target)
            if target_name.to_text(omit_final_dot=True).lower() in self.zones:
                self._answer(response, target_name, rdtype)

    def _serve(self) -> None:
        while not self._stop.is_set():
            try:
                wire, address = self.sock.recvfrom(4096)
            except (TimeoutError, OSError):
                continue
            query = dns.message.from_wire(wire)
            question = query.question[0]
            name = question.name.to_text(omit_final_dot=True).lower()
            self.queries.append((name, dns.rdatatype.to_text(question.rdtype)))
            if name in self.silent:
                continue
            response = dns.message.make_response(query)
            response.flags |= dns.flags.AA
            if name in self.servfail:
                response.set_rcode(dns.rcode.SERVFAIL)
            elif name not in self.zones:
                response.set_rcode(dns.rcode.NXDOMAIN)
            else:
                self._answer(response, question.name, question.rdtype)
            self.sock.sendto(response.to_wire(), address)

    def close(self) -> None:
        self._stop.set()
        self._thread.join()
        self.sock.close()


@pytest.fixture
def server() -> Iterator[DnsServer]:
    dns_server = DnsServer()
    yield dns_server
    dns_server.close()


EXAMPLE_ZONE = {
    "A": ["93.184.215.14"],
    "MX": ["10 mail.example.com."],
    "NS": ["c.iana-servers.net.", "a.iana-servers.net."],
    "TXT": ['"v=spf1 -all"'],
}


# --- DNS -----------------------------------------------------------------------------------


def test_dns_records_are_normalized_and_sorted(server: DnsServer) -> None:
    server.zones["uptime.test"] = {
        "A": ["192.0.2.20", "192.0.2.3"],
        "AAAA": ["2001:DB8:0:0::1"],
        "MX": ["20 MX2.Uptime.Test.", "10 mx1.uptime.test."],
        "NS": ["NS2.UPTIME.TEST.", "ns1.uptime.test."],
        # Długi TXT dzielony na kawałki po 255 bajtów przychodzi jako kilka napisów.
        "TXT": ['"v=spf1 include:_spf.uptime.test " "-all"', '"google-site-verification=abc"'],
    }
    snapshot = check_dns("Uptime.Test.", timeout=2, resolver=server.resolver())
    assert snapshot.ok, snapshot.error_message
    assert snapshot.data == {
        "domain": "uptime.test",
        "records": {
            "A": ["192.0.2.20", "192.0.2.3"],
            "AAAA": ["2001:db8::1"],
            "CNAME": [],
            "MX": ["10 mx1.uptime.test", "20 mx2.uptime.test"],
            "NS": ["ns1.uptime.test", "ns2.uptime.test"],
            "TXT": ["google-site-verification=abc", "v=spf1 include:_spf.uptime.test -all"],
        },
    }
    assert snapshot.hash == snapshot_hash("dns", snapshot.data)
    assert [rtype for _, rtype in server.queries] == list(RECORD_TYPES)


def test_dns_data_follows_contract_rules(server: DnsServer) -> None:
    server.zones["example.com"] = EXAMPLE_ZONE
    data = check_dns("example.com", timeout=2, resolver=server.resolver()).data
    example = contract("snapshot_data_examples.json")["dns"]
    assert set(data) == set(example)
    assert list(data["records"]) == list(example["records"])
    for values in data["records"].values():
        assert values == sorted(values)
        assert not any(value.endswith(".") for value in values)


def test_dns_snapshot_reproduces_contract_request(
    server: DnsServer, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Strefa z przykładu umowy daje dokładnie migawkę z worker_snapshot_request.json."""
    server.zones["example.com"] = EXAMPLE_ZONE
    monkeypatch.setattr(checks_dns, "make_resolver", lambda *args, **kwargs: server.resolver())
    request = contract("worker_snapshot_request.json")
    job = contract("worker_checks_response.json")[0]
    snapshot = run_periodic_check(job, timeout=2)
    payload = snapshot.to_payload(request["target_id"], datetime.fromisoformat(request["captured_at"]))
    assert payload == request


def test_missing_record_types_are_empty_lists(server: DnsServer) -> None:
    server.zones["only-a.test"] = {"A": ["192.0.2.1"]}
    snapshot = check_dns("only-a.test", timeout=2, resolver=server.resolver())
    assert snapshot.ok
    assert snapshot.data["records"] == {
        "A": ["192.0.2.1"],
        "AAAA": [],
        "CNAME": [],
        "MX": [],
        "NS": [],
        "TXT": [],
    }


def test_alias_shows_cname_and_target_addresses(server: DnsServer) -> None:
    server.zones["www.uptime.test"] = {"CNAME": ["cdn.provider.test."]}
    server.zones["cdn.provider.test"] = {"A": ["192.0.2.50"]}
    records = check_dns("www.uptime.test", timeout=2, resolver=server.resolver()).data["records"]
    assert records["CNAME"] == ["cdn.provider.test"]
    assert records["A"] == ["192.0.2.50"]


def test_answer_order_does_not_change_hash(server: DnsServer) -> None:
    server.zones["a.test"] = {"NS": ["ns1.a.test.", "ns2.a.test."], "A": ["192.0.2.1", "192.0.2.2"]}
    first = check_dns("a.test", timeout=2, resolver=server.resolver())
    server.zones["a.test"] = {"NS": ["NS2.A.TEST.", "ns1.a.test."], "A": ["192.0.2.2", "192.0.2.1"]}
    second = check_dns("a.test", timeout=2, resolver=server.resolver())
    assert first.hash == second.hash


@pytest.mark.parametrize(
    ("rtype", "old", "new"),
    [
        ("NS", ["ns1.a.test."], ["ns1.other.test."]),
        ("A", ["192.0.2.1"], ["192.0.2.9"]),
        ("MX", ["10 mx.a.test."], ["20 mx.a.test."]),
        ("TXT", ['"v=spf1 -all"'], ['"v=spf1 ~all"']),
    ],
)
def test_record_change_changes_hash(server: DnsServer, rtype: str, old, new) -> None:
    server.zones["a.test"] = {rtype: old}
    before = check_dns("a.test", timeout=2, resolver=server.resolver())
    server.zones["a.test"] = {rtype: new}
    after = check_dns("a.test", timeout=2, resolver=server.resolver())
    assert before.hash != after.hash


def test_nxdomain_is_not_found(server: DnsServer) -> None:
    snapshot = check_dns("nie-ma-takiej.test", timeout=2, resolver=server.resolver())
    assert not snapshot.ok
    assert snapshot.error_type is SnapshotError.NOT_FOUND
    assert "NXDOMAIN" in snapshot.error_message
    assert snapshot.data is None and snapshot.hash is None


def test_servfail_is_dns_error(server: DnsServer) -> None:
    server.servfail.add("zepsuty.test")
    snapshot = check_dns("zepsuty.test", timeout=2, resolver=server.resolver())
    assert snapshot.error_type is SnapshotError.DNS


def test_silent_server_is_timeout_within_one_limit(server: DnsServer) -> None:
    """Sześć zapytań mieści się razem w jednym limicie czasu kontroli, a nie sześciu."""
    server.silent.add("cisza.test")
    started = time.monotonic()
    snapshot = check_dns("cisza.test", timeout=0.5, resolver=server.resolver())
    assert time.monotonic() - started < 2
    assert snapshot.error_type is SnapshotError.TIMEOUT


def test_unreachable_server_is_reported_not_raised() -> None:
    # Port bez serwera: brak odpowiedzi albo ICMP „port unreachable”, nigdy wyjątek.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    snapshot = check_dns("a.test", timeout=0.5, resolver=make_resolver(["127.0.0.1"], port))
    assert not snapshot.ok
    assert snapshot.error_type in {SnapshotError.TIMEOUT, SnapshotError.DNS}


@pytest.mark.parametrize("host", ["192.168.1.32", "::1", "[2001:db8::1]"])
@pytest.mark.parametrize("kind", ["dns", "whois"])
def test_ip_target_is_not_applicable_without_queries(
    kind: str, host: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    def no_network(*args, **kwargs):
        raise AssertionError("kontrola dla adresu IP nie może pytać sieci")

    monkeypatch.setattr(checks_dns, "make_resolver", no_network)
    monkeypatch.setattr(whois_lookup.whois, "whois", no_network)
    snapshot = run_periodic_check({"kind": kind, "url": f"http://{host}", "host": host})
    assert snapshot.kind is SnapshotKind(kind)
    assert snapshot.error_type is SnapshotError.NOT_APPLICABLE


def test_worker_handles_dns_and_whois() -> None:
    assert SnapshotKind.DNS in CHECKS and SnapshotKind.WHOIS in CHECKS


# --- WHOIS ---------------------------------------------------------------------------------


def record(**fields) -> SimpleNamespace:
    base = {
        "registrar": "RESERVED-Internet Assigned Numbers Authority",
        "creation_date": datetime(1995, 8, 14, 4, 0),
        "expiration_date": [datetime(2027, 8, 13, 4, 0), datetime(2027, 8, 13, 4, 0)],
        "name_servers": ["B.IANA-SERVERS.NET", "a.iana-servers.net"],
    }
    return SimpleNamespace(**(base | fields))


def fake_whois(monkeypatch: pytest.MonkeyPatch, result=None, error: BaseException | None = None):
    calls: list[tuple[str, dict]] = []

    def fake(domain, **kwargs):
        calls.append((domain, kwargs))
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(whois_lookup.whois, "whois", fake)
    return calls


def test_whois_data_matches_contract_example(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_whois(monkeypatch, record())
    snapshot = check_whois("example.com", timeout=5)
    assert snapshot.ok
    assert snapshot.data == contract("snapshot_data_examples.json")["whois"]
    payload = snapshot.to_payload("t", NOW)
    assert payload["hash"] == whois_hash(whois_lookup.fetch_whois("example.com"))
    assert len(payload["hash"]) == 64


def test_whois_asks_for_registered_domain(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = fake_whois(monkeypatch, record())
    snapshot = check_whois("POCZTA.example.edu.pl.", timeout=7.4)
    assert [domain for domain, _ in calls] == ["example.edu.pl"]
    assert calls[0][1]["timeout"] == 7
    assert snapshot.data["domain"] == "example.edu.pl"


@pytest.mark.parametrize(
    ("host", "expected"),
    [("www.example.com", "example.com"), ("a.b.example.co.uk", "example.co.uk")],
)
def test_registered_domain(host: str, expected: str) -> None:
    assert registered_domain(host) == expected


@pytest.mark.parametrize(
    "change",
    [
        {"name_servers": ["ns1.nowy-hosting.pl", "ns2.nowy-hosting.pl"]},
        {"registrar": "Inny Rejestrator Sp. z o.o."},
        {"expiration_date": datetime(2028, 8, 13, 4, 0)},
    ],
)
def test_ns_or_registrar_change_changes_hash(monkeypatch: pytest.MonkeyPatch, change) -> None:
    fake_whois(monkeypatch, record())
    before = check_whois("example.com")
    fake_whois(monkeypatch, record(**change))
    after = check_whois("example.com")
    assert before.hash != after.hash


def test_whois_notation_does_not_change_hash(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_whois(monkeypatch, record())
    before = check_whois("example.com")
    fake_whois(
        monkeypatch,
        record(
            registrar="  reserved-internet assigned   numbers authority ",
            name_servers=["A.IANA-SERVERS.NET.", "b.iana-servers.net"],
        ),
    )
    assert check_whois("example.com").hash == before.hash


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (TimeoutError("timed out"), SnapshotError.TIMEOUT),
        (socket.gaierror("Name or service not known"), SnapshotError.DNS),
        (ConnectionRefusedError(), SnapshotError.CONNECTION_REFUSED),
        (RuntimeError("Your query limit exceeded"), SnapshotError.RATE_LIMITED),
        (RuntimeError("coś dziwnego"), SnapshotError.OTHER),
    ],
)
def test_whois_errors_become_failed_snapshot(
    monkeypatch: pytest.MonkeyPatch, error: BaseException, expected: SnapshotError
) -> None:
    fake_whois(monkeypatch, error=error)
    payload = check_whois("example.com").to_payload("t", NOW)
    assert payload["ok"] is False
    assert payload["error_type"] == expected.value
    assert payload["hash"] is None and payload["data"] is None


def test_whois_without_fields_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_whois(
        monkeypatch,
        record(registrar=None, creation_date=None, expiration_date=None, name_servers=None),
    )
    assert check_whois("example.com").error_type is SnapshotError.NOT_FOUND


@pytest.mark.parametrize("error", list(WhoisErrorType))
def test_every_whois_error_type_maps_to_snapshot_error(error: WhoisErrorType) -> None:
    data = WhoisData("example.com", ok=False, fetched_at=NOW, error_type=error, error_message="x")
    snapshot = whois_snapshot(data)
    assert snapshot.error_type is SnapshotError(error.value)


def test_precomputed_hash_is_dropped_for_failed_snapshot() -> None:
    snapshot = Snapshot(SnapshotKind.WHOIS, ok=False, precomputed_hash="a" * 64)
    assert snapshot.hash is None
