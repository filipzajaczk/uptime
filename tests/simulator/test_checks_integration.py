"""Testy integracyjne: kontrole okresowe checkera (content, headers) na prawdziwym symulatorze.

Kod checkera jest tylko wywoływany, bez zmian. Serwer działa na 127.0.0.1.
"""

from __future__ import annotations

import httpx

from checker.checks.content import check_content
from checker.checks.headers import SECURITY_HEADERS, check_headers
from simulator.main import HEADER_NAMES, SECURE_HEADERS


def test_header_names_match_checker() -> None:
    assert HEADER_NAMES == SECURITY_HEADERS


def test_content_change_seen_by_checker(simulator_url: str) -> None:
    url = f"{simulator_url}/t/strona"
    before = check_content(url, timeout=2)
    assert before.ok
    assert before.data["text"].startswith("Serwis testowy CSIRT")

    admin = f"{simulator_url}/admin/targets/strona"
    httpx.patch(admin, json={"content": "defaced"}).raise_for_status()
    after = check_content(url, timeout=2)
    assert after.ok
    assert "STRONA PODMIENIONA" in after.data["text"]
    assert after.hash != before.hash

    httpx.patch(admin, json={"content": "normal"}).raise_for_status()
    assert check_content(url, timeout=2).hash == before.hash


def test_headers_change_seen_by_checker(simulator_url: str) -> None:
    url = f"{simulator_url}/t/naglowki"
    admin = f"{simulator_url}/admin/targets/naglowki"

    # Cel bez ustawień nie ma żadnego z nagłówków, także server (uvicorn bez server_header).
    none = check_headers(url, timeout=2)
    assert none.ok
    assert none.data["missing"] == sorted(SECURITY_HEADERS)

    httpx.patch(admin, json={"headers": "secure"}).raise_for_status()
    secure = check_headers(url, timeout=2)
    assert secure.data["missing"] == []
    assert secure.data["headers"] == SECURE_HEADERS
    assert secure.hash != none.hash

    httpx.patch(admin, json={"headers": ["x-frame-options"]}).raise_for_status()
    one = check_headers(url, timeout=2)
    assert one.data["headers"]["x-frame-options"] == "DENY"
    assert one.data["missing"] == sorted(set(SECURITY_HEADERS) - {"x-frame-options"})
