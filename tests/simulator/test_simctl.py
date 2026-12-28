"""Testy skryptu simctl: rejestracja celów w backendzie i sterowanie symulatorem.

Backend udaje lokalny serwer HTTP w pamięci. Treść POST sprawdzamy schematem backendu
(TargetCreate), żeby skrypt nie rozjechał się z API. Symulator to prawdziwy serwer
na 127.0.0.1 z fixture live_simulator.
"""

from __future__ import annotations

import json
import threading
import urllib.parse
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from app.schemas.target import TargetCreate
from pydantic import ValidationError

from checker.availability import ErrorType, check_http
from checker.checks.content import check_content
from checker.checks.headers import check_headers
from simulator import simctl


class FakeBackend:
    """Minimalne /api/v1/targets/ (GET ze stronicowaniem, POST) w pamięci."""

    def __init__(self) -> None:
        self.targets: list[dict] = []
        self.posts = 0
        backend = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                parts = urllib.parse.urlsplit(self.path)
                assert parts.path == "/api/v1/targets/"
                query = urllib.parse.parse_qs(parts.query)
                skip, limit = int(query["skip"][0]), int(query["limit"][0])
                self._send(200, backend.targets[skip : skip + limit])

            def do_POST(self) -> None:
                assert self.path == "/api/v1/targets/"
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                try:
                    TargetCreate(**body)  # ten sam schemat co w backendzie
                except ValidationError as exc:
                    self._send(422, {"detail": exc.errors(include_url=False)})
                    return
                backend.posts += 1
                target = {"id": f"id-{len(backend.targets)}", **body}
                backend.targets.append(target)
                self._send(201, target)

            def _send(self, code: int, payload: object) -> None:
                data = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, format: str, *args) -> None:
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


@pytest.fixture
def backend() -> Iterator[FakeBackend]:
    fake = FakeBackend()
    yield fake
    fake.close()


@pytest.fixture(autouse=True)
def no_token(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SIMULATOR_ADMIN_TOKEN", raising=False)


def run(*argv: str) -> int:
    return simctl.main(list(argv))


# --- bezpieczeństwo ---


@pytest.mark.parametrize(
    "url",
    ["http://example.com", "http://192.168.1.31:8000", "ftp://127.0.0.1", "http://203.0.113.10"],
)
def test_rejects_simulator_outside_vm2(url: str, backend: FakeBackend, capsys) -> None:
    assert run("--sim", url, "register", "--api", backend.url, "--count", "1") == 1
    assert "VM2" in capsys.readouterr().err
    assert backend.posts == 0


def test_accepts_vm2_and_localhost() -> None:
    assert simctl.check_sim_url("http://192.168.1.32/") == "http://192.168.1.32"
    assert simctl.check_sim_url("http://localhost:8000") == "http://localhost:8000"


# --- register ---


def test_register_count(backend: FakeBackend, capsys) -> None:
    sim = "http://192.168.1.32"
    assert (
        run(
            "--sim",
            sim,
            "register",
            "--api",
            backend.url,
            "--count",
            "3",
            "--interval",
            "30",
            "--weight",
            "7",
        )
        == 0
    )
    assert [t["url"] for t in backend.targets] == [
        f"{sim}/t/sim-001",
        f"{sim}/t/sim-002",
        f"{sim}/t/sim-003",
    ]
    assert backend.targets[0]["protocol"] == "http"
    assert backend.targets[0]["check_interval_seconds"] == 30
    assert backend.targets[0]["weight"] == 7
    assert capsys.readouterr().out.count("dodano") == 3


def test_register_is_idempotent(backend: FakeBackend, monkeypatch: pytest.MonkeyPatch) -> None:
    # Mała strona sprawdza, że skrypt czyta wszystkie strony listy celów.
    monkeypatch.setattr(simctl, "PAGE_SIZE", 2)
    args = ("--sim", "http://192.168.1.32", "register", "--api", backend.url, "--count", "5")
    assert run(*args) == 0
    assert run(*args) == 0
    assert backend.posts == 5


def test_register_dry_run(backend: FakeBackend, capsys) -> None:
    assert run("register", "--api", backend.url, "--demo", "--apply-modes", "--dry-run") == 0
    assert backend.posts == 0
    out = capsys.readouterr().out
    assert "http://192.168.1.32/t/demo-ok" in out
    assert "ustawiłbym tryby demo" in out


@pytest.mark.parametrize(
    "extra",
    [["--interval", "5"], ["--weight", "11"], ["--count", "0"], ["--count", "1001"]],
)
def test_register_rejects_out_of_range_args(backend: FakeBackend, capsys, extra) -> None:
    argv = ["register", "--api", backend.url, *extra]
    if "--count" not in extra:
        argv += ["--count", "1"]
    assert run(*argv) == 1
    assert "zakresie" in capsys.readouterr().err
    assert backend.posts == 0


def test_register_reports_backend_validation_error(
    backend: FakeBackend, monkeypatch: pytest.MonkeyPatch, capsys
) -> None:
    # Gdyby lokalne granice rozjechały się z backendem, błąd 422 i tak trafi do użytkownika.
    monkeypatch.setattr(simctl, "MIN_INTERVAL_S", 1)
    assert run("register", "--api", backend.url, "--count", "1", "--interval", "5") == 1
    assert "422" in capsys.readouterr().err
    assert backend.posts == 0


def test_register_demo_applies_modes(backend: FakeBackend, live_simulator) -> None:
    sim = live_simulator().url
    assert run("--sim", sim, "register", "--api", backend.url, "--demo", "--apply-modes") == 0
    assert {t["url"] for t in backend.targets} == {f"{sim}/t/{tid}" for tid in simctl.load_demo()}
    assert check_http(f"{sim}/t/demo-500", timeout=2).error_type is ErrorType.HTTP_5XX
    assert check_http(f"{sim}/t/demo-ok", timeout=2).ok


def test_unreachable_backend(capsys) -> None:
    assert run("register", "--api", "http://127.0.0.1:9", "--count", "1") == 1
    assert "brak połączenia" in capsys.readouterr().err


# --- mode, reset, list ---


def test_mode_switch_one_command(live_simulator, capsys) -> None:
    sim = live_simulator().url
    url = f"{sim}/t/demo-ok"
    assert run("--sim", sim, "mode", "demo-ok", "500") == 0
    assert check_http(url, timeout=2).error_type is ErrorType.HTTP_5XX
    assert run("--sim", sim, "mode", "demo-ok", "200") == 0
    assert check_http(url, timeout=2).ok
    assert (
        run("--sim", sim, "mode", "demo-ok", "flap", "--period", "30", "--fail-mode", "drop") == 0
    )
    assert (
        run("--sim", sim, "mode", "demo-ok", "window", "--start-in", "0", "--duration", "60") == 0
    )
    assert check_http(url, timeout=2).error_type is ErrorType.HTTP_5XX
    assert run("--sim", sim, "reset", "demo-ok") == 0
    assert check_http(url, timeout=2).ok

    capsys.readouterr()
    assert run("--sim", sim, "mode", "demo-ok", "delay", "--delay", "0.1") == 0
    assert json.loads(capsys.readouterr().out) == {"id": "demo-ok", "mode": "delay", "delay": 0.1}
    assert run("--sim", sim, "list") == 0
    assert json.loads(capsys.readouterr().out)["targets"] == {
        "demo-ok": {"mode": "delay", "delay": 0.1}
    }


def test_mode_keeps_content_and_headers(live_simulator, capsys) -> None:
    """Awaria celu na pokazie nie cofa podmienionej treści ani nagłówków."""
    sim = live_simulator().url
    assert run("--sim", sim, "content", "demo-x", "defaced") == 0
    assert run("--sim", sim, "headers", "demo-x", "secure") == 0
    assert run("--sim", sim, "mode", "demo-x", "500") == 0
    assert run("--sim", sim, "mode", "demo-x", "200") == 0
    capsys.readouterr()
    assert run("--sim", sim, "list") == 0
    target = json.loads(capsys.readouterr().out)["targets"]["demo-x"]
    assert target == {"mode": "200", "content": "defaced", "headers": "secure"}
    assert check_headers(f"{sim}/t/demo-x", timeout=2).data["missing"] == []


def test_mode_invalid_combination(live_simulator, capsys) -> None:
    sim = live_simulator().url
    assert run("--sim", sim, "mode", "demo-ok", "500", "--period", "10") == 1
    assert "422" in capsys.readouterr().err


def test_mode_uses_token_from_env(live_simulator, monkeypatch, capsys) -> None:
    sim = live_simulator(admin_token="sekret").url
    assert run("--sim", sim, "mode", "a", "500") == 1
    assert "401" in capsys.readouterr().err
    monkeypatch.setenv("SIMULATOR_ADMIN_TOKEN", "sekret")
    assert run("--sim", sim, "mode", "a", "500") == 0


# --- content, headers ---


def test_content_and_headers_one_command(live_simulator, capsys) -> None:
    sim = live_simulator().url
    url = f"{sim}/t/demo-tresc"
    assert run("--sim", sim, "mode", "demo-tresc", "flap", "--period", "30") == 0
    assert run("--sim", sim, "content", "demo-tresc", "defaced") == 0
    assert "STRONA PODMIENIONA" in check_content(url, timeout=2).data["text"]
    assert run("--sim", sim, "headers", "demo-tresc", "secure") == 0
    assert check_headers(url, timeout=2).data["missing"] == []
    assert run("--sim", sim, "headers", "demo-tresc", "X-Frame-Options, server") == 0
    assert check_headers(url, timeout=2).data["headers"]["x-frame-options"] == "DENY"

    capsys.readouterr()
    assert run("--sim", sim, "headers", "demo-tresc", "none") == 0
    # Tryb i jego parametry zostają, zmienia się tylko podane pole.
    assert json.loads(capsys.readouterr().out) == {
        "id": "demo-tresc",
        "mode": "flap",
        "period": 30,
        "content": "defaced",
        "headers": "none",
    }
    assert run("--sim", sim, "content", "demo-tresc", "normal") == 0
    assert check_content(url, timeout=2).data["text"].startswith("Serwis testowy")


@pytest.mark.parametrize("value", ["x-foo", "secure,x-foo", ","])
def test_headers_rejects_unknown_names(value: str, capsys) -> None:
    # Błąd zgłasza sam skrypt, zanim połączy się z symulatorem.
    assert run("--sim", "http://127.0.0.1:9", "headers", "a", value) == 1
    assert "nieznane nagłówki" in capsys.readouterr().err


def test_register_demo_applies_headers(backend: FakeBackend, live_simulator) -> None:
    sim = live_simulator().url
    assert run("--sim", sim, "register", "--api", backend.url, "--demo", "--apply-modes") == 0
    assert check_headers(f"{sim}/t/demo-naglowki", timeout=2).data["missing"] == []
    assert check_content(f"{sim}/t/demo-tresc", timeout=2).ok


# --- cert, certs ---


def test_cert_one_command(live_https, capsys) -> None:
    sim = live_https.url
    endpoints = live_https.app.state.certs
    before = endpoints["valid"].cert.serial_number
    assert run("--sim", sim, "cert", "valid") == 0
    result = json.loads(capsys.readouterr().out)
    assert endpoints["valid"].cert.serial_number != before
    assert result["serial"] == format(endpoints["valid"].cert.serial_number, "x")
    assert result["days"] == 365

    assert run("--sim", sim, "cert", "expiring", "--days", "3") == 0
    assert json.loads(capsys.readouterr().out)["days"] == 3
    # Bez --days nowy numer seryjny, ale ta sama ważność co ostatnio.
    assert run("--sim", sim, "cert", "expiring") == 0
    assert json.loads(capsys.readouterr().out)["days"] == 3

    assert run("--sim", sim, "certs") == 0
    listed = json.loads(capsys.readouterr().out)
    assert set(listed) == {"valid", "expiring", "expired"}
    assert listed["expiring"]["days"] == 3


def test_cert_errors(live_https, simulator_url: str, capsys) -> None:
    assert run("--sim", live_https.url, "cert", "valid", "--days", "5000") == 1
    assert "422" in capsys.readouterr().err
    # Symulator bez SIMULATOR_CA_DIR: HTTPS wyłączony.
    assert run("--sim", simulator_url, "certs") == 1
    assert "409" in capsys.readouterr().err


def test_register_certs(backend: FakeBackend, capsys) -> None:
    args = ("--sim", "http://192.168.1.32", "register", "--api", backend.url, "--certs")
    assert run(*args) == 0
    assert [(t["url"], t["checks"]) for t in backend.targets] == [
        ("https://192.168.1.32/t/demo-cert", ["ssl"]),
        ("https://192.168.1.32:8444/t/demo-cert", ["ssl"]),
        ("https://192.168.1.32:8445/t/demo-cert", ["ssl"]),
    ]
    assert backend.targets[1]["name"] == "Symulator HTTPS, certyfikat wygasający"
    assert all(t["protocol"] == "https" for t in backend.targets)
    # Drugi raz nic nie dodaje, jak przy --demo.
    assert run(*args) == 0
    assert backend.posts == 3
    assert capsys.readouterr().out.count("pominięto") == 3


def test_register_certs_local_ports(backend: FakeBackend) -> None:
    sim = "http://127.0.0.1:8000"
    args = ("--sim", sim, "register", "--api", backend.url, "--certs", "--https-ports", "8443,8444,8445")
    assert run(*args) == 0
    assert backend.targets[0]["url"] == "https://127.0.0.1:8443/t/demo-cert"
    assert run("--sim", sim, "register", "--api", backend.url, "--certs", "--https-ports", "8443") == 1
