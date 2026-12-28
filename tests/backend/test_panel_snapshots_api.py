"""Testy endpointów panelu wersji końcowej: migawki, zmiany, certyfikaty, zrzuty."""

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from app.core.config import settings as app_settings
from app.core.database import SessionLocal
from app.main import app
from app.models.check_schedule import CheckSchedule
from app.models.snapshot import Snapshot
from app.models.target import Target
from fastapi.testclient import TestClient

client = TestClient(app)

SAMPLE_WEBP = b"RIFF\x18\x00\x00\x00WEBPVP8 \x0c\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"


@pytest.fixture(autouse=True)
def clean_db() -> Iterator[None]:
    yield
    with SessionLocal() as db:
        db.query(Snapshot).delete()
        db.query(CheckSchedule).delete()
        db.query(Target).delete()
        db.commit()


def _create_target(
    name: str = "Example",
    url: str = "https://example.com",
    is_active: bool = True,
) -> str:
    res = client.post(
        "/api/v1/targets/",
        json={"name": name, "url": url, "protocol": "https", "is_active": is_active},
    )
    assert res.status_code == 201
    return res.json()["id"]


def test_target_checks_field_in_post_get_patch() -> None:
    res = client.post(
        "/api/v1/targets/",
        json={
            "name": "Custom Checks",
            "url": "https://example.com",
            "protocol": "https",
            "checks": ["ssl", "dns"],
        },
    )
    assert res.status_code == 201
    body = res.json()
    assert body["checks"] == ["ssl", "dns"]
    target_id = body["id"]

    get_res = client.get(f"/api/v1/targets/{target_id}")
    assert get_res.status_code == 200
    assert get_res.json()["checks"] == ["ssl", "dns"]

    patch_res = client.patch(f"/api/v1/targets/{target_id}", json={"checks": ["headers"]})
    assert patch_res.status_code == 200
    assert patch_res.json()["checks"] == ["headers"]


def test_get_target_snapshots_filters_and_404_and_naive_since_422() -> None:
    assert client.get(f"/api/v1/targets/{uuid4()}/snapshots").status_code == 404

    target_id = _create_target()
    t1 = datetime(2026, 11, 5, 10, 0, 0, tzinfo=UTC)
    t2 = datetime(2026, 11, 5, 11, 0, 0, tzinfo=UTC)
    t3 = datetime(2026, 11, 5, 12, 0, 0, tzinfo=UTC)

    with SessionLocal() as db:
        db.add_all(
            [
                Snapshot(
                    id=uuid4(),
                    target_id=target_id,
                    kind="dns",
                    captured_at=t1,
                    ok=True,
                    hash="1" * 64,
                    data={"domain": "example.com", "records": {}},
                    changed=False,
                    changes=[],
                ),
                Snapshot(
                    id=uuid4(),
                    target_id=target_id,
                    kind="dns",
                    captured_at=t2,
                    ok=True,
                    hash="2" * 64,
                    data={"domain": "example.com", "records": {}},
                    changed=True,
                    changes=["A: 1.1.1.1 → 2.2.2.2"],
                ),
                Snapshot(
                    id=uuid4(),
                    target_id=target_id,
                    kind="headers",
                    captured_at=t3,
                    ok=True,
                    hash="3" * 64,
                    data={"status_code": 200, "headers": {}, "missing": []},
                    changed=True,
                    changes=["server: nginx → cloudflare"],
                ),
            ]
        )
        db.commit()

    # Bez filtrów: najnowsze pierwsze
    all_res = client.get(f"/api/v1/targets/{target_id}/snapshots")
    assert all_res.status_code == 200
    items = all_res.json()
    assert len(items) == 3
    assert [i["kind"] for i in items] == ["headers", "dns", "dns"]
    assert all(i["captured_at"].endswith("Z") for i in items)
    assert set(items[0]) == {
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

    # Filtr kind + changed=true
    dns_changed = client.get(f"/api/v1/targets/{target_id}/snapshots?kind=dns&changed=true")
    assert dns_changed.status_code == 200
    assert len(dns_changed.json()) == 1
    assert dns_changed.json()[0]["changes"] == ["A: 1.1.1.1 → 2.2.2.2"]

    # Filtr since ze strefą
    since_res = client.get(
        f"/api/v1/targets/{target_id}/snapshots",
        params={"since": "2026-11-05T11:00:00Z"},
    )
    assert since_res.status_code == 200
    assert len(since_res.json()) == 2

    # since bez strefy czasowej daje 422
    naive_res = client.get(
        f"/api/v1/targets/{target_id}/snapshots",
        params={"since": "2026-11-05T11:00:00"},
    )
    assert naive_res.status_code == 422


def test_get_changes_returns_only_changed_with_target_name_and_filters() -> None:
    t_a = _create_target(name="Alpha", url="https://alpha.example.com")
    t_b = _create_target(name="Beta", url="https://beta.example.com")

    with SessionLocal() as db:
        db.add_all(
            [
                Snapshot(
                    id=uuid4(),
                    target_id=t_a,
                    kind="dns",
                    captured_at=datetime(2026, 11, 5, 10, 0, 0, tzinfo=UTC),
                    ok=True,
                    hash="a" * 64,
                    data={},
                    changed=False,
                    changes=[],
                ),
                Snapshot(
                    id=uuid4(),
                    target_id=t_a,
                    kind="dns",
                    captured_at=datetime(2026, 11, 5, 11, 0, 0, tzinfo=UTC),
                    ok=True,
                    hash="b" * 64,
                    data={},
                    changed=True,
                    changes=["A: 1.1.1.1 → 1.1.1.2"],
                ),
                Snapshot(
                    id=uuid4(),
                    target_id=t_b,
                    kind="whois",
                    captured_at=datetime(2026, 11, 5, 12, 0, 0, tzinfo=UTC),
                    ok=True,
                    hash="c" * 64,
                    data={},
                    changed=True,
                    changes=["registrar: A → B"],
                ),
            ]
        )
        db.commit()

    res = client.get("/api/v1/changes")
    assert res.status_code == 200
    data = res.json()
    assert len(data) == 2
    assert [row["target_name"] for row in data] == ["Beta", "Alpha"]

    # Filtrowanie po target_id i kind
    filtered = client.get(f"/api/v1/changes?target_id={t_a}&kind=dns")
    assert filtered.status_code == 200
    assert len(filtered.json()) == 1
    assert filtered.json()[0]["target_name"] == "Alpha"

    # since bez strefy daje 422
    assert client.get("/api/v1/changes", params={"since": "2026-11-05T10:00:00"}).status_code == 422


def test_get_certificates_returns_latest_active_sorted_by_not_after() -> None:
    soon_id = _create_target(name="Soon", url="https://soon.example.com", is_active=True)
    later_id = _create_target(name="Later", url="https://later.example.com", is_active=True)
    inactive_id = _create_target(
        name="Inactive", url="https://inactive.example.com", is_active=False
    )

    now = datetime.now(UTC)
    soon_exp = (now + timedelta(days=5, hours=2)).replace(microsecond=0)
    later_exp = (now + timedelta(days=40, hours=2)).replace(microsecond=0)
    old_exp = (now + timedelta(days=1)).replace(microsecond=0)

    with SessionLocal() as db:
        db.add_all(
            [
                # Starsza migawka dla soon_id (powinna zostać zastąpiona nowszą)
                Snapshot(
                    id=uuid4(),
                    target_id=soon_id,
                    kind="ssl",
                    captured_at=now - timedelta(hours=12),
                    ok=True,
                    hash="1" * 64,
                    data={
                        "issuer": "Old CA",
                        "subject": "CN=soon.example.com",
                        "serial": "01",
                        "not_before": "2026-01-01T00:00:00Z",
                        "not_after": old_exp.isoformat().replace("+00:00", "Z"),
                        "san": ["soon.example.com"],
                        "trusted": True,
                        "verify_error": None,
                    },
                    changed=False,
                    changes=[],
                ),
                # Najnowsza udana migawka dla soon_id
                Snapshot(
                    id=uuid4(),
                    target_id=soon_id,
                    kind="ssl",
                    captured_at=now - timedelta(hours=1),
                    ok=True,
                    hash="2" * 64,
                    data={
                        "issuer": "CN=R11, O=Let's Encrypt, C=US",
                        "subject": "CN=soon.example.com",
                        "serial": "02",
                        "not_before": "2026-09-01T00:00:00Z",
                        "not_after": soon_exp.isoformat().replace("+00:00", "Z"),
                        "san": ["soon.example.com"],
                        "trusted": True,
                        "verify_error": None,
                    },
                    changed=True,
                    changes=[],
                ),
                # Nieudana najnowsza migawka nie zasłania ostatniej udanej
                Snapshot(
                    id=uuid4(),
                    target_id=soon_id,
                    kind="ssl",
                    captured_at=now - timedelta(minutes=10),
                    ok=False,
                    error_type="timeout",
                    error_message="Timeout",
                    hash=None,
                    data=None,
                    changed=False,
                    changes=[],
                ),
                # Najnowsza udana migawka dla later_id
                Snapshot(
                    id=uuid4(),
                    target_id=later_id,
                    kind="ssl",
                    captured_at=now - timedelta(hours=2),
                    ok=True,
                    hash="3" * 64,
                    data={
                        "issuer": "DigiCert",
                        "subject": "CN=later.example.com",
                        "serial": "03",
                        "not_before": "2026-09-01T00:00:00Z",
                        "not_after": later_exp.isoformat().replace("+00:00", "Z"),
                        "san": ["later.example.com"],
                        "trusted": True,
                        "verify_error": None,
                    },
                    changed=False,
                    changes=[],
                ),
                # Migawka nieaktywnego celu (nie powinna trafić na listę)
                Snapshot(
                    id=uuid4(),
                    target_id=inactive_id,
                    kind="ssl",
                    captured_at=now - timedelta(hours=1),
                    ok=True,
                    hash="4" * 64,
                    data={
                        "issuer": "Inactive CA",
                        "subject": "CN=inactive.example.com",
                        "serial": "04",
                        "not_before": "2026-09-01T00:00:00Z",
                        "not_after": old_exp.isoformat().replace("+00:00", "Z"),
                        "san": ["inactive.example.com"],
                        "trusted": False,
                        "verify_error": "expired",
                    },
                    changed=False,
                    changes=[],
                ),
            ]
        )
        db.commit()

    res = client.get("/api/v1/certificates")
    assert res.status_code == 200
    certs = res.json()
    assert len(certs) == 2
    assert [c["target_name"] for c in certs] == ["Soon", "Later"]
    assert certs[0]["days_left"] == 5
    assert certs[1]["days_left"] == 40
    # Najnowsza udana migawka celu, a nie starsza ani nowsza nieudana.
    assert certs[0]["issuer"] == "CN=R11, O=Let's Encrypt, C=US"
    # Czas w odpowiedzi API jest w UTC z sufiksem Z (docs/api.md, „Zasady wspólne”).
    assert certs[0]["captured_at"].endswith("Z")
    assert certs[0]["not_after"].endswith("Z")
    assert set(certs[0]) == {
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


def test_get_screenshot_and_diff_webp_and_404(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    monkeypatch.setattr(app_settings, "SCREENSHOTS_DIR", str(tmp_path))

    missing_id = uuid4()
    assert client.get(f"/api/v1/screenshots/{missing_id}.webp").status_code == 404
    assert client.get(f"/api/v1/screenshots/{missing_id}/diff.webp").status_code == 404

    target_id = _create_target()
    shot_id = uuid4()
    img_path = tmp_path / f"{shot_id}.webp"
    diff_path = tmp_path / f"{shot_id}_diff.webp"
    img_path.write_bytes(SAMPLE_WEBP)
    diff_path.write_bytes(SAMPLE_WEBP)

    with SessionLocal() as db:
        db.add(
            Snapshot(
                id=shot_id,
                target_id=target_id,
                kind="screenshot",
                captured_at=datetime.now(UTC),
                ok=True,
                hash="f" * 64,
                data={
                    "width": 1280,
                    "height": 800,
                    "diff_percent": 10.0,
                    "image_url": "/x",
                    "diff_url": "/y",
                },
                changed=True,
                changes=["różnica obrazu: 10,0 %"],
                file_path=str(img_path),
                diff_path=str(diff_path),
            )
        )
        db.commit()

    res_img = client.get(f"/api/v1/screenshots/{shot_id}.webp")
    assert res_img.status_code == 200
    assert res_img.headers["content-type"] == "image/webp"
    assert res_img.content == SAMPLE_WEBP

    res_diff = client.get(f"/api/v1/screenshots/{shot_id}/diff.webp")
    assert res_diff.status_code == 200
    assert res_diff.headers["content-type"] == "image/webp"
    assert res_diff.content == SAMPLE_WEBP
