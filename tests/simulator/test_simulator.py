"""Testy symulatora awarii bez checkera: tryby, parametry i współbieżność."""

from __future__ import annotations

import asyncio
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from simulator.main import HEADER_NAMES, MAX_DELAY_S, SECURE_HEADERS, create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(default_mode="200", delay=0.05))


@pytest.mark.parametrize(("mode", "code"), [("200", 200), ("500", 500), ("delay", 200)])
def test_modes_by_query(client: TestClient, mode: str, code: int) -> None:
    assert client.get("/", params={"mode": mode}).status_code == code


def test_default_mode_from_settings() -> None:
    client = TestClient(create_app(default_mode="500", delay=0))
    assert client.get("/").status_code == 500


def test_default_mode_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIMULATOR_MODE", "500")
    monkeypatch.setenv("SIMULATOR_DELAY_SECONDS", "0.1")
    app = create_app()
    assert app.state.default_mode == "500"
    assert app.state.delay == 0.1


def test_invalid_delay_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIMULATOR_DELAY_SECONDS", str(MAX_DELAY_S + 1))
    with pytest.raises(ValueError):
        create_app()


def test_unknown_mode(client: TestClient) -> None:
    response = client.get("/", params={"mode": "teapot"})
    assert response.status_code == 400
    assert "delay" in response.text


@pytest.mark.parametrize("delay", ["-1", str(MAX_DELAY_S + 1), "abc"])
def test_delay_param_validation(client: TestClient, delay: str) -> None:
    assert client.get("/", params={"mode": "delay", "delay": delay}).status_code == 422


def test_delay_param_overrides_default(simulator_url: str) -> None:
    start = time.perf_counter()
    response = httpx.get(f"{simulator_url}/", params={"mode": "delay", "delay": 0.5})
    assert response.status_code == 200
    assert time.perf_counter() - start >= 0.5


def test_drop_breaks_connection(simulator_url: str) -> None:
    with pytest.raises(httpx.RemoteProtocolError):
        httpx.get(f"{simulator_url}/", params={"mode": "drop"})


def test_delay_does_not_block_other_requests(simulator_url: str) -> None:
    # Pula wątków Starlette ma 40 wątków. Przy time.sleep 100 równoległych opóźnień
    # po 1 s zajęłoby co najmniej 3 s, a przy asyncio.sleep kończą się razem po ok. 1 s.
    async def run() -> float:
        limits = httpx.Limits(max_connections=200)
        async with httpx.AsyncClient(limits=limits, timeout=10) as client:
            start = time.perf_counter()
            slow = [
                client.get(f"{simulator_url}/", params={"mode": "delay", "delay": 1.0})
                for _ in range(100)
            ]
            responses = await asyncio.gather(*slow)
            assert all(r.status_code == 200 for r in responses)
            return time.perf_counter() - start

    assert asyncio.run(run()) < 2.5


def test_fast_request_answers_during_delay(simulator_url: str) -> None:
    async def run() -> float:
        async with httpx.AsyncClient(timeout=10) as client:
            slow = asyncio.create_task(
                client.get(f"{simulator_url}/", params={"mode": "delay", "delay": 1.0})
            )
            await asyncio.sleep(0.1)
            start = time.perf_counter()
            fast = await client.get(f"{simulator_url}/", params={"mode": "200"})
            elapsed = time.perf_counter() - start
            assert fast.status_code == 200
            assert (await slow).status_code == 200
            return elapsed

    assert asyncio.run(run()) < 0.5


def test_invalid_default_mode() -> None:
    with pytest.raises(ValueError):
        create_app(default_mode="teapot", delay=0)


# --- wiele celów i endpoint administracyjny ---


def test_unknown_target_uses_default_mode() -> None:
    client = TestClient(create_app(default_mode="500", delay=0))
    assert client.get("/t/sim-001").status_code == 500


def test_targets_are_independent(client: TestClient) -> None:
    assert client.put("/admin/targets/a", json={"mode": "500"}).status_code == 200
    assert client.get("/t/a").status_code == 500
    assert client.get("/t/b").status_code == 200
    # Tryb jednego celu nie zmienia trybu domyślnego ani strony głównej.
    assert client.get("/").status_code == 200


def test_change_mode_at_runtime(client: TestClient) -> None:
    for mode, code in [("500", 500), ("200", 200), ("500", 500)]:
        client.put("/admin/targets/demo", json={"mode": mode})
        assert client.get("/t/demo").status_code == code


def test_query_overrides_target_mode(client: TestClient) -> None:
    client.put("/admin/targets/a", json={"mode": "500"})
    assert client.get("/t/a", params={"mode": "200"}).status_code == 200


def test_target_delay(client: TestClient) -> None:
    client.put("/admin/targets/slow", json={"mode": "delay", "delay": 0.3})
    start = time.perf_counter()
    assert client.get("/t/slow").status_code == 200
    assert time.perf_counter() - start >= 0.3
    listed = client.get("/admin/targets").json()["targets"]["slow"]
    assert listed == {"mode": "delay", "delay": 0.3}


def test_list_and_reset_targets(client: TestClient) -> None:
    client.put("/admin/targets/a", json={"mode": "500"})
    body = client.get("/admin/targets").json()
    assert body["default_mode"] == "200"
    assert body["targets"] == {"a": {"mode": "500"}}
    assert client.delete("/admin/targets/a").status_code == 204
    assert client.get("/t/a").status_code == 200
    assert client.delete("/admin/targets/a").status_code == 204
    assert client.get("/admin/targets").json()["targets"] == {}


def test_bulk_update(client: TestClient) -> None:
    response = client.put("/admin/targets", json={"x": {"mode": "500"}, "y": {"mode": "drop"}})
    assert response.json() == {"updated": ["x", "y"]}
    assert client.get("/t/x").status_code == 500
    assert set(client.get("/admin/targets").json()["targets"]) == {"x", "y"}


@pytest.mark.parametrize(
    "body",
    [{"mode": "teapot"}, {"mode": "delay", "delay": -1}, {"mode": "200", "extra": 1}],
)
def test_invalid_target_config(client: TestClient, body: dict) -> None:
    assert client.put("/admin/targets/a", json=body).status_code == 422


@pytest.mark.parametrize("target_id", ["Duze", "-a", "a_b", "a" * 65])
def test_invalid_target_id(client: TestClient, target_id: str) -> None:
    assert client.get(f"/t/{target_id}").status_code == 422
    assert client.put(f"/admin/targets/{target_id}", json={"mode": "200"}).status_code == 422
    assert client.put("/admin/targets", json={target_id: {"mode": "200"}}).status_code == 422


def test_target_limit(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("simulator.main.MAX_TARGETS", 2)
    assert client.put("/admin/targets", json={"a": {}, "b": {}}).status_code == 200
    # Zmiana istniejącego celu nie liczy się jako nowy cel.
    assert client.put("/admin/targets/a", json={"mode": "500"}).status_code == 200
    assert client.put("/admin/targets/c", json={"mode": "500"}).status_code == 409
    assert client.put("/admin/targets", json={"c": {}}).status_code == 409


def test_health(client: TestClient) -> None:
    client.put("/admin/targets/a", json={"mode": "500"})
    assert client.get("/health").json() == {"status": "ok", "targets": 1}


# --- token administratora ---


def test_admin_without_token_configured(client: TestClient) -> None:
    assert client.get("/admin/targets").status_code == 200


def test_admin_token_required_when_set() -> None:
    client = TestClient(create_app(delay=0, admin_token="sekret"))
    assert client.get("/admin/targets").status_code == 401
    assert client.put("/admin/targets/a", json={"mode": "500"}).status_code == 401
    bad = {"X-Admin-Token": "zly"}
    assert client.put("/admin/targets/a", json={"mode": "500"}, headers=bad).status_code == 401
    good = {"X-Admin-Token": "sekret"}
    assert client.put("/admin/targets/a", json={"mode": "500"}, headers=good).status_code == 200
    # Same cele i /health nie wymagają tokenu, bo odpytuje je checker.
    assert client.get("/t/a").status_code == 500
    assert client.get("/health").status_code == 200


def test_admin_token_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SIMULATOR_ADMIN_TOKEN", "z-env")
    client = TestClient(create_app(delay=0))
    assert client.get("/admin/targets").status_code == 401
    assert client.get("/admin/targets", headers={"X-Admin-Token": "z-env"}).status_code == 200


# --- flap i okno awarii (sztuczny zegar, testy nie czekają) ---


class FakeClock:
    def __init__(self, now: float = 1_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def clock(client: TestClient) -> FakeClock:
    fake = FakeClock()
    client.app.state.clock = fake
    return fake


def test_flap_alternates(client: TestClient, clock: FakeClock) -> None:
    client.put("/admin/targets/f", json={"mode": "flap", "period": 10})
    codes = []
    for offset in [0, 9.9, 10, 19.9, 20, 35]:
        clock.now = 1_000_000.0 + offset
        codes.append(client.get("/t/f").status_code)
    assert codes == [200, 200, 500, 500, 200, 500]


def test_flap_default_period_and_fail_mode(client: TestClient, clock: FakeClock) -> None:
    client.put("/admin/targets/f", json={"mode": "flap", "fail_mode": "drop"})
    clock.now += 29
    assert client.get("/t/f").status_code == 200
    clock.now += 2
    with pytest.raises(ConnectionAbortedError):
        client.get("/t/f")


def test_flap_phase_restarts_when_mode_set_again(client: TestClient, clock: FakeClock) -> None:
    client.put("/admin/targets/f", json={"mode": "flap", "period": 10})
    clock.now += 15
    assert client.get("/t/f").status_code == 500
    client.put("/admin/targets/f", json={"mode": "flap", "period": 10})
    assert client.get("/t/f").status_code == 200


def test_window_relative(client: TestClient, clock: FakeClock) -> None:
    start = clock.now
    client.put("/admin/targets/w", json={"mode": "window", "start_in": 60, "duration": 30})
    expected = {0: 200, 59.9: 200, 60: 500, 89.9: 500, 90: 200, 500: 200}
    for offset, code in expected.items():
        clock.now = start + offset
        assert client.get("/t/w").status_code == code, offset
    # Okno względne jest zapisane jako bezwzględne, liczone od chwili ustawienia.
    listed = client.get("/admin/targets").json()["targets"]["w"]
    assert set(listed) == {"mode", "start", "end"}


def test_window_absolute_with_fail_mode(client: TestClient, clock: FakeClock) -> None:
    clock.now = 1_800_000_000.0  # 2027-01-15T08:00:00Z
    body = {
        "mode": "window",
        "start": "2027-01-15T08:00:00Z",
        "end": "2027-01-15T08:01:00Z",
        "fail_mode": "delay",
        "delay": 0.2,
    }
    assert client.put("/admin/targets/w", json=body).status_code == 200
    start = time.perf_counter()
    assert client.get("/t/w").status_code == 200
    assert time.perf_counter() - start >= 0.2
    clock.now += 60
    start = time.perf_counter()
    assert client.get("/t/w").status_code == 200
    assert time.perf_counter() - start < 0.2


@pytest.mark.parametrize(
    "body",
    [
        {"mode": "window"},
        {"mode": "window", "start": "2027-01-15T08:00:00Z"},
        {"mode": "window", "start": "2027-01-15T08:01:00Z", "end": "2027-01-15T08:00:00Z"},
        {"mode": "window", "start": "2027-01-15T08:00:00", "end": "2027-01-15T08:01:00"},
        {
            "mode": "window",
            "start": "2027-01-15T08:00:00Z",
            "end": "2027-01-15T08:01:00Z",
            "duration": 10,
        },
        {"mode": "window", "start_in": 10},
        {"mode": "500", "duration": 10},
        {"mode": "500", "period": 10},
        {"mode": "200", "fail_mode": "500"},
        {"mode": "flap", "period": 0},
        {"mode": "flap", "fail_mode": "200"},
        {"mode": "flap", "fail_mode": "flap"},
    ],
)
def test_invalid_flap_window_config(client: TestClient, body: dict) -> None:
    assert client.put("/admin/targets/x", json=body).status_code == 422


@pytest.mark.parametrize("mode", ["flap", "window"])
def test_stateful_modes_not_allowed_in_query(client: TestClient, mode: str) -> None:
    assert client.get("/", params={"mode": mode}).status_code == 400
    assert client.get("/t/a", params={"mode": mode}).status_code == 400


def test_stateful_mode_not_allowed_as_default() -> None:
    with pytest.raises(ValueError):
        create_app(default_mode="flap", delay=0)


# --- zestaw celów z pliku (targets.demo.json) ---


def test_demo_targets_file_loaded() -> None:
    from simulator.simctl import DEMO_FILE

    client = TestClient(create_app(delay=0, targets_file=str(DEMO_FILE)))
    targets = client.get("/admin/targets").json()["targets"]
    assert set(targets) == {
        "demo-ok",
        "demo-500",
        "demo-slow",
        "demo-drop",
        "demo-flap",
        "demo-window",
        "demo-tresc",
        "demo-naglowki",
    }
    assert client.get("/t/demo-ok").status_code == 200
    # Cele certyfikatów (simctl register --certs) nie są w pliku, działają w trybie domyślnym.
    assert client.get("/t/demo-cert").status_code == 200
    assert client.get("/t/demo-500").status_code == 500
    assert "Serwis testowy" in client.get("/t/demo-tresc").text
    secure = client.get("/t/demo-naglowki").headers
    assert all(secure[name] == value for name, value in SECURE_HEADERS.items())
    # flap i window zmieniają stan i wysyłałyby alerty po deployu, więc startują w trybie 200.
    for target_id in ("demo-flap", "demo-window"):
        assert targets[target_id] == {"mode": "200"}
        assert client.get(f"/t/{target_id}").status_code == 200


def test_targets_file_from_env(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "targets.json"
    path.write_text('{"x": {"mode": "500"}}', encoding="utf-8")
    monkeypatch.setenv("SIMULATOR_TARGETS_FILE", str(path))
    assert TestClient(create_app(delay=0)).get("/t/x").status_code == 500


@pytest.mark.parametrize(
    "content", ['{"x": {"mode": "teapot"}}', '{"Zle_ID": {"mode": "200"}}', "nie json"]
)
def test_invalid_targets_file(tmp_path, content: str) -> None:
    path = tmp_path / "targets.json"
    path.write_text(content, encoding="utf-8")
    with pytest.raises(ValueError):
        create_app(delay=0, targets_file=str(path))


# --- treść i nagłówki celu ---


def test_root_and_health_unchanged(client: TestClient) -> None:
    # Strona główna symulatora odpowiada „OK”.
    root = client.get("/")
    assert root.text == "OK"
    assert not set(HEADER_NAMES) & set(root.headers)
    assert client.get("/health").json() == {"status": "ok", "targets": 0}


def test_target_200_is_html_page(client: TestClient) -> None:
    response = client.get("/t/a")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>Serwis testowy CSIRT</title>" in response.text
    assert not set(HEADER_NAMES) & set(response.headers)


def test_target_other_modes_unchanged(client: TestClient) -> None:
    client.put("/admin/targets/a", json={"mode": "500", "content": "defaced"})
    assert client.get("/t/a").text == "Internal Server Error"
    client.put("/admin/targets/a", json={"mode": "delay", "delay": 0})
    assert client.get("/t/a").text == "Delayed OK"


def test_defaced_page_differs(client: TestClient) -> None:
    normal = client.get("/t/a").text
    client.patch("/admin/targets/a", json={"content": "defaced"})
    defaced = client.get("/t/a").text
    assert defaced != normal
    assert "STRONA PODMIENIONA" in defaced
    assert "#c40000" in defaced
    assert "Serwis testowy" not in defaced
    client.patch("/admin/targets/a", json={"content": "normal"})
    assert client.get("/t/a").text == normal


@pytest.mark.parametrize(
    ("setting", "expected"),
    [
        ("secure", SECURE_HEADERS),
        ("none", {}),
        (["server", "x-frame-options"], {"x-frame-options": "DENY", "server": "uptime-simulator"}),
        ([], {}),
    ],
)
def test_target_headers(client: TestClient, setting, expected: dict) -> None:
    client.put("/admin/targets/a", json={"mode": "200", "headers": setting})
    response = client.get("/t/a")
    present = {name: response.headers[name] for name in HEADER_NAMES if name in response.headers}
    assert present == expected


def test_headers_also_on_error_and_query_mode(client: TestClient) -> None:
    client.put("/admin/targets/a", json={"mode": "200", "headers": "secure"})
    response = client.get("/t/a", params={"mode": "500"})
    assert response.status_code == 500
    assert response.headers["x-frame-options"] == "DENY"


def test_headers_list_normalized(client: TestClient) -> None:
    body = {"mode": "200", "headers": ["server", "x-frame-options", "server"]}
    assert client.put("/admin/targets/a", json=body).json()["headers"] == [
        "x-frame-options",
        "server",
    ]


def test_patch_keeps_mode_and_flap_phase(client: TestClient, clock: FakeClock) -> None:
    client.put("/admin/targets/f", json={"mode": "flap", "period": 10})
    clock.now += 15
    assert client.get("/t/f").status_code == 500
    response = client.patch("/admin/targets/f", json={"content": "defaced"})
    assert response.json() == {"id": "f", "mode": "flap", "period": 10, "content": "defaced"}
    # Faza nie zaczęła się od nowa: nadal awaria.
    assert client.get("/t/f").status_code == 500
    clock.now += 10
    assert "STRONA PODMIENIONA" in client.get("/t/f").text


def test_patch_with_mode_restarts_and_keeps_content(client: TestClient, clock: FakeClock) -> None:
    client.put("/admin/targets/f", json={"mode": "flap", "period": 10, "headers": "secure"})
    clock.now += 15
    response = client.patch("/admin/targets/f", json={"mode": "200"})
    assert response.json() == {"id": "f", "mode": "200", "headers": "secure"}
    client.patch("/admin/targets/f", json={"mode": "flap", "period": 10})
    assert client.get("/t/f").status_code == 200


def test_patch_unknown_target_and_limit(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.patch("/admin/targets/n", json={"headers": "secure"}).json() == {
        "id": "n",
        "mode": "200",
        "headers": "secure",
    }
    monkeypatch.setattr("simulator.main.MAX_TARGETS", 1)
    assert client.patch("/admin/targets/n", json={"headers": "none"}).status_code == 200
    assert client.patch("/admin/targets/m", json={"headers": "none"}).status_code == 409


def test_put_resets_content_and_headers(client: TestClient) -> None:
    client.put("/admin/targets/a", json={"mode": "200", "content": "defaced", "headers": "secure"})
    client.put("/admin/targets/a", json={"mode": "200"})
    assert client.get("/admin/targets").json()["targets"]["a"] == {"mode": "200"}
    assert "Serwis testowy" in client.get("/t/a").text


@pytest.mark.parametrize(
    "body",
    [
        {"content": "x"},
        {"headers": ["x-foo"]},
        {"headers": "all"},
        {"headers": "Server"},
        {"mode": "500", "period": 10},
        {"extra": 1},
    ],
)
def test_invalid_content_and_headers(client: TestClient, body: dict) -> None:
    assert client.patch("/admin/targets/a", json=body).status_code == 422
    assert client.put("/admin/targets/a", json={"mode": "200", **body}).status_code == 422
    assert client.get("/admin/targets").json()["targets"] == {}
