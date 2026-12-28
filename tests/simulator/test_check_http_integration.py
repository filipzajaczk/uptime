"""Testy integracyjne: checker (check_http) sprawdza prawdziwy serwer symulatora.

Kod checkera jest tylko wywoływany, bez zmian. Serwer działa na 127.0.0.1, a opóźnienia
są krótkie (dziesiąte części sekundy), żeby testy w CI trwały kilka sekund.
"""

from __future__ import annotations

import httpx
import pytest

from checker.availability import ErrorType, check_http


def test_mode_200(simulator_url: str) -> None:
    result = check_http(f"{simulator_url}/?mode=200", timeout=2)
    assert result.ok
    assert result.status_code == 200
    assert result.error_type is None


def test_mode_500(simulator_url: str) -> None:
    result = check_http(f"{simulator_url}/?mode=500", timeout=2)
    assert not result.ok
    assert result.status_code == 500
    assert result.error_type is ErrorType.HTTP_5XX


@pytest.mark.parametrize(
    ("delay", "timeout", "expect_ok"),
    [
        (0.2, 2.0, True),  # opóźnienie mieści się w limicie checkera
        (1.0, 0.3, False),  # opóźnienie dłuższe niż limit, czyli timeout
    ],
)
def test_mode_delay_against_timeout(
    simulator_url: str, delay: float, timeout: float, expect_ok: bool
) -> None:
    result = check_http(f"{simulator_url}/?mode=delay&delay={delay}", timeout=timeout)
    if expect_ok:
        assert result.ok
        assert result.status_code == 200
        assert result.response_time_ms >= delay * 1000
    else:
        assert not result.ok
        assert result.status_code is None
        assert result.error_type is ErrorType.TIMEOUT
        # Checker przerywa po swoim limicie, nie czeka na koniec opóźnienia.
        assert result.response_time_ms < delay * 1000


def test_mode_delay_uses_default_from_settings(live_simulator) -> None:
    # Opóźnienie domyślne (SIMULATOR_DELAY_SECONDS) bez parametru w URL.
    url = live_simulator(delay=0.5).url
    assert check_http(f"{url}/?mode=delay", timeout=0.2).error_type is ErrorType.TIMEOUT
    assert check_http(f"{url}/?mode=delay", timeout=2).ok


def test_mode_drop(simulator_url: str) -> None:
    result = check_http(f"{simulator_url}/?mode=drop", timeout=2)
    assert not result.ok
    # Nagłówki 200 przyszły, ale odpowiedź się urwała, więc checker nie ma kodu odpowiedzi.
    assert result.status_code is None
    # Checker nie ma osobnego typu na zerwane połączenie (httpx.RemoteProtocolError),
    # więc klasyfikuje je jako "other". Gdy taki typ powstanie, wystarczy zmienić tę asercję.
    assert result.error_type is ErrorType.OTHER
    assert result.error_message


# --- wiele celów: tryb zmieniany w trakcie działania ---


def test_target_mode_switch_seen_by_checker(simulator_url: str) -> None:
    admin = f"{simulator_url}/admin/targets/demo"
    url = f"{simulator_url}/t/demo"
    assert check_http(url, timeout=2).ok

    httpx.put(admin, json={"mode": "500"}).raise_for_status()
    assert check_http(url, timeout=2).error_type is ErrorType.HTTP_5XX

    httpx.put(admin, json={"mode": "delay", "delay": 1.0}).raise_for_status()
    assert check_http(url, timeout=0.3).error_type is ErrorType.TIMEOUT

    httpx.put(admin, json={"mode": "drop"}).raise_for_status()
    assert check_http(url, timeout=2).error_type is ErrorType.OTHER

    httpx.delete(admin).raise_for_status()
    assert check_http(url, timeout=2).ok


def test_flap_and_window_seen_by_checker(live_simulator) -> None:
    server = live_simulator()
    now = [1_000_000.0]
    server.app.state.clock = lambda: now[0]

    httpx.put(
        f"{server.url}/admin/targets/f", json={"mode": "flap", "period": 10}
    ).raise_for_status()
    window = {"mode": "window", "start_in": 5, "duration": 10, "fail_mode": "drop"}
    httpx.put(f"{server.url}/admin/targets/w", json=window).raise_for_status()

    def check(target_id: str) -> ErrorType | None:
        return check_http(f"{server.url}/t/{target_id}", timeout=2).error_type

    assert (check("f"), check("w")) == (None, None)
    now[0] += 6
    assert (check("f"), check("w")) == (None, ErrorType.OTHER)
    now[0] += 6
    assert (check("f"), check("w")) == (ErrorType.HTTP_5XX, ErrorType.OTHER)
    now[0] += 6
    assert (check("f"), check("w")) == (ErrorType.HTTP_5XX, None)
    now[0] += 6
    assert (check("f"), check("w")) == (None, None)
