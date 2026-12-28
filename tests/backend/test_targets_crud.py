"""Odczyt, zmiana i usuwanie pojedynczego celu."""

from collections.abc import Iterator
from datetime import UTC, datetime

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


def create_target(**fields) -> dict:
    payload = {"name": "Cel", "url": "https://example.com"} | fields
    response = client.post(URL, json=payload)
    assert response.status_code == 201
    return response.json()


def test_create_and_get_target() -> None:
    created = create_target(min_interval_seconds=15, max_interval_seconds=180)
    assert created["min_interval_seconds"] == 15
    assert created["max_interval_seconds"] == 180

    response = client.get(f"{URL}{created['id']}")
    assert response.status_code == 200
    assert response.json() == created


def test_new_target_is_due_immediately() -> None:
    created = create_target()
    assert created["next_check_at"] == created["created_at"]


def test_default_interval_limits() -> None:
    created = create_target()
    assert created["min_interval_seconds"] == 15
    assert created["max_interval_seconds"] == 600


def test_default_limits_cover_long_interval() -> None:
    assert create_target(check_interval_seconds=3600)["max_interval_seconds"] == 3600


@pytest.mark.parametrize(
    "fields",
    [
        {"check_interval_seconds": 10},
        {"check_interval_seconds": 86401},
        {"min_interval_seconds": 10},
        {"max_interval_seconds": 86401},
        {"min_interval_seconds": 120, "check_interval_seconds": 60},
        {"max_interval_seconds": 30, "check_interval_seconds": 60},
    ],
)
def test_invalid_intervals_are_rejected(fields: dict) -> None:
    payload = {"name": "Cel", "url": "https://example.com"} | fields
    assert client.post(URL, json=payload).status_code == 422


@pytest.mark.parametrize("url", ["http://", "https://?a=1", "https://x y.example" + "/" * 3000])
def test_invalid_http_url_is_rejected(url: str) -> None:
    assert client.post(URL, json={"name": "Cel", "url": url}).status_code == 422


@pytest.mark.parametrize("url", ["example.com", "192.168.1.32", "2001:db8::1"])
def test_icmp_accepts_host_or_ip(url: str) -> None:
    response = client.post(URL, json={"name": "Ping", "url": url, "protocol": "icmp"})
    assert response.status_code == 201
    assert response.json()["url"] == url


@pytest.mark.parametrize("url", ["https://example.com", "example.com/strona", "example.com:80"])
def test_icmp_rejects_url_path_or_port(url: str) -> None:
    response = client.post(URL, json={"name": "Ping", "url": url, "protocol": "icmp"})
    assert response.status_code == 422
    assert "ping" in str(response.json()["detail"])


def test_patch_to_icmp_checks_the_address() -> None:
    created = create_target(url="https://example.com")
    response = client.patch(f"{URL}{created['id']}", json={"protocol": "icmp"})
    assert response.status_code == 422
    # Kontrole celu https nie pasują do ping, więc zmiana protokołu podaje też checks
    # (docs/api.md, pole checks); null przywraca domyślne, dla icmp pustą listę.
    changes = {"protocol": "icmp", "url": "example.com"}
    assert client.patch(f"{URL}{created['id']}", json=changes).status_code == 422
    response = client.patch(f"{URL}{created['id']}", json=changes | {"checks": None})
    assert response.status_code == 200
    assert response.json()["checks"] == []


def test_patch_target() -> None:
    created = create_target(url="https://old.example.com")
    response = client.patch(
        f"{URL}{created['id']}",
        json={"name": "  Nowa nazwa  ", "check_interval_seconds": 120, "min_interval_seconds": 20},
    )
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "Nowa nazwa"
    assert body["check_interval_seconds"] == 120
    assert body["min_interval_seconds"] == 20
    # Pola nieobjęte zmianą pozostają bez zmian.
    assert body["url"] == "https://old.example.com"
    assert body["max_interval_seconds"] == 600


@pytest.mark.parametrize(
    "changes",
    [
        {"name": None},
        {"name": "   "},
        {"url": None},
        {"url": "example.com"},  # zostaje protocol https
        {"protocol": "banan"},
        {"protocol": None},
        {"check_interval_seconds": 5},
        {"check_interval_seconds": None},
        {"check_interval_seconds": 3600},  # poza widełkami celu
        {"min_interval_seconds": 120},
        {"weight": 11},
        {"is_active": None},
    ],
)
def test_invalid_patch_is_rejected_and_changes_nothing(changes: dict) -> None:
    created = create_target()
    response = client.patch(f"{URL}{created['id']}", json=changes)
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert client.get(f"{URL}{created['id']}").json() == created


def test_patch_can_change_url_and_protocol_together() -> None:
    created = create_target()
    # Kontrole https nie pasują do tcp, więc przy zmianie protokołu podajemy nową listę.
    response = client.patch(
        f"{URL}{created['id']}",
        json={"url": "example.com:22", "protocol": "tcp", "checks": []},
    )
    assert response.status_code == 200
    assert response.json()["checks"] == []


def test_patch_without_checks_keeps_the_list() -> None:
    """docs/api.md, pole checks: zmiana adresu bez checks nie zmienia listy."""
    created = create_target(checks=["ssl", "content"])
    response = client.patch(f"{URL}{created['id']}", json={"url": "https://www.example.com"})
    assert response.status_code == 200
    assert response.json()["checks"] == ["ssl", "content"]


def test_patch_making_checks_invalid_is_rejected() -> None:
    """docs/api.md, pole checks: niepasująca lista po zmianie protokołu daje 422."""
    created = create_target(checks=["ssl", "content"])
    response = client.patch(
        f"{URL}{created['id']}", json={"protocol": "http", "url": "http://example.com"}
    )
    assert response.status_code == 422
    assert isinstance(response.json()["detail"], list)
    assert "ssl" in str(response.json()["detail"])
    assert client.get(f"{URL}{created['id']}").json() == created


def test_patch_to_ip_with_dns_is_rejected() -> None:
    created = create_target()
    response = client.patch(f"{URL}{created['id']}", json={"url": "https://192.168.1.32"})
    assert response.status_code == 422


def test_patch_checks_null_restores_defaults() -> None:
    created = create_target(checks=["content"])
    response = client.patch(f"{URL}{created['id']}", json={"checks": None})
    assert response.status_code == 200
    assert response.json()["checks"] == ["ssl", "headers", "content", "dns", "whois", "screenshot"]


def test_results_since_without_timezone_has_fastapi_error_format() -> None:
    created = create_target()
    response = client.get(f"{URL}{created['id']}/results", params={"since": "2026-11-05T12:00:00"})
    assert response.status_code == 422
    detail = response.json()["detail"]
    assert isinstance(detail, list)
    assert detail[0]["loc"] == ["query", "since"]


def test_delete_target() -> None:
    created = create_target()
    assert client.delete(f"{URL}{created['id']}").status_code == 204
    assert client.get(f"{URL}{created['id']}").status_code == 404


def test_list_is_ordered_by_creation_time() -> None:
    with SessionLocal() as db:
        for name, hour in (("nowszy", 12), ("starszy", 11)):
            db.add(
                Target(
                    name=name,
                    url="https://example.com",
                    created_at=datetime(2026, 11, 5, hour, tzinfo=UTC),
                )
            )
        db.commit()
    assert [t["name"] for t in client.get(URL).json()] == ["starszy", "nowszy"]


def test_target_not_found() -> None:
    url = f"{URL}00000000-0000-0000-0000-000000000000"
    for response in (client.get(url), client.patch(url, json={"name": "x"}), client.delete(url)):
        assert response.status_code == 404
        assert response.json() == {"detail": "Cel nie istnieje"}


def test_url_scheme_must_match_protocol() -> None:
    """Cel https z adresem http:// (i odwrotnie) to 422, a nie cel z kontrolą ssl bez TLS."""
    response = client.post(URL, json={"name": "Cel", "url": "http://example.com", "protocol": "https"})
    assert response.status_code == 422
    assert "https://" in str(response.json()["detail"])
    assert client.post(
        URL, json={"name": "Cel", "url": "https://example.com", "protocol": "http"}
    ).status_code == 422
    created = create_target(url="https://example.com")
    patch = client.patch(f"{URL}{created['id']}", json={"url": "http://example.com"})
    assert patch.status_code == 422
