"""Spójność przykładów umowy API (docs/api.md, „Kontrole okresowe i migawki”).

Testy backendu i workera czytają te same pliki. Tu sprawdzamy, że przykłady są zgodne ze sobą
i z regułami z docs/api.md, zanim powstanie kod po obu stronach.
"""

import hashlib
import json
from datetime import datetime
from pathlib import Path

import pytest

CONTRACT = Path(__file__).parent
KINDS = ["ssl", "headers", "content", "dns", "whois", "screenshot"]
DATA_FIELDS = {
    "ssl": {
        "issuer",
        "subject",
        "serial",
        "not_before",
        "not_after",
        "san",
        "trusted",
        "verify_error",
    },
    "headers": {"status_code", "headers", "missing"},
    "content": {"status_code", "length", "text", "truncated"},
    "dns": {"domain", "records"},
    "whois": {"domain", "registrar", "creation_date", "expiration_date", "name_servers"},
    "screenshot": {"width", "height", "diff_percent", "image_url", "diff_url"},
}
HASHED_FIELDS = {
    "ssl": ["issuer", "subject", "serial", "not_after", "san"],
    "headers": ["headers"],
    "content": ["text"],
    "dns": ["records"],
}
SECURITY_HEADERS = {
    "strict-transport-security",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
    "server",
}
DNS_TYPES = {"A", "AAAA", "CNAME", "MX", "NS", "TXT"}
SNAPSHOT_FIELDS = {
    "id",
    "target_id",
    "kind",
    "captured_at",
    "ok",
    "error_type",
    "error_message",
    "hash",
    "data",
    "changed",
    "changes",
}


def load(name: str):
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


def snapshot_hash(kind: str, data: dict) -> str:
    """Reguła z docs/api.md, „Hash i wykrywanie zmian”."""
    fields = {key: data[key] for key in HASHED_FIELDS[kind]}
    raw = json.dumps(fields, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def assert_utc_z(value: str) -> None:
    # Odpowiedzi API są w UTC i kończą się na Z (docs/api.md, „Zasady wspólne”).
    assert value.endswith("Z"), value
    datetime.fromisoformat(value)


def assert_aware(value: str) -> None:
    parsed = datetime.fromisoformat(value)
    assert parsed.tzinfo is not None, value


@pytest.mark.parametrize("path", sorted(CONTRACT.glob("*.json")), ids=lambda p: p.name)
def test_every_example_is_valid_json(path: Path) -> None:
    json.loads(path.read_text(encoding="utf-8"))


def test_data_examples_cover_every_kind_with_contract_fields() -> None:
    data = load("snapshot_data_examples.json")
    assert list(data) == KINDS
    for kind, fields in DATA_FIELDS.items():
        assert set(data[kind]) == fields, kind


def test_headers_and_dns_examples_follow_the_rules() -> None:
    data = load("snapshot_data_examples.json")
    headers = data["headers"]
    assert set(headers["headers"]) == SECURITY_HEADERS
    assert headers["missing"] == sorted(k for k, v in headers["headers"].items() if v is None)
    records = data["dns"]["records"]
    assert set(records) == DNS_TYPES
    for values in records.values():
        assert values == sorted(values)
        assert not any(value.endswith(".") for value in values)


def test_snapshot_request_matches_data_example_and_hash_rule() -> None:
    request = load("worker_snapshot_request.json")
    assert request["data"] == load("snapshot_data_examples.json")[request["kind"]]
    assert request["hash"] == snapshot_hash(request["kind"], request["data"])
    assert_aware(request["captured_at"])


def test_hash_ignores_fields_outside_the_hash() -> None:
    ssl = load("snapshot_data_examples.json")["ssl"]
    assert snapshot_hash("ssl", ssl) == snapshot_hash("ssl", {**ssl, "trusted": False})
    assert snapshot_hash("ssl", ssl) != snapshot_hash(
        "ssl", {**ssl, "not_after": "2027-01-01T00:00:00Z"}
    )


def test_snapshot_response_and_alert() -> None:
    response = load("worker_snapshot_response.json")
    assert set(response) == {"id", "target_id", "kind", "changed", "changes", "next_at", "alert"}
    assert response["alert"] == {"type": "change", "kind": "dns", "changes": response["changes"]}
    assert_utc_z(response["next_at"])
    cert = load("worker_snapshot_cert_alert.json")
    assert set(cert) == {"type", "not_after", "days_left"} and cert["type"] == "cert_expiring"


def test_worker_checks_jobs() -> None:
    for job in load("worker_checks_response.json"):
        assert set(job) == {
            "target_id",
            "kind",
            "url",
            "host",
            "claimed_until",
            "previous_screenshot_id",
        }
        assert job["kind"] in KINDS
        assert_utc_z(job["claimed_until"])
        if job["kind"] != "screenshot":
            assert job["previous_screenshot_id"] is None


def test_screenshot_meta() -> None:
    meta = load("worker_screenshot_meta.json")
    assert set(meta) == {
        "target_id",
        "captured_at",
        "ok",
        "error_type",
        "error_message",
        "hash",
        "width",
        "height",
        "previous_screenshot_id",
        "diff_percent",
    }
    assert 0 <= meta["diff_percent"] <= 100
    assert len(meta["hash"]) == 64


def test_panel_snapshot_lists() -> None:
    for item in load("target_snapshots_response.json"):
        assert set(item) == SNAPSHOT_FIELDS
        assert_utc_z(item["captured_at"])
    for item in load("changes_response.json"):
        assert set(item) == SNAPSHOT_FIELDS | {"target_name"}
        assert item["changed"] is True


def test_certificates() -> None:
    items = load("certificates_response.json")
    assert items == sorted(items, key=lambda item: item["not_after"])
    for item in items:
        assert set(item) == {
            "target_id",
            "target_name",
            "snapshot_id",
            "captured_at",
            "issuer",
            "subject",
            "not_after",
            "days_left",
            "trusted",
        }
        assert_utc_z(item["not_after"])


def test_settings_defaults() -> None:
    settings = load("settings_response.json")
    assert list(settings["check_intervals"]) == KINDS
    assert all(300 <= value <= 604_800 for value in settings["check_intervals"].values())
    assert 1 <= settings["check_budget_per_minute"] <= 10_000
    assert 0 <= settings["screenshot_diff_threshold"] <= 100
    assert 1 <= settings["cert_warning_days"] <= 90


def test_optimizer_run_is_consistent() -> None:
    run = load("optimizer_run_response.json")
    assert run["method"] in ("solver", "heuristic")
    assignments = run["assignments"]
    # Przykład liczbowy z założeń: wagi 5 i 1, interwały 15 s i 60 s, budżet 5/min.
    assert run["objective"] == sum(a["weight"] * a["interval_seconds"] for a in assignments)
    assert run["budget_used"] == sum(60 / a["interval_seconds"] for a in assignments)
    assert run["budget_used"] <= run["budget_per_minute"]
    for assignment in assignments:
        assert set(assignment) == {
            "target_id",
            "target_name",
            "weight",
            "interval_seconds",
            "previous_interval_seconds",
        }
