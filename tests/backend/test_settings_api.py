"""GET i PATCH /api/v1/settings (docs/api.md, „Ustawienia”)."""

import json
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import pytest
from app.core.database import SessionLocal
from app.main import app
from app.models.settings import Settings
from app.schemas.settings import SETTINGS_EXAMPLE
from fastapi.testclient import TestClient

client = TestClient(app)
URL = "/api/v1/settings"
CONTRACT = json.loads(
    (Path(__file__).parents[1] / "contract" / "settings_response.json").read_text(encoding="utf-8")
)


@pytest.fixture(autouse=True)
def default_settings() -> Iterator[None]:
    """Każdy test zaczyna i kończy z domyślnym wierszem ustawień."""

    def reset() -> None:
        with SessionLocal() as db:
            db.query(Settings).delete()
            db.commit()

    reset()
    yield
    reset()


def test_get_matches_contract_example() -> None:
    res = client.get(URL)
    assert res.status_code == 200
    body = res.json()
    assert list(body) == list(CONTRACT)
    assert {k: v for k, v in body.items() if k != "updated_at"} == {
        k: v for k, v in CONTRACT.items() if k != "updated_at"
    }
    assert body["updated_at"].endswith("Z")
    datetime.fromisoformat(body["updated_at"])


def test_openapi_example_is_contract_file() -> None:
    assert SETTINGS_EXAMPLE == CONTRACT


def test_patch_merges_check_intervals_and_returns_everything() -> None:
    before = client.get(URL).json()
    res = client.patch(URL, json={"check_intervals": {"dns": 1800}, "check_budget_per_minute": 5})
    assert res.status_code == 200
    body = res.json()
    assert body["check_intervals"] == {**CONTRACT["check_intervals"], "dns": 1800}
    assert body["check_budget_per_minute"] == 5
    assert body["optimizer_enabled"] is False
    assert body["updated_at"] > before["updated_at"]
    assert client.get(URL).json() == body


@pytest.mark.parametrize(
    "payload",
    [
        {"check_budget_per_minute": 0},
        {"check_budget_per_minute": 10_001},
        {"check_intervals": {"ssl": 299}},
        {"check_intervals": {"ssl": 604_801}},
        {"check_intervals": {"ping": 3600}},
        {"screenshot_diff_threshold": 100.5},
        {"cert_warning_days": 91},
        {"optimizer_enabled": None},
        {"check_intervals": None},
    ],
)
def test_patch_rejects_invalid_values(payload: dict) -> None:
    res = client.patch(URL, json=payload)
    assert res.status_code == 422, res.json()
    assert client.get(URL).json()["check_intervals"] == CONTRACT["check_intervals"]


def test_patch_accepts_range_limits() -> None:
    payload = {
        "check_budget_per_minute": 10_000,
        "check_intervals": {"ssl": 300, "whois": 604_800},
        "screenshot_diff_threshold": 0,
        "cert_warning_days": 90,
        "optimizer_enabled": True,
    }
    res = client.patch(URL, json=payload)
    assert res.status_code == 200
    body = res.json()
    assert body["check_intervals"]["ssl"] == 300
    assert body["check_intervals"]["whois"] == 604_800
    assert body["optimizer_enabled"] is True
