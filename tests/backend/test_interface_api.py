import uuid
from datetime import UTC, datetime, timedelta

import pytest
from app.core.database import SessionLocal
from app.main import app
from app.models.check_result import CheckResult
from app.models.incident import Incident
from app.models.target import Target
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session


@pytest.fixture
def client():
    return TestClient(app)


@pytest.fixture
def db():
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def sample_target(db: Session):
    target = Target(
        id=uuid.UUID("11111111-1111-1111-1111-111111111111"),
        name="Production Service",
        url="https://prod.example.com",
        protocol="https",
        check_interval_seconds=60,
        is_active=True,
    )
    db.merge(target)
    db.commit()
    return target


def test_get_incidents_empty_and_no_auth_required(client: TestClient):
    # Dostęp bez nagłówka Authorization
    res = client.get("/api/v1/incidents")
    assert res.status_code == 200
    assert isinstance(res.json(), list)


def test_get_incidents_filtering_and_sorting(
    client: TestClient, sample_target: Target, db: Session
):
    now = datetime.now(UTC)

    # Inny cel
    target2 = Target(
        id=uuid.UUID("22222222-2222-2222-2222-222222222222"),
        name="Staging Service",
        url="https://staging.example.com",
        protocol="https",
    )
    db.merge(target2)

    # 1. Zakończona awaria dawniej
    inc1 = Incident(
        id=uuid.uuid4(),
        target_id=sample_target.id,
        error_type="http_5xx",
        cause="HTTP 500",
        started_at=now - timedelta(hours=3),
        resolved_at=now - timedelta(hours=2),
        downtime_seconds=3600,
    )
    # 2. Trwająca awaria nowsza (target1)
    inc2 = Incident(
        id=uuid.uuid4(),
        target_id=sample_target.id,
        error_type="timeout",
        cause="Connection timeout",
        started_at=now - timedelta(hours=1),
        resolved_at=None,
        downtime_seconds=None,
    )
    # 3. Trwająca awaria (target2)
    inc3 = Incident(
        id=uuid.uuid4(),
        target_id=target2.id,
        error_type="connection_refused",
        cause="Port closed",
        started_at=now - timedelta(minutes=10),
        resolved_at=None,
        downtime_seconds=None,
    )
    db.add_all([inc1, inc2, inc3])
    db.commit()

    # Sortowanie: najnowsze pierwsze
    res = client.get("/api/v1/incidents")
    assert res.status_code == 200
    items = res.json()
    assert len(items) >= 3
    assert items[0]["started_at"] >= items[1]["started_at"]

    # Sprawdzenie obecności target_name i pól trwającej awarii
    open_inc = next(i for i in items if i["id"] == str(inc2.id))
    assert open_inc["target_name"] == "Production Service"
    assert open_inc["resolved_at"] is None
    assert open_inc["downtime_seconds"] is None

    # Filtr open=true (tylko trwające)
    res_open = client.get("/api/v1/incidents?open=true")
    assert res_open.status_code == 200
    for inc in res_open.json():
        assert inc["resolved_at"] is None
        assert inc["downtime_seconds"] is None

    # Filtr target_id
    res_target = client.get(f"/api/v1/incidents?target_id={sample_target.id}")
    assert res_target.status_code == 200
    assert all(i["target_id"] == str(sample_target.id) for i in res_target.json())

    # Filtr since z poprawną strefą (params przekazuje poprawnie URL-encoded string)
    since_ts = (now - timedelta(hours=2)).isoformat()
    res_since = client.get("/api/v1/incidents", params={"since": since_ts})
    assert res_since.status_code == 200
    since_ids = {i["id"] for i in res_since.json()}
    assert {str(inc2.id), str(inc3.id)} <= since_ids
    assert str(inc1.id) not in since_ids

    # Filtr since bez strefy czasowej -> 422
    res_naive = client.get("/api/v1/incidents", params={"since": "2026-11-05T12:00:00"})
    assert res_naive.status_code == 422
    assert res_naive.json()["detail"][0]["loc"] == ["query", "since"]


def test_target_results_since_requires_timezone(client: TestClient, sample_target: Target):
    url = f"/api/v1/targets/{sample_target.id}/results"
    assert client.get(url, params={"since": "2026-11-05T12:00:00"}).status_code == 422
    assert client.get(url, params={"since": "2026-11-05T12:00:00Z"}).status_code == 200


def test_get_incidents_pagination_validation(client: TestClient):
    # limit poza 1-1000 -> 422
    assert client.get("/api/v1/incidents?limit=0").status_code == 422
    assert client.get("/api/v1/incidents?limit=1001").status_code == 422
    assert client.get("/api/v1/incidents?skip=-1").status_code == 422


def test_target_uptime_not_found(client: TestClient):
    res = client.get(f"/api/v1/targets/{uuid.uuid4()}/uptime")
    assert res.status_code == 404
    assert res.json()["detail"] == "Cel nie istnieje"


def test_target_uptime_calculation(client: TestClient, sample_target: Target, db: Session):
    target_id = sample_target.id
    now = datetime.now(UTC)

    # 1. Okno bez wyników -> wszystkie pola uptime to null (nie 0)
    res_empty = client.get(f"/api/v1/targets/{target_id}/uptime")
    assert res_empty.status_code == 200
    data_empty = res_empty.json()
    assert data_empty["target_id"] == str(target_id)
    assert data_empty["uptime_24h"] is None
    assert data_empty["uptime_7d"] is None
    assert data_empty["uptime_30d"] is None

    # 2. Dodajemy wyniki w oknie 24h: 3 udane, 1 nieudany -> 3/4 = 75.00%
    r1 = CheckResult(
        id=uuid.uuid4(), target_id=target_id, checked_at=now - timedelta(hours=1), ok=True
    )
    r2 = CheckResult(
        id=uuid.uuid4(), target_id=target_id, checked_at=now - timedelta(hours=2), ok=True
    )
    r3 = CheckResult(
        id=uuid.uuid4(), target_id=target_id, checked_at=now - timedelta(hours=3), ok=True
    )
    r4 = CheckResult(
        id=uuid.uuid4(), target_id=target_id, checked_at=now - timedelta(hours=4), ok=False
    )

    # Wynik sprzed 3 dni (w oknie 7d i 30d, ale poza 24h): udany
    r5 = CheckResult(
        id=uuid.uuid4(), target_id=target_id, checked_at=now - timedelta(days=3), ok=True
    )

    db.add_all([r1, r2, r3, r4, r5])
    db.commit()

    res = client.get(f"/api/v1/targets/{target_id}/uptime")
    assert res.status_code == 200
    data = res.json()

    # 24h: 3/4 = 75.0%
    assert data["uptime_24h"] == 75.0
    # 7d: 4/5 = 80.0%
    assert data["uptime_7d"] == 80.0
    # 30d: 4/5 = 80.0%
    assert data["uptime_30d"] == 80.0
