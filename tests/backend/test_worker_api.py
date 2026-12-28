import json
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from app.core.config import settings
from app.core.database import SessionLocal
from app.main import app
from app.models.check_result import CheckResult
from app.models.incident import Incident
from app.models.target import Target
from app.schemas.worker import WorkerJobResponse, WorkerResultCreate, WorkerResultResponse
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

CONTRACT_DIR = Path(__file__).resolve().parents[2] / "tests" / "contract"


def load_contract(name: str):
    return json.loads((CONTRACT_DIR / name).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def empty_tables():
    yield
    with SessionLocal() as session:
        session.query(Incident).delete()
        session.query(CheckResult).delete()
        session.query(Target).delete()
        session.commit()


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
def auth_headers():
    return {"Authorization": f"Bearer {settings.WORKER_TOKEN}"}


@pytest.fixture
def sample_target(db: Session):
    target = Target(
        id=uuid.UUID("6efadee8-800f-416f-baa8-f39f63c527e9"),
        name="Test Target",
        url="https://example.com",
        protocol="https",
        check_interval_seconds=60,
        next_check_at=datetime.now(UTC) - timedelta(minutes=5),
        is_active=True,
    )
    db.merge(target)
    db.commit()
    return target


def test_worker_auth_required(client: TestClient):
    # Brak tokena -> 401
    res = client.get("/api/v1/worker/jobs")
    assert res.status_code == 401

    # Zły token -> 401
    res = client.get("/api/v1/worker/jobs", headers={"Authorization": "Bearer zly_token"})
    assert res.status_code == 401


def test_worker_jobs_limit_validation(client: TestClient, auth_headers: dict):
    # Limit poza zakresem 1-100 daje 422
    res = client.get("/api/v1/worker/jobs?limit=0", headers=auth_headers)
    assert res.status_code == 422

    res = client.get("/api/v1/worker/jobs?limit=101", headers=auth_headers)
    assert res.status_code == 422


def test_worker_jobs_claims_and_contract(
    client: TestClient, auth_headers: dict, sample_target: Target, db: Session
):
    res = client.get("/api/v1/worker/jobs?limit=10", headers=auth_headers)
    assert res.status_code == 200
    data = res.json()
    assert isinstance(data, list)
    assert len(data) >= 1

    job = next(j for j in data if j["target_id"] == str(sample_target.id))
    assert job["url"] == sample_target.url
    assert job["protocol"] == sample_target.protocol
    assert "claimed_until" in job

    # Kolejne zapytanie od razu nie powinno pobrać celu ponownie (jest zarezerwowany na 120 s)
    res_second = client.get("/api/v1/worker/jobs?limit=10", headers=auth_headers)
    assert not any(j["target_id"] == str(sample_target.id) for j in res_second.json())


def test_submit_results_with_contract_data(
    client: TestClient, auth_headers: dict, sample_target: Target
):
    req_file = CONTRACT_DIR / "worker_result_request.json"
    with open(req_file, encoding="utf-8") as f:
        payload = json.load(f)

    # Zapis nowego wyniku -> 201 Created
    res = client.post("/api/v1/worker/results", json=payload, headers=auth_headers)
    assert res.status_code == 201
    data = res.json()
    assert data["target_id"] == payload["target_id"]
    assert "id" in data
    assert "next_check_at" in data

    # Ponowna wysyłka tej samej pary target_id + checked_at daje 200 OK z tą samą treścią
    res_duplicate = client.post("/api/v1/worker/results", json=payload, headers=auth_headers)
    assert res_duplicate.status_code == 200
    assert res_duplicate.json()["id"] == data["id"]


def test_submit_results_validation(client: TestClient, auth_headers: dict, sample_target: Target):
    req_file = CONTRACT_DIR / "worker_result_request.json"
    with open(req_file, encoding="utf-8") as f:
        payload = json.load(f)

    # Nieznany target_id -> 404
    invalid_target = payload.copy()
    invalid_target["target_id"] = str(uuid.uuid4())
    res = client.post("/api/v1/worker/results", json=invalid_target, headers=auth_headers)
    assert res.status_code == 404
    assert res.json()["detail"] == "Cel nie istnieje"

    # checked_at bez strefy -> 422
    naive_date = payload.copy()
    naive_date["checked_at"] = "2026-11-05T12:00:00"
    res = client.post("/api/v1/worker/results", json=naive_date, headers=auth_headers)
    assert res.status_code == 422

    # checked_at ponad 60 s w przyszłości -> 422
    future_date = payload.copy()
    future = datetime.now(UTC) + timedelta(minutes=5)
    future_date["checked_at"] = future.isoformat()
    res = client.post("/api/v1/worker/results", json=future_date, headers=auth_headers)
    assert res.status_code == 422


def test_get_target_results_history(client: TestClient, sample_target: Target, db: Session):
    target_id = sample_target.id
    now = datetime.now(UTC)

    res1 = CheckResult(
        id=uuid.uuid4(),
        target_id=target_id,
        checked_at=now - timedelta(minutes=2),
        ok=True,
        status_code=200,
        response_time_ms=120.0,
    )
    res2 = CheckResult(
        id=uuid.uuid4(),
        target_id=target_id,
        checked_at=now - timedelta(minutes=1),
        ok=False,
        status_code=500,
        response_time_ms=500.0,
    )
    db.add_all([res1, res2])
    db.commit()

    resp = client.get(f"/api/v1/targets/{target_id}/results")
    assert resp.status_code == 200
    results = resp.json()
    assert len(results) >= 2
    assert results[0]["checked_at"] > results[1]["checked_at"]

    resp_404 = client.get(f"/api/v1/targets/{uuid.uuid4()}/results")
    assert resp_404.status_code == 404


def parse_time(value: str) -> datetime:
    """Czas z odpowiedzi API. SQLite w testach gubi strefę, PostgreSQL ją zwraca."""
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def make_target(db: Session, **fields) -> uuid.UUID:
    values = {
        "name": "Cel",
        "url": "https://example.com",
        "check_interval_seconds": 60,
        "next_check_at": datetime.now(UTC) - timedelta(minutes=5),
    }
    target = Target(**(values | fields))
    db.add(target)
    db.commit()
    return target.id


def result_payload(target_id: uuid.UUID, checked_at: datetime, **fields) -> dict:
    payload = load_contract("worker_result_request.json")
    payload |= {"target_id": str(target_id), "checked_at": checked_at.isoformat()}
    return payload | fields


def claimed_until(target_id: uuid.UUID) -> datetime | None:
    with SessionLocal() as session:
        return session.get(Target, target_id).claimed_until


def test_token_with_non_ascii_characters_is_rejected(client: TestClient):
    res = client.get("/api/v1/worker/jobs", headers={"Authorization": "Bearer żółć".encode()})
    assert res.status_code == 401


def test_contract_examples_are_in_openapi():
    schemas = {
        "worker_result_request.json": WorkerResultCreate,
        "worker_result_response.json": WorkerResultResponse,
    }
    for name, schema in schemas.items():
        assert schema.model_json_schema()["examples"] == [load_contract(name)]
    examples = WorkerJobResponse.model_json_schema()["examples"]
    assert examples == load_contract("worker_jobs_response.json")


def test_jobs_response_has_contract_fields(client: TestClient, auth_headers: dict, db: Session):
    make_target(db)
    jobs = client.get("/api/v1/worker/jobs", headers=auth_headers).json()
    assert set(jobs[0]) == set(load_contract("worker_jobs_response.json")[0])


def test_result_response_has_contract_fields(
    client: TestClient, auth_headers: dict, sample_target: Target
):
    payload = load_contract("worker_result_request.json")
    body = client.post("/api/v1/worker/results", json=payload, headers=auth_headers).json()
    assert set(body) == set(load_contract("worker_result_response.json"))


def test_jobs_returns_only_due_active_targets_oldest_first(
    client: TestClient, auth_headers: dict, db: Session
):
    now = datetime.now(UTC)
    newer = make_target(db, next_check_at=now - timedelta(minutes=1))
    older = make_target(db, next_check_at=now - timedelta(minutes=2))
    make_target(db, next_check_at=now + timedelta(minutes=1))
    make_target(db, is_active=False)

    jobs = client.get("/api/v1/worker/jobs", headers=auth_headers).json()
    assert [job["target_id"] for job in jobs] == [str(older), str(newer)]


def test_jobs_respects_limit(client: TestClient, auth_headers: dict, db: Session):
    make_target(db)
    make_target(db)
    jobs = client.get("/api/v1/worker/jobs?limit=1", headers=auth_headers).json()
    assert len(jobs) == 1


def test_expired_claim_returns_target_to_queue(client: TestClient, auth_headers: dict, db: Session):
    target_id = make_target(db, claimed_until=datetime.now(UTC) - timedelta(seconds=1))
    jobs = client.get("/api/v1/worker/jobs", headers=auth_headers).json()
    assert [job["target_id"] for job in jobs] == [str(target_id)]


def test_result_sets_next_check_and_releases_claim(
    client: TestClient, auth_headers: dict, db: Session
):
    target_id = make_target(db)
    client.get("/api/v1/worker/jobs", headers=auth_headers)
    checked_at = datetime.now(UTC)

    res = client.post(
        "/api/v1/worker/results", json=result_payload(target_id, checked_at), headers=auth_headers
    )
    assert res.status_code == 201
    expected = checked_at + timedelta(seconds=60)
    assert parse_time(res.json()["next_check_at"]) == expected
    assert claimed_until(target_id) is None

    target = client.get(f"/api/v1/targets/{target_id}").json()
    assert parse_time(target["last_checked_at"]) == checked_at
    assert client.get("/api/v1/worker/jobs", headers=auth_headers).json() == []


def test_late_result_is_saved_but_keeps_newer_claim_and_dates(
    client: TestClient, auth_headers: dict, db: Session
):
    now = datetime.now(UTC)
    target_id = make_target(db, next_check_at=now - timedelta(seconds=5))
    client.get("/api/v1/worker/jobs", headers=auth_headers)
    client.post("/api/v1/worker/results", json=result_payload(target_id, now), headers=auth_headers)
    before = client.get(f"/api/v1/targets/{target_id}").json()

    # Sprawdzenie rozpoczęte przed bieżącą rezerwacją należy do poprzedniego workera.
    with SessionLocal() as session:
        session.get(Target, target_id).claimed_until = now + timedelta(seconds=120)
        session.commit()
    late = result_payload(target_id, now - timedelta(minutes=10))
    assert client.post("/api/v1/worker/results", json=late, headers=auth_headers).status_code == 201

    after = client.get(f"/api/v1/targets/{target_id}").json()
    assert after["next_check_at"] == before["next_check_at"]
    assert after["last_checked_at"] == before["last_checked_at"]
    assert claimed_until(target_id) is not None
    assert len(client.get(f"/api/v1/targets/{target_id}/results").json()) == 2


def test_checked_at_is_converted_to_utc(client: TestClient, auth_headers: dict, db: Session):
    target_id = make_target(db)
    utc = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=1)
    offset = utc.astimezone(timezone(timedelta(hours=2)))

    first = client.post(
        "/api/v1/worker/results", json=result_payload(target_id, offset), headers=auth_headers
    )
    second = client.post(
        "/api/v1/worker/results", json=result_payload(target_id, utc), headers=auth_headers
    )
    assert first.status_code == 201
    assert second.status_code == 200
    assert second.json() == first.json()

    history = client.get(f"/api/v1/targets/{target_id}/results").json()
    assert [parse_time(r["checked_at"]) for r in history] == [utc]


def test_naive_checked_at_has_contract_error_type(
    client: TestClient, auth_headers: dict, db: Session
):
    payload = result_payload(make_target(db), datetime.now(UTC))
    payload["checked_at"] = "2026-11-05T12:00:03"
    res = client.post("/api/v1/worker/results", json=payload, headers=auth_headers)
    assert res.status_code == 422
    assert res.json()["detail"][0]["type"] == "timezone_aware"


@pytest.mark.parametrize("error_type", ["banan", "x" * 200])
def test_unknown_error_type_is_rejected(
    client: TestClient, auth_headers: dict, db: Session, error_type: str
):
    payload = result_payload(make_target(db), datetime.now(UTC), error_type=error_type)
    res = client.post("/api/v1/worker/results", json=payload, headers=auth_headers)
    assert res.status_code == 422


def test_result_for_tcp_can_have_null_status(client: TestClient, auth_headers: dict, db: Session):
    payload = result_payload(
        make_target(db),
        datetime.now(UTC),
        ok=True,
        status_code=None,
        error_type=None,
        error_message=None,
    )
    assert (
        client.post("/api/v1/worker/results", json=payload, headers=auth_headers).status_code == 201
    )


def test_results_history_paging_and_since(client: TestClient, db: Session):
    target_id = make_target(db)
    now = datetime.now(UTC).replace(microsecond=0)
    times = [now - timedelta(minutes=m) for m in (3, 2, 1)]
    db.add_all(CheckResult(target_id=target_id, checked_at=t, ok=True) for t in times)
    db.commit()
    url = f"/api/v1/targets/{target_id}/results"

    def checked(**params) -> list[datetime]:
        res = client.get(url, params=params)
        assert res.status_code == 200
        return [parse_time(r["checked_at"]) for r in res.json()]

    assert checked() == times[::-1]
    assert checked(skip=1, limit=1) == [times[1]]
    assert checked(since=times[1].isoformat()) == [times[2], times[1]]
    assert client.get(url, params={"since": "wczoraj"}).status_code == 422
    assert client.get(url, params={"limit": 1001}).status_code == 422
    assert client.get("/api/v1/targets/nie-uuid/results").status_code == 422


def test_icmp_targets_are_handed_out(client: TestClient, auth_headers: dict, db: Session):
    """Worker ma check_icmp, więc cele ping trafiają do kolejki jak pozostałe."""
    target_id = make_target(db, protocol="icmp", url="192.168.1.32")
    [job] = client.get("/api/v1/worker/jobs", headers=auth_headers).json()
    assert job["target_id"] == str(target_id)
    assert job["protocol"] == "icmp"
    assert job["url"] == "192.168.1.32"


def test_job_has_target_status(client: TestClient, auth_headers: dict, db: Session):
    make_target(db, status="down")
    assert client.get("/api/v1/worker/jobs", headers=auth_headers).json()[0]["status"] == "down"


def post_result(client: TestClient, auth_headers: dict, target_id: uuid.UUID, **fields):
    checked_at = fields.pop("checked_at")
    payload = result_payload(target_id, checked_at, **({"ok": True, "status_code": 200} | fields))
    if payload["ok"]:
        payload |= {"error_type": None, "error_message": None}
    return client.post("/api/v1/worker/results", json=payload, headers=auth_headers)


def target_state(client: TestClient, target_id: uuid.UUID) -> dict:
    return client.get(f"/api/v1/targets/{target_id}").json()


def incidents(target_id: uuid.UUID) -> list[Incident]:
    with SessionLocal() as session:
        rows = session.query(Incident).filter(Incident.target_id == target_id)
        return rows.order_by(Incident.started_at).all()


def test_new_target_has_unknown_status(client: TestClient):
    created = client.post(
        "/api/v1/targets/", json={"name": "Cel", "url": "https://example.com"}
    ).json()
    assert created["status"] == "unknown"
    assert created["status_changed_at"] is None


def test_first_success_sets_up_without_alert(client: TestClient, auth_headers: dict, db: Session):
    target_id = make_target(db)
    response = post_result(client, auth_headers, target_id, checked_at=datetime.now(UTC))
    assert response.json()["alert"] is None
    assert target_state(client, target_id)["status"] == "up"
    assert incidents(target_id) == []


def test_unconfirmed_failure_changes_nothing(client: TestClient, auth_headers: dict, db: Session):
    target_id = make_target(db, status="up")
    response = post_result(
        client,
        auth_headers,
        target_id,
        checked_at=datetime.now(UTC),
        ok=False,
        status_code=503,
        confirmed=False,
    )
    assert response.json()["alert"] is None
    assert target_state(client, target_id)["status"] == "up"
    assert incidents(target_id) == []


def test_outage_gives_one_alert_and_recovery_closes_incident(
    client: TestClient, auth_headers: dict, db: Session
):
    target_id = make_target(db, status="up")
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=10)
    down = {"ok": False, "status_code": 503, "confirmed": True}

    first = post_result(client, auth_headers, target_id, checked_at=start, **down)
    assert first.json()["alert"] == {"type": "down", "downtime_seconds": None}
    state = target_state(client, target_id)
    assert state["status"] == "down"
    assert parse_time(state["status_changed_at"]) == start
    opened = incidents(target_id)
    assert len(opened) == 1
    assert opened[0].error_type == "http_5xx"
    assert opened[0].cause == "Service Unavailable"
    assert opened[0].resolved_at is None

    # Kolejne porażki nie wysyłają alertu i nie otwierają nowej awarii.
    for minutes in (1, 2):
        checked_at = start + timedelta(minutes=minutes)
        again = post_result(client, auth_headers, target_id, checked_at=checked_at, **down)
        assert again.json()["alert"] is None
    assert len(incidents(target_id)) == 1

    back = post_result(client, auth_headers, target_id, checked_at=start + timedelta(seconds=185))
    assert back.json()["alert"] == {"type": "up", "downtime_seconds": 185}
    assert target_state(client, target_id)["status"] == "up"
    closed = incidents(target_id)
    assert len(closed) == 1
    assert closed[0].downtime_seconds == 185

    # Dalsze sukcesy są już ciche.
    quiet = post_result(client, auth_headers, target_id, checked_at=start + timedelta(minutes=4))
    assert quiet.json()["alert"] is None


def test_second_outage_opens_new_incident(client: TestClient, auth_headers: dict, db: Session):
    target_id = make_target(db, status="up")
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=10)
    down = {"ok": False, "status_code": 500, "confirmed": True}
    post_result(client, auth_headers, target_id, checked_at=start, **down)
    post_result(client, auth_headers, target_id, checked_at=start + timedelta(minutes=1))
    second = post_result(
        client, auth_headers, target_id, checked_at=start + timedelta(minutes=2), **down
    )
    assert second.json()["alert"]["type"] == "down"
    assert len(incidents(target_id)) == 2


def test_first_check_of_new_target_can_open_outage(
    client: TestClient, auth_headers: dict, db: Session
):
    target_id = make_target(db)
    response = post_result(
        client,
        auth_headers,
        target_id,
        checked_at=datetime.now(UTC),
        ok=False,
        status_code=500,
        confirmed=True,
    )
    assert response.json()["alert"]["type"] == "down"


@pytest.mark.parametrize("ok", [True, False])
def test_resent_result_repeats_the_same_alert(
    client: TestClient, auth_headers: dict, db: Session, ok: bool
):
    target_id = make_target(db, status="down" if ok else "up")
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=5)
    if ok:
        with SessionLocal() as session:
            session.add(Incident(target_id=target_id, started_at=start))
            session.commit()
    fields = {} if ok else {"ok": False, "status_code": 500, "confirmed": True}
    checked_at = start + timedelta(minutes=1)
    first = post_result(client, auth_headers, target_id, checked_at=checked_at, **fields)
    second = post_result(client, auth_headers, target_id, checked_at=checked_at, **fields)
    assert (first.status_code, second.status_code) == (201, 200)
    assert second.json() == first.json()
    assert first.json()["alert"] is not None
    assert len(incidents(target_id)) == 1


def test_late_result_does_not_change_status(client: TestClient, auth_headers: dict, db: Session):
    target_id = make_target(db, status="up")
    now = datetime.now(UTC)
    post_result(client, auth_headers, target_id, checked_at=now)
    late = post_result(
        client,
        auth_headers,
        target_id,
        checked_at=now - timedelta(minutes=10),
        ok=False,
        status_code=500,
        confirmed=True,
    )
    assert late.status_code == 201
    assert late.json()["alert"] is None
    assert target_state(client, target_id)["status"] == "up"
    assert incidents(target_id) == []
    assert len(client.get(f"/api/v1/targets/{target_id}/results").json()) == 2


def test_result_of_old_worker_without_confirmation_is_safe(
    client: TestClient, auth_headers: dict, db: Session
):
    target_id = make_target(db, status="up")
    payload = result_payload(target_id, datetime.now(UTC))
    del payload["confirmed"]
    response = client.post("/api/v1/worker/results", json=payload, headers=auth_headers)
    assert response.status_code == 201
    assert response.json()["alert"] is None


def test_long_error_message_is_cut_for_incident_cause(
    client: TestClient, auth_headers: dict, db: Session
):
    target_id = make_target(db, status="up")
    post_result(
        client,
        auth_headers,
        target_id,
        checked_at=datetime.now(UTC),
        ok=False,
        status_code=500,
        confirmed=True,
        error_message="x" * 1000,
    )
    assert len(incidents(target_id)[0].cause) == 255
