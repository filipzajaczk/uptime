"""Testy WHOIS bez odpytywania prawdziwych serwerów (biblioteka python-whois jest zamockowana)."""

import socket
from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from whois.exceptions import WhoisDomainNotFoundError, WhoisQuotaExceededError

from checker import whois_lookup
from checker.whois_lookup import (
    WhoisData,
    WhoisErrorType,
    diff_whois,
    fetch_whois,
    normalize_name_servers,
    whois_hash,
)

FETCHED = datetime(2026, 11, 6, 12, 0, tzinfo=UTC)


def data(**fields) -> WhoisData:
    base = {
        "domain": "example.pl",
        "ok": True,
        "fetched_at": FETCHED,
        "registrar": "NASK",
        "creation_date": datetime(2001, 5, 10, tzinfo=UTC),
        "expiration_date": datetime(2027, 5, 10, tzinfo=UTC),
        "name_servers": ("ns1.example.pl", "ns2.example.pl"),
    }
    return WhoisData(**(base | fields))


def fake_whois(monkeypatch: pytest.MonkeyPatch, result=None, error: BaseException | None = None):
    calls = []

    def fake(domain, **kwargs):
        calls.append(kwargs)
        if error is not None:
            raise error
        return result

    monkeypatch.setattr(whois_lookup.whois, "whois", fake)
    return calls


def entry(**fields) -> SimpleNamespace:
    base = {"registrar": None, "creation_date": None, "expiration_date": None, "name_servers": None}
    return SimpleNamespace(**(base | fields))


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            ["NS2.GOOGLE.COM", "ns1.google.com", "NS1.GOOGLE.COM"],
            ("ns1.google.com", "ns2.google.com"),
        ),
        ("NS1.EXAMPLE.PL.", ("ns1.example.pl",)),
        (("ns1.a.pl", None, ""), ("ns1.a.pl",)),
        (None, ()),
        ([], ()),
    ],
)
def test_normalize_name_servers(raw, expected) -> None:
    assert normalize_name_servers(raw) == expected


# fetch_whois: dane


def test_fetch_whois_returns_dataclass_with_utc_dates(monkeypatch: pytest.MonkeyPatch) -> None:
    created = datetime(1997, 9, 15, 4, 0)
    calls = fake_whois(
        monkeypatch,
        entry(
            registrar="  MarkMonitor   Inc. ",
            creation_date=[created, datetime(1997, 9, 16)],
            expiration_date=datetime(2028, 9, 14, 6, 0, tzinfo=timezone(timedelta(hours=2))),
            name_servers=["NS2.GOOGLE.COM", "NS1.GOOGLE.COM"],
        ),
    )
    result = fetch_whois("google.com")

    assert isinstance(result, WhoisData)
    assert result.ok and result.error_type is None
    assert result.registrar == "MarkMonitor Inc."
    assert result.creation_date == datetime(1997, 9, 15, 4, 0, tzinfo=UTC)
    assert result.expiration_date == datetime(2028, 9, 14, 4, 0, tzinfo=UTC)
    assert result.expiration_date.tzinfo == UTC
    assert result.name_servers == ("ns1.google.com", "ns2.google.com")
    assert result.fetched_at.tzinfo == UTC
    # Błędy sieci mają trafić do nas, a nie zostać połknięte przez bibliotekę.
    assert calls[0]["ignore_socket_errors"] is False


def test_unparsed_date_is_none(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_whois(monkeypatch, entry(registrar="NASK", creation_date="2001.05.10 nieznany format"))
    assert fetch_whois("example.pl").creation_date is None


def test_to_dict_is_json_ready(monkeypatch: pytest.MonkeyPatch) -> None:
    result = data().to_dict()
    assert result["creation_date"] == "2001-05-10T00:00:00+00:00"
    assert result["name_servers"] == ["ns1.example.pl", "ns2.example.pl"]
    assert result["error_type"] is None


# fetch_whois: błędy jako wynik


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            WhoisDomainNotFoundError('No match for "NIEMA.COM".\nLast update...'),
            WhoisErrorType.NOT_FOUND,
        ),
        (
            WhoisDomainNotFoundError("No information available about domain name niema.pl"),
            WhoisErrorType.NOT_FOUND,
        ),
        (WhoisQuotaExceededError("quota"), WhoisErrorType.RATE_LIMITED),
        (
            WhoisDomainNotFoundError("Query limit exceeded, try again later"),
            WhoisErrorType.RATE_LIMITED,
        ),
        (TimeoutError("timed out"), WhoisErrorType.TIMEOUT),
        (socket.gaierror(-2, "Name or service not known"), WhoisErrorType.DNS),
        (ConnectionRefusedError(111, "Connection refused"), WhoisErrorType.CONNECTION_REFUSED),
        (ValueError("coś innego"), WhoisErrorType.OTHER),
    ],
)
def test_errors_are_returned_not_raised(monkeypatch, error, expected) -> None:
    fake_whois(monkeypatch, error=error)
    result = fetch_whois("example.com")
    assert not result.ok
    assert result.error_type == expected
    assert result.error_message
    assert result.registrar is None and result.name_servers == ()


def test_error_message_is_first_line_only(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_whois(monkeypatch, error=WhoisDomainNotFoundError('No match for "X.COM".\n' + "x" * 5000))
    assert fetch_whois("x.com").error_message == 'No match for "X.COM".'


def test_empty_answer_with_limit_text_is_rate_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_whois(
        monkeypatch, SimpleNamespace(**vars(entry()), text="Request limit exceeded for 1.2.3.4")
    )
    result = fetch_whois("example.pl")
    assert not result.ok
    assert result.error_type == WhoisErrorType.RATE_LIMITED


def test_empty_answer_without_data_is_not_found(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_whois(monkeypatch, SimpleNamespace(**vars(entry()), text=""))
    assert fetch_whois("example.pl").error_type == WhoisErrorType.NOT_FOUND


# whois_hash


def test_hash_ignores_ns_order_and_case() -> None:
    a = data(name_servers=("ns1.example.pl", "ns2.example.pl"))
    b = data(name_servers=("NS2.EXAMPLE.PL.", "Ns1.Example.Pl"))
    assert whois_hash(a) == whois_hash(b)


def test_hash_ignores_registrar_case_whitespace_and_fetch_time() -> None:
    a = data(registrar="MarkMonitor Inc.")
    b = data(registrar="  MARKMONITOR   inc. ", fetched_at=FETCHED + timedelta(days=3))
    assert whois_hash(a) == whois_hash(b)


def test_hash_same_moment_in_other_timezone() -> None:
    a = data(expiration_date=datetime(2027, 5, 10, 2, 0, tzinfo=timezone(timedelta(hours=2))))
    b = data(expiration_date=datetime(2027, 5, 10, 0, 0, tzinfo=UTC))
    assert whois_hash(a) == whois_hash(b)


@pytest.mark.parametrize(
    "change",
    [
        {"registrar": "Inny Rejestrator"},
        {"creation_date": datetime(2001, 5, 11, tzinfo=UTC)},
        {"expiration_date": datetime(2028, 5, 10, tzinfo=UTC)},
        {"name_servers": ("ns1.atakujacy.example", "ns2.example.pl")},
        {"name_servers": ("ns1.example.pl",)},
    ],
)
def test_hash_changes_with_relevant_field(change) -> None:
    assert whois_hash(data()) != whois_hash(data(**change))


def test_hash_is_sha256_hex() -> None:
    value = whois_hash(data())
    assert len(value) == 64 and int(value, 16) >= 0


def test_hash_requires_successful_lookup() -> None:
    failed = WhoisData(
        "example.pl", ok=False, fetched_at=FETCHED, error_type=WhoisErrorType.TIMEOUT
    )
    with pytest.raises(ValueError):
        whois_hash(failed)


# diff_whois


def test_diff_empty_for_equivalent_records() -> None:
    old = data()
    new = replace(old, registrar=" nask ", name_servers=("NS2.EXAMPLE.PL", "ns1.example.pl."))
    assert diff_whois(old, new) == []


def test_diff_lists_changes_as_old_to_new() -> None:
    old = data()
    new = data(
        registrar="Inny Rejestrator",
        expiration_date=datetime(2028, 5, 10, tzinfo=UTC),
        name_servers=("ns1.atakujacy.example",),
    )
    assert diff_whois(old, new) == [
        "rejestrator: NASK → Inny Rejestrator",
        "data wygaśnięcia: 2027-05-10 00:00 UTC → 2028-05-10 00:00 UTC",
        "serwery NS: ns1.example.pl, ns2.example.pl → ns1.atakujacy.example",
    ]


def test_diff_shows_missing_value() -> None:
    assert diff_whois(data(registrar=None), data()) == ["rejestrator: brak → NASK"]


def test_diff_and_hash_agree() -> None:
    old, new = data(), data(name_servers=("ns3.example.pl",))
    assert (whois_hash(old) != whois_hash(new)) == bool(diff_whois(old, new))
