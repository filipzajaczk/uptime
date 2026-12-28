"""Testy modeli wersji końcowej: Snapshot, CheckSchedule, Settings oraz synchronizacja checks."""

from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from app.core.database import SessionLocal
from app.main import app
from app.models.check_schedule import CheckSchedule
from app.models.settings import Settings
from app.models.snapshot import Snapshot
from app.models.target import Target
from fastapi.testclient import TestClient

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean_db() -> Iterator[None]:
    yield
    with SessionLocal() as db:
        db.query(Snapshot).delete()
        db.query(CheckSchedule).delete()
        db.query(Target).delete()
        db.commit()


def test_target_creation_creates_check_schedules() -> None:
    res = client.post(
        "/api/v1/targets/",
        json={
            "name": "Target HTTPS",
            "url": "https://example.com",
            "protocol": "https",
        },
    )
    assert res.status_code == 201
    target_id = res.json()["id"]
    checks = res.json()["checks"]
    assert set(checks) == {"ssl", "headers", "content", "dns", "whois", "screenshot"}

    with SessionLocal() as db:
        schedules = db.query(CheckSchedule).filter(CheckSchedule.target_id == target_id).all()
        assert len(schedules) == len(checks)
        assert {s.kind for s in schedules} == set(checks)


def test_target_update_syncs_check_schedules() -> None:
    res = client.post(
        "/api/v1/targets/",
        json={
            "name": "Target IP",
            "url": "https://192.168.1.10",
            "protocol": "https",
        },
    )
    assert res.status_code == 201
    target_id = res.json()["id"]

    # Domyślnie dla adresu IP brak dns i whois
    assert set(res.json()["checks"]) == {"ssl", "headers", "content", "screenshot"}

    # Aktualizacja checks: wyłączamy ssl i screenshot, zostawiamy tylko headers i content
    res_patch = client.patch(
        f"/api/v1/targets/{target_id}",
        json={"checks": ["headers", "content"]},
    )
    assert res_patch.status_code == 200
    assert res_patch.json()["checks"] == ["headers", "content"]

    with SessionLocal() as db:
        schedules = db.query(CheckSchedule).filter(CheckSchedule.target_id == target_id).all()
        assert len(schedules) == 2
        assert {s.kind for s in schedules} == {"headers", "content"}


def test_patch_without_checks_does_not_touch_schedules() -> None:
    res = client.post(
        "/api/v1/targets/",
        json={"name": "Cel", "url": "https://example.com", "checks": ["ssl", "content"]},
    )
    target_id = res.json()["id"]
    with SessionLocal() as db:
        before = {
            (s.kind, s.next_at)
            for s in db.query(CheckSchedule).filter(CheckSchedule.target_id == target_id)
        }
    assert client.patch(f"/api/v1/targets/{target_id}", json={"name": "Nowa"}).status_code == 200
    with SessionLocal() as db:
        after = {
            (s.kind, s.next_at)
            for s in db.query(CheckSchedule).filter(CheckSchedule.target_id == target_id)
        }
    assert after == before


def test_snapshot_model_constraints() -> None:
    with SessionLocal() as db:
        target = Target(
            id=uuid4(),
            name="Target Snapshot",
            url="https://example.com",
            protocol="https",
            check_interval_seconds=60,
            checks=["dns"],
        )
        db.add(target)
        db.commit()

        now = datetime.now(UTC)
        snap = Snapshot(
            target_id=target.id,
            kind="dns",
            captured_at=now,
            ok=True,
            hash="abcdef123456",
            data={"records": {"A": ["1.2.3.4"]}},
            changed=False,
            changes=[],
        )
        db.add(snap)
        db.commit()

        saved = db.get(Snapshot, snap.id)
        assert saved is not None
        assert saved.kind == "dns"
        assert saved.target_id == target.id


def test_settings_default_values() -> None:
    with SessionLocal() as db:
        settings = db.query(Settings).first()
        if not settings:
            settings = Settings(id=1)
            db.add(settings)
            db.commit()

        assert settings.check_budget_per_minute == 60
        assert settings.optimizer_enabled is False
        assert settings.screenshot_diff_threshold == 5.0
        assert settings.cert_warning_days == 14
        assert "ssl" in settings.check_intervals
