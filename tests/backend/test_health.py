"""Testy szkieletu backendu."""

import os

# Hasło do bazy jest wymagane przy starcie aplikacji; w testach baza nie jest używana.
os.environ.setdefault("POSTGRES_PASSWORD", "test")

from app.main import app
from fastapi.testclient import TestClient

client = TestClient(app)


def test_health() -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"


def test_cors_does_not_allow_credentials_for_foreign_origin() -> None:
    response = client.get("/health", headers={"Origin": "https://zla-strona.example"})
    assert response.headers.get("access-control-allow-credentials") != "true"
