"""Testy API workera dla kontroli okresowych, migawek i zrzutów ekranu."""

import json
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from app.core.config import settings as app_settings
from app.core.database import SessionLocal
from app.main import app
from app.models.check_schedule import CheckSchedule
from app.models.settings import Settings
from app.models.snapshot import Snapshot
from app.models.target import Target
from fastapi.testclient import TestClient

client = TestClient(app)

AUTH_HEADERS = {"Authorization": f"Bearer {app_settings.WORKER_TOKEN}"}
CONTRACT_DIR = Path(__file__).resolve().parents[1] / "contract"

# Minimalny poprawny nagłówek pliku WebP (12 bajtów RIFF + WEBP)
SAMPLE_WEBP = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"


@pytest.fixture(autouse=True)
def clean_db() -> Iterator[None]:
    yield
    with SessionLocal() as db:
        db.query(Snapshot).delete()
        db.query(CheckSchedule).delete()
        db.query(Target).delete()
        db.query(Settings).delete()
        db.commit()


def _create_target(
    name: str = "Example",
    url: str = "https://example.com",
    protocol: str = "https",
    checks: list[str] | None = None,
    is_active: bool = True,
) -> str:
    payload: dict = {"name": name, "url": url, "protocol": protocol, "is_active": is_active}
    if checks is not None:
        payload["checks"] = checks
    res = client.post("/api/v1/targets/", json=payload)
    assert res.status_code == 201
    return res.json()["id"]


def test_checks_and_snapshots_require_worker_token() -> None:
    assert client.get("/api/v1/worker/checks?kinds=dns").status_code == 401
    assert client.post("/api/v1/worker/snapshots", json={}).status_code == 401
    assert client.post("/api/v1/worker/screenshots").status_code == 401


def test_get_worker_checks_validation() -> None:
    assert client.get("/api/v1/worker/checks", headers=AUTH_HEADERS).status_code == 422
    assert client.get("/api/v1/worker/checks?kinds=", headers=AUTH_HEADERS).status_code == 422
    assert client.get("/api/v1/worker/checks?kinds=banan", headers=AUTH_HEADERS).status_code == 422
    assert (
        client.get("/api/v1/worker/checks?kinds=dns&limit=0", headers=AUTH_HEADERS).status_code
        == 422
    )
    assert (
        client.get("/api/v1/worker/checks?kinds=dns&limit=101", headers=AUTH_HEADERS).status_code
        == 422
    )


def test_get_worker_checks_claims_filters_and_screenshot_previous_id() -> None:
    active_id = _create_target(
        name="Active",
        url="https://example.com:8443/path",
        checks=["dns", "screenshot"],
        is_active=True,
    )
    _create_target(
        name="Inactive",
        url="https://inactive.example.com",
        checks=["dns"],
        is_active=False,
    )

    # Dodajemy poprzedni udany zrzut ekranu, żeby sprawdzić previous_screenshot_id
    prev_shot_id = uuid4()
    with SessionLocal() as db:
        db.add(
            Snapshot(
                id=prev_shot_id,
                target_id=active_id,
                kind="screenshot",
                captured_at=datetime.now(UTC) - timedelta(hours=2),
                ok=True,
                hash="a" * 64,
                data={
                    "width": 1280,
                    "height": 800,
                    "diff_percent": None,
                    "image_url": "/x",
                    "diff_url": None,
                },
                changed=False,
                changes=[],
            )
        )
        db.commit()

    res = client.get(
        "/api/v1/worker/checks?kinds=dns,whois,screenshot&limit=10",
        headers=AUTH_HEADERS,
    )
    assert res.status_code == 200
    jobs = res.json()
    assert len(jobs) == 2

    by_kind = {job["kind"]: job for job in jobs}
    assert set(by_kind) == {"dns", "screenshot"}

    assert by_kind["dns"]["target_id"] == active_id
    assert by_kind["dns"]["host"] == "example.com"
    assert by_kind["dns"]["previous_screenshot_id"] is None
    assert by_kind["dns"]["claimed_until"].endswith("Z")

    assert by_kind["screenshot"]["target_id"] == active_id
    assert by_kind["screenshot"]["previous_screenshot_id"] == str(prev_shot_id)

    # Drugie pobranie od razu zwraca pustą listę (zadania są zarezerwowane)
    res_again = client.get(
        "/api/v1/worker/checks?kinds=dns,whois,screenshot",
        headers=AUTH_HEADERS,
    )
    assert res_again.status_code == 200
    assert res_again.json() == []


def test_first_snapshot_not_changed_second_with_diff_hash_is_changed_and_alerts() -> None:
    target_id = _create_target(checks=["dns"])
    contract_req = json.loads(
        (CONTRACT_DIR / "worker_snapshot_request.json").read_text(encoding="utf-8")
    )

    t1 = datetime(2026, 11, 5, 11, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 5, 12, 0, 3, tzinfo=UTC)

    first_payload = {
        **contract_req,
        "target_id": target_id,
        "captured_at": t1.isoformat(),
        "hash": "0" * 64,
        "data": {
            "domain": "example.com",
            "records": {
                "A": ["93.184.215.14"],
                "AAAA": [],
                "CNAME": [],
                "MX": ["10 mail.example.com"],
                "NS": ["a.iana-servers.net", "b.iana-servers.net"],
                "TXT": ["v=spf1 -all"],
            },
        },
    }
    res1 = client.post("/api/v1/worker/snapshots", json=first_payload, headers=AUTH_HEADERS)
    assert res1.status_code == 201
    body1 = res1.json()
    assert body1["changed"] is False
    assert body1["changes"] == []
    assert body1["alert"] is None
    assert body1["next_at"].endswith("Z")

    second_payload = {
        **contract_req,
        "target_id": target_id,
        "captured_at": t2.isoformat(),
    }
    res2 = client.post("/api/v1/worker/snapshots", json=second_payload, headers=AUTH_HEADERS)
    assert res2.status_code == 201
    body2 = res2.json()
    assert body2["changed"] is True
    assert body2["changes"] == [
        "NS: a.iana-servers.net, b.iana-servers.net → a.iana-servers.net, c.iana-servers.net"
    ]
    assert body2["alert"] == {
        "type": "change",
        "kind": "dns",
        "changes": body2["changes"],
    }

    # Idempotentne ponowienie zwraca 200 z identyczną odpowiedzią i alertem
    res2_retry = client.post("/api/v1/worker/snapshots", json=second_payload, headers=AUTH_HEADERS)
    assert res2_retry.status_code == 200
    assert res2_retry.json() == body2


def test_content_snapshot_diff_is_capped_at_200_lines_and_has_no_alert() -> None:
    target_id = _create_target(checks=["content"])
    t1 = datetime(2026, 11, 5, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 5, 10, 30, 0, tzinfo=UTC)

    old_text = "\n".join(f"linia {i}" for i in range(300))
    new_text = "\n".join(f"zmieniona linia {i}" for i in range(300))

    r1 = client.post(
        "/api/v1/worker/snapshots",
        headers=AUTH_HEADERS,
        json={
            "target_id": target_id,
            "kind": "content",
            "captured_at": t1.isoformat(),
            "ok": True,
            "error_type": None,
            "error_message": None,
            "hash": "1" * 64,
            "data": {
                "status_code": 200,
                "length": len(old_text),
                "text": old_text,
                "truncated": False,
            },
        },
    )
    assert r1.status_code == 201

    r2 = client.post(
        "/api/v1/worker/snapshots",
        headers=AUTH_HEADERS,
        json={
            "target_id": target_id,
            "kind": "content",
            "captured_at": t2.isoformat(),
            "ok": True,
            "error_type": None,
            "error_message": None,
            "hash": "2" * 64,
            "data": {
                "status_code": 200,
                "length": len(new_text),
                "text": new_text,
                "truncated": False,
            },
        },
    )
    assert r2.status_code == 201
    body2 = r2.json()
    assert body2["changed"] is True
    assert len(body2["changes"]) == 200
    assert body2["alert"] is None


def test_ssl_cert_expiring_alert_sent_once_per_certificate() -> None:
    target_id = _create_target(checks=["ssl"])
    not_after = "2026-11-14T23:59:59Z"
    ssl_data = {
        "issuer": "CN=R11, O=Let's Encrypt, C=US",
        "subject": "CN=example.com",
        "serial": "04a1b2c3d4e5f60718293a4b5c6d7e8f",
        "not_before": "2026-09-01T00:00:00Z",
        "not_after": not_after,
        "san": ["example.com"],
        "trusted": True,
        "verify_error": None,
    }

    t1 = datetime(2026, 11, 5, 6, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 5, 12, 0, 0, tzinfo=UTC)

    res1 = client.post(
        "/api/v1/worker/snapshots",
        headers=AUTH_HEADERS,
        json={
            "target_id": target_id,
            "kind": "ssl",
            "captured_at": t1.isoformat(),
            "ok": True,
            "error_type": None,
            "error_message": None,
            "hash": "a" * 64,
            "data": ssl_data,
        },
    )
    assert res1.status_code == 201
    assert res1.json()["alert"] == {
        "type": "cert_expiring",
        "not_after": not_after,
        "days_left": 9,
    }

    # Kolejna kontrola tego samego certyfikatu nie wysyła drugiego alertu
    res2 = client.post(
        "/api/v1/worker/snapshots",
        headers=AUTH_HEADERS,
        json={
            "target_id": target_id,
            "kind": "ssl",
            "captured_at": t2.isoformat(),
            "ok": True,
            "error_type": None,
            "error_message": None,
            "hash": "a" * 64,
            "data": ssl_data,
        },
    )
    assert res2.status_code == 201
    assert res2.json()["alert"] is None


def test_failed_periodic_check_does_not_change_target_status_or_break_diff_chain() -> None:
    target_id = _create_target(checks=["whois"])
    t1 = datetime(2026, 11, 5, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 5, 11, 0, 0, tzinfo=UTC)
    t3 = datetime(2026, 11, 5, 12, 0, 0, tzinfo=UTC)

    base_whois = {
        "domain": "example.com",
        "registrar": "IANA",
        "creation_date": "1995-08-14T04:00:00Z",
        "expiration_date": "2027-08-13T04:00:00Z",
        "name_servers": ["a.iana-servers.net"],
    }

    # 1. Udana migawka
    r1 = client.post(
        "/api/v1/worker/snapshots",
        headers=AUTH_HEADERS,
        json={
            "target_id": target_id,
            "kind": "whois",
            "captured_at": t1.isoformat(),
            "ok": True,
            "error_type": None,
            "error_message": None,
            "hash": "1" * 64,
            "data": base_whois,
        },
    )
    assert r1.status_code == 201

    # 2. Nieudana migawka
    r2 = client.post(
        "/api/v1/worker/snapshots",
        headers=AUTH_HEADERS,
        json={
            "target_id": target_id,
            "kind": "whois",
            "captured_at": t2.isoformat(),
            "ok": False,
            "error_type": "timeout",
            "error_message": "WHOIS timeout",
            "hash": None,
            "data": None,
        },
    )
    assert r2.status_code == 201
    assert r2.json()["changed"] is False
    assert r2.json()["alert"] is None

    # Status celu pozostaje niezmieniony (unknown)
    target_res = client.get(f"/api/v1/targets/{target_id}")
    assert target_res.json()["status"] == "unknown"

    # 3. Kolejna udana migawka porównuje się z #1 (nieudana #2 nie przerywa porównania)
    r3 = client.post(
        "/api/v1/worker/snapshots",
        headers=AUTH_HEADERS,
        json={
            "target_id": target_id,
            "kind": "whois",
            "captured_at": t3.isoformat(),
            "ok": True,
            "error_type": None,
            "error_message": None,
            "hash": "2" * 64,
            "data": {**base_whois, "registrar": "New Registrar"},
        },
    )
    assert r3.status_code == 201
    assert r3.json()["changed"] is True
    assert r3.json()["changes"] == ["registrar: IANA → New Registrar"]


def test_post_worker_screenshots_saves_webp_and_detects_threshold(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(app_settings, "SCREENSHOTS_DIR", str(tmp_path))
    target_id = _create_target(checks=["screenshot"])

    meta = {
        "target_id": target_id,
        "captured_at": "2026-11-05T12:00:03+00:00",
        "ok": True,
        "error_type": None,
        "error_message": None,
        "hash": "1b4f0e9851971998e732078544c96b36c3d01cedf7caa332359d6f1d83567014",
        "width": 1280,
        "height": 800,
        "previous_screenshot_id": None,
        "diff_percent": 12.4,
    }

    res = client.post(
        "/api/v1/worker/screenshots",
        headers=AUTH_HEADERS,
        data={"meta": json.dumps(meta)},
        files={
            "image": ("shot.webp", SAMPLE_WEBP, "image/webp"),
            "diff": ("diff.webp", SAMPLE_WEBP, "image/webp"),
        },
    )
    assert res.status_code == 201
    body = res.json()
    assert body["kind"] == "screenshot"
    assert body["changed"] is True
    assert body["changes"] == ["różnica obrazu: 12,4 %"]
    assert body["alert"] is None

    snap_id = body["id"]
    assert (tmp_path / f"{snap_id}.webp").read_bytes() == SAMPLE_WEBP
    assert (tmp_path / f"{snap_id}_diff.webp").read_bytes() == SAMPLE_WEBP
