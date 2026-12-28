"""POST /api/v1/optimizer/run i GET /api/v1/optimizer/last (docs/api.md, „Optymalizator”)."""

import json
import random
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from app.core.database import SessionLocal
from app.main import app
from app.models.check_schedule import CheckSchedule
from app.models.optimizer_run import OptimizerRun
from app.models.settings import Settings
from app.models.target import Target
from app.schemas.optimizer import OPTIMIZER_RUN_EXAMPLE
from app.services.optimizer import ALLOWED_INTERVALS
from fastapi.testclient import TestClient

client = TestClient(app)
RUN = "/api/v1/optimizer/run"
LAST = "/api/v1/optimizer/last"
CONTRACT = json.loads(
    (Path(__file__).parents[1] / "contract" / "optimizer_run_response.json").read_text(
        encoding="utf-8"
    )
)


@pytest.fixture(autouse=True)
def clean_db() -> Iterator[None]:
    def reset() -> None:
        with SessionLocal() as db:
            db.query(OptimizerRun).delete()
            db.query(CheckSchedule).delete()
            db.query(Target).delete()
            db.query(Settings).delete()
            db.commit()

    reset()
    yield
    reset()


def create_target(name: str, weight: int, **fields) -> dict:
    payload = {"name": name, "url": "192.0.2.1", "protocol": "icmp", "weight": weight} | fields
    res = client.post("/api/v1/targets/", json=payload)
    assert res.status_code == 201, res.json()
    return res.json()


def set_budget(budget: int) -> None:
    assert client.patch("/api/v1/settings", json={"check_budget_per_minute": budget}).is_success


def interval_of(target: dict) -> int:
    return client.get(f"/api/v1/targets/{target['id']}").json()["check_interval_seconds"]


def contract_targets() -> tuple[dict, dict]:
    """Przykład z założeń: wagi 5 i 1, budżet 5/min, interwały 15 s i 60 s.

    Zbiór T ma też 20 s i 30 s. Przy widełkach 15–60 s dla obu celów optimum to 20 s i 30 s
    (funkcja celu 130), więc drugi cel ma widełki 60–60 s. Wtedy J_1 = {15, 20, 30, 60},
    J_2 = {60} i wynik jest taki jak w kontrakcie.
    """
    first = create_target(
        "Example", 5, check_interval_seconds=60, min_interval_seconds=15, max_interval_seconds=60
    )
    second = create_target(
        "Strona drugorzędna",
        1,
        check_interval_seconds=60,
        min_interval_seconds=60,
        max_interval_seconds=60,
    )
    set_budget(5)
    return first, second


def without_ids(run: dict) -> dict:
    return {
        **{k: v for k, v in run.items() if k not in ("run_at", "assignments")},
        "assignments": [
            {k: v for k, v in a.items() if k != "target_id"} for a in run["assignments"]
        ],
    }


def test_contract_example() -> None:
    first, second = contract_targets()

    res = client.post(RUN, json={"apply": True})
    assert res.status_code == 200, res.json()
    run = res.json()

    assert list(run) == list(CONTRACT)
    assert without_ids(run) == without_ids(CONTRACT)
    assert [a["target_id"] for a in run["assignments"]] == [first["id"], second["id"]]
    for assignment, expected in zip(run["assignments"], CONTRACT["assignments"], strict=True):
        assert list(assignment) == list(expected)
    assert run["run_at"].endswith("Z")

    assert interval_of(first) == 15
    assert interval_of(second) == 60
    assert client.get(LAST).json() == run


def test_openapi_example_is_contract_file() -> None:
    assert OPTIMIZER_RUN_EXAMPLE == CONTRACT


def test_preview_does_not_change_targets() -> None:
    first, second = contract_targets()

    run = client.post(RUN, json={"apply": False}).json()

    assert run["applied"] is False
    assert [a["interval_seconds"] for a in run["assignments"]] == [15, 60]
    assert interval_of(first) == 60
    assert interval_of(second) == 60
    assert client.get(LAST).json() == run


def test_apply_is_required() -> None:
    assert client.post(RUN, json={}).status_code == 422


def test_last_before_first_run_is_404() -> None:
    res = client.get(LAST)
    assert res.status_code == 404
    assert res.json() == {"detail": "Optymalizator jeszcze nie był uruchomiony"}


def test_last_returns_newest_run() -> None:
    contract_targets()
    client.post(RUN, json={"apply": False})
    newest = client.post(RUN, json={"apply": True}).json()
    assert client.get(LAST).json() == newest


def test_too_small_budget_is_409_and_keeps_intervals() -> None:
    # Najdłuższe interwały: 600 s (0,1/min) i 60 s (1/min), czyli co najmniej 2 sprawdzenia/min.
    first = create_target("A", 5, check_interval_seconds=60)
    second = create_target(
        "B", 1, check_interval_seconds=60, min_interval_seconds=15, max_interval_seconds=60
    )
    set_budget(1)

    res = client.post(RUN, json={"apply": True})

    assert res.status_code == 409
    assert "co najmniej 2 sprawdzeń/min" in res.json()["detail"]
    assert interval_of(first) == 60
    assert interval_of(second) == 60
    assert client.get(LAST).status_code == 404


def test_empty_interval_set_is_409_and_keeps_intervals() -> None:
    ok = create_target("Dobry", 5, check_interval_seconds=60)
    create_target(
        "Bez interwału",
        5,
        check_interval_seconds=45,
        min_interval_seconds=40,
        max_interval_seconds=50,
    )

    res = client.post(RUN, json={"apply": True})

    assert res.status_code == 409
    detail = res.json()["detail"]
    assert "Bez interwału" in detail and "40–50 s" in detail
    assert interval_of(ok) == 60
    assert client.get(LAST).status_code == 404


def test_inactive_targets_are_skipped() -> None:
    first, _ = contract_targets()
    inactive = create_target("Wyłączony", 10, check_interval_seconds=120, is_active=False)

    run = client.post(RUN, json={"apply": True}).json()

    assert inactive["id"] not in {a["target_id"] for a in run["assignments"]}
    assert interval_of(inactive) == 120
    assert interval_of(first) == 15


def test_no_active_targets() -> None:
    run = client.post(RUN, json={"apply": True}).json()
    assert run["assignments"] == []
    assert run["objective"] == 0
    assert run["budget_used"] == 0


def test_disabled_optimizer_keeps_manual_intervals() -> None:
    target = create_target("Ręczny", 10, check_interval_seconds=300)
    assert client.get("/api/v1/settings").json()["optimizer_enabled"] is False

    assert client.patch(
        f"/api/v1/targets/{target['id']}", json={"check_interval_seconds": 120}
    ).is_success
    set_budget(1)

    assert interval_of(target) == 120
    assert client.get(LAST).status_code == 404


def test_hundred_targets_under_ten_seconds() -> None:
    rng = random.Random(59)
    with SessionLocal() as db:
        db.add_all(
            Target(
                name=f"cel{i:03d}",
                url="192.0.2.1",
                protocol="icmp",
                weight=rng.randint(1, 10),
                check_interval_seconds=60,
                min_interval_seconds=15,
                max_interval_seconds=600,
            )
            for i in range(100)
        )
        db.commit()
    # Między B_min = 10/min (wszystkie co 600 s) a B_max = 400/min (wszystkie co 15 s).
    set_budget(60)

    start = time.perf_counter()
    res = client.post(RUN, json={"apply": True})
    elapsed = time.perf_counter() - start

    assert res.status_code == 200
    run = res.json()
    assert elapsed < 10, elapsed
    assert len(run["assignments"]) == 100
    assert run["budget_used"] <= 60
    assert all(a["interval_seconds"] in ALLOWED_INTERVALS for a in run["assignments"])


# --- automatyczny optymalizator (optimizer_enabled) i rozłożenie terminów ---


def enable_optimizer(enabled: bool = True) -> None:
    assert client.patch("/api/v1/settings", json={"optimizer_enabled": enabled}).is_success


def runs_count() -> int:
    with SessionLocal() as db:
        return db.query(OptimizerRun).count()


def test_enabling_optimizer_applies_intervals() -> None:
    first, second = contract_targets()
    assert runs_count() == 0
    enable_optimizer()
    assert (interval_of(first), interval_of(second)) == (15, 60)
    assert client.get(LAST).json()["applied"] is True


def test_new_target_gets_interval_from_optimizer() -> None:
    set_budget(5)
    enable_optimizer()
    target = create_target("Nowy", 5, check_interval_seconds=60, min_interval_seconds=15)
    # Odpowiedź POST pokazuje już interwał z optymalizatora, a cel jest sprawdzany od razu.
    assert interval_of(target) == 15
    created = client.get(f"/api/v1/targets/{target['id']}").json()
    assert created["next_check_at"] <= created["created_at"]


def test_model_field_change_reruns_optimizer_but_name_does_not() -> None:
    first, _ = contract_targets()
    enable_optimizer()
    before = runs_count()
    assert client.patch(f"/api/v1/targets/{first['id']}", json={"name": "Inna nazwa"}).is_success
    assert runs_count() == before
    # Waga 1 i 5 zamienione: teraz drugi cel ma pierwszeństwo, ale ma widełki 60–60 s.
    res = client.patch(f"/api/v1/targets/{first['id']}", json={"weight": 1})
    assert res.is_success
    assert runs_count() == before + 1
    assert res.json()["check_interval_seconds"] == interval_of(first)


def test_delete_and_budget_change_rerun_optimizer() -> None:
    first, second = contract_targets()
    enable_optimizer()
    before = runs_count()
    assert client.delete(f"/api/v1/targets/{second['id']}").status_code == 204
    assert runs_count() == before + 1
    set_budget(1)
    assert runs_count() == before + 2
    # Budżet 1/min dla jednego celu z widełkami 15–60 s: tylko 60 s.
    assert interval_of(first) == 60


def test_infeasible_automatic_run_does_not_block_target_change() -> None:
    first, _ = contract_targets()
    enable_optimizer()
    before = (runs_count(), interval_of(first))
    # Trzeci cel przekracza budżet 5/min nawet przy najdłuższych interwałach z widełek.
    res = client.post(
        "/api/v1/targets/",
        json={
            "name": "Za dużo",
            "url": "192.0.2.9",
            "protocol": "icmp",
            "weight": 1,
            "check_interval_seconds": 15,
            "min_interval_seconds": 15,
            "max_interval_seconds": 15,
        },
    )
    assert res.status_code == 201
    assert (runs_count(), interval_of(first)) == before


def test_disabled_optimizer_does_not_run_on_changes() -> None:
    first, _ = contract_targets()
    create_target("Kolejny", 3)
    assert client.patch(f"/api/v1/targets/{first['id']}", json={"weight": 2}).is_success
    set_budget(9)
    assert runs_count() == 0
    assert interval_of(first) == 60


def test_apply_spreads_next_checks_without_postponing() -> None:
    targets = [create_target(f"Cel {i}", 5, check_interval_seconds=600) for i in range(4)]
    far = "2099-01-01T00:00:00+00:00"
    with SessionLocal() as db:
        from datetime import datetime

        for item in db.query(Target).all():
            item.next_check_at = datetime.fromisoformat(far)
        db.commit()
    set_budget(100)
    assert client.post(RUN, json={"apply": True}).is_success
    rows = [client.get(f"/api/v1/targets/{t['id']}").json() for t in targets]
    terms = sorted(row["next_check_at"] for row in rows)
    # Każdy cel ma własny termin, wszystkie najwyżej o jeden interwał (15 s) od teraz.
    assert len(set(terms)) == 4
    assert all(term < "2099" for term in terms)


def test_apply_keeps_due_target_due() -> None:
    target = create_target("Do sprawdzenia", 5)
    due = client.get(f"/api/v1/targets/{target['id']}").json()["next_check_at"]
    set_budget(100)
    assert client.post(RUN, json={"apply": True}).is_success
    assert client.get(f"/api/v1/targets/{target['id']}").json()["next_check_at"] == due
