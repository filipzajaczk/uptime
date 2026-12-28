"""Testy endpointów celów monitorowania."""

from collections.abc import Iterator

import pytest
from app.core.database import SessionLocal
from app.main import app
from app.models.target import Target
from fastapi.testclient import TestClient

URL = "/api/v1/targets/"
client = TestClient(app)


@pytest.fixture(autouse=True)
def empty_targets() -> Iterator[None]:
    yield
    with SessionLocal() as db:
        db.query(Target).delete()
        db.commit()


def test_create_target() -> None:
    response = client.post(URL, json={"name": "Example", "url": "https://example.com", "weight": 8})
    assert response.status_code == 201
    body = response.json()
    assert body["name"] == "Example"
    assert body["weight"] == 8
    assert body["protocol"] == "https"
    assert body["check_interval_seconds"] == 60
    assert body["id"]


def test_created_target_is_listed() -> None:
    client.post(URL, json={"name": "A", "url": "https://a.example"})
    client.post(URL, json={"name": "B", "url": "b.example", "protocol": "icmp"})
    names = [t["name"] for t in client.get(URL).json()]
    assert names == ["A", "B"]


def test_tcp_target_accepts_host_with_port() -> None:
    response = client.post(URL, json={"name": "SSH", "url": "example.com:22", "protocol": "tcp"})
    assert response.status_code == 201


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "x", "url": "to nie jest url"},
        {"name": "x", "url": "example.com"},  # http/https wymaga pełnego adresu
        {"name": "x", "url": "https://x.example", "protocol": "banan"},
        {"name": "x", "url": "https://x.example", "check_interval_seconds": 5},
        {"name": "x", "url": "https://x.example", "weight": 11},
        {"name": "   ", "url": "https://x.example"},
        {"name": "x", "url": ""},
    ],
)
def test_invalid_target_is_rejected(payload: dict) -> None:
    assert client.post(URL, json=payload).status_code == 422
    assert client.get(URL).json() == []


def test_list_limit_is_bounded() -> None:
    assert client.get(URL, params={"limit": 1_000_000}).status_code == 422
