"""Testy workera sprawdzeń na lokalnym serwerze udającym API z docs/api.md."""

from __future__ import annotations

import json
import socket
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit

import dns.name
import dns.resolver
import httpx
import pytest

from checker import whois_lookup, worker
from checker.alerts import AlertError
from checker.availability import CheckResult, ErrorType
from checker.checks import dns as checks_dns
from checker.worker import (
    ApiClient,
    ConfigError,
    WorkerConfig,
    build_payload,
    load_config,
    process_job,
    run,
    run_check,
    run_cycle,
    send_result,
)

CONTRACT = Path(__file__).parents[1] / "contract"
TOKEN = "test-token"


def contract(name: str):
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


class FakeApi:
    """Stan serwera: kolejka zadań, zapisane wyniki i kody odpowiedzi do zwrócenia."""

    def __init__(self) -> None:
        self.url = ""
        self.jobs: list[dict] = []
        self.results: list[dict] = []
        self.requested_limits: list[int] = []
        self.result_statuses: list[int] = []
        self.alert: dict | None = None
        # Kontrole okresowe: GET /worker/checks i POST /worker/snapshots.
        self.checks: list[dict] = []
        self.checks_queries: list[dict] = []
        self.checks_status = 200
        self.snapshots: list[dict] = []
        self.snapshot_statuses: list[int] = []
        self.snapshot_alert: dict | None = None


@pytest.fixture(autouse=True)
def no_real_webhook(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DISCORD_WEBHOOK_URL", raising=False)
    monkeypatch.delenv("SLACK_WEBHOOK_URL", raising=False)


@pytest.fixture
def api() -> Iterator[FakeApi]:
    state = FakeApi()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: object = None) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self) -> bool:
            if self.headers.get("Authorization") == f"Bearer {TOKEN}":
                return True
            self._reply(401, {"detail": "Nieprawidłowy token workera"})
            return False

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            # Monitorowana strona: /status/503 zwraca 503.
            if url.path.startswith("/status/"):
                self._reply(int(url.path.rsplit("/", 1)[1]))
            elif not self._authorized():
                return
            elif url.path == "/api/v1/worker/checks":
                query = parse_qs(url.query)
                state.checks_queries.append(query)
                if state.checks_status != 200:
                    self._reply(state.checks_status, {"detail": "Not Found"})
                    return
                limit = int(query["limit"][0])
                checks, state.checks = state.checks[:limit], state.checks[limit:]
                self._reply(200, checks)
            else:
                limit = int(parse_qs(url.query)["limit"][0])
                state.requested_limits.append(limit)
                jobs, state.jobs = state.jobs[:limit], state.jobs[limit:]
                self._reply(200, jobs)

        def do_POST(self) -> None:
            if not self._authorized():
                return
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            if self.path == "/api/v1/worker/snapshots":
                self._snapshot(payload)
                return
            status = state.result_statuses.pop(0) if state.result_statuses else 201
            if status == 201:
                state.results.append(payload)
                self._reply(201, {**contract("worker_result_response.json"), "alert": state.alert})
            else:
                self._reply(status, {"detail": "błąd"})

        def _snapshot(self, payload: dict) -> None:
            status = state.snapshot_statuses.pop(0) if state.snapshot_statuses else 201
            if status != 201:
                self._reply(status, {"detail": "błąd"})
                return
            state.snapshots.append(payload)
            response = {
                **contract("worker_snapshot_response.json"),
                "target_id": payload["target_id"],
                "kind": payload["kind"],
                "alert": state.snapshot_alert,
            }
            self._reply(201, response)

        def log_message(self, format: str, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]
    state.url = f"http://{host}:{port}"
    yield state
    server.shutdown()
    server.server_close()


@pytest.fixture
def config(api: FakeApi) -> WorkerConfig:
    # Testy dostępności bez pętli kontroli okresowych; te mają osobne testy niżej.
    return WorkerConfig(
        api.url,
        TOKEN,
        concurrency=2,
        poll_s=0.01,
        retry_delay_s=0,
        confirm_delay_s=0,
        periodic_concurrency=0,
    )


@pytest.fixture
def client(config: WorkerConfig) -> Iterator[ApiClient]:
    api_client = ApiClient(config.api_url, config.token, timeout=2)
    yield api_client
    api_client.close()


def job(target_id: str, url: str, protocol: str = "http") -> dict:
    return {
        "target_id": target_id,
        "url": url,
        "protocol": protocol,
        "claimed_until": "2026-11-05T12:02:00+00:00",
    }


def cycle(client: ApiClient, config: WorkerConfig) -> int:
    with ThreadPoolExecutor(max_workers=config.concurrency) as pool:
        return run_cycle(client, config, pool, threading.Event())


# --- konfiguracja ---


def test_load_config_defaults() -> None:
    config = load_config({"WORKER_API_URL": "http://vm1:8000/", "WORKER_TOKEN": "t"})
    assert config.api_url == "http://vm1:8000"
    assert config.concurrency == 4
    assert config.poll_s == 5
    assert (config.confirm_retries, config.confirm_delay_s) == (3, 5)


def test_load_config_from_env() -> None:
    config = load_config(
        {
            "WORKER_API_URL": "http://vm1:8000",
            "WORKER_TOKEN": "t",
            "WORKER_CONCURRENCY": "8",
            "WORKER_POLL_SECONDS": "2",
            "WORKER_CHECK_TIMEOUT": "3",
            "WORKER_CONFIRM_RETRIES": "2",
            "WORKER_CONFIRM_DELAY_SECONDS": "4",
        }
    )
    assert (config.concurrency, config.poll_s, config.check_timeout_s) == (8, 2, 3)
    assert (config.confirm_retries, config.confirm_delay_s) == (2, 4)


def test_load_config_ca_file(tmp_path: Path) -> None:
    from simulator.tls import CA_CERT_FILE, load_or_create_ca

    load_or_create_ca(tmp_path)
    ca = str(tmp_path / CA_CERT_FILE)
    base = {"WORKER_API_URL": "http://vm1:8000", "WORKER_TOKEN": "t"}
    assert load_config(base).ca_file is None
    assert load_config({**base, "WORKER_CA_FILE": " "}).ca_file is None
    assert load_config({**base, "WORKER_CA_FILE": ca}).ca_file == ca
    with pytest.raises(ConfigError, match="WORKER_CA_FILE"):
        load_config({**base, "WORKER_CA_FILE": str(tmp_path / "brak.pem")})


@pytest.mark.parametrize(
    "env",
    [
        {"WORKER_TOKEN": "t"},
        {"WORKER_API_URL": "http://vm1"},
        {"WORKER_API_URL": "http://vm1", "WORKER_TOKEN": "t", "WORKER_CONCURRENCY": "0"},
        {"WORKER_API_URL": "http://vm1", "WORKER_TOKEN": "t", "WORKER_CONCURRENCY": "x"},
        {"WORKER_API_URL": "http://vm1", "WORKER_TOKEN": "t", "WORKER_POLL_SECONDS": "0"},
        {"WORKER_API_URL": "http://vm1", "WORKER_TOKEN": "t", "WORKER_CONFIRM_RETRIES": "-1"},
        {"WORKER_API_URL": "http://vm1", "WORKER_TOKEN": "t", "WORKER_CONFIRM_DELAY_SECONDS": "-1"},
        # 11 ponowień po 11 s nie mieści się w 120 s rezerwacji.
        {"WORKER_API_URL": "http://vm1", "WORKER_TOKEN": "t", "WORKER_CONFIRM_RETRIES": "11"},
    ],
)
def test_load_config_rejects_bad_values(env: dict) -> None:
    with pytest.raises(ConfigError):
        load_config(env)


# --- umowa z docs/api.md ---


def test_payload_has_exactly_the_contract_fields() -> None:
    example = contract("worker_result_request.json")
    payload = build_payload(
        contract("worker_jobs_response.json")[0],
        CheckResult(target="https://example.com", ok=True, status_code=200),
        datetime(2026, 11, 5, 12, 0, 3, tzinfo=UTC),
    )
    assert set(payload) == set(example)
    assert payload["target_id"] == example["target_id"]
    assert payload["checked_at"] == example["checked_at"]


def test_payload_reproduces_contract_example() -> None:
    example = contract("worker_result_request.json")
    result = CheckResult(
        target=example["target"],
        ok=example["ok"],
        status_code=example["status_code"],
        response_time_ms=example["response_time_ms"],
        error_type=ErrorType(example["error_type"]),
        error_message=example["error_message"],
    )
    checked_at = datetime.fromisoformat(example["checked_at"])
    job = {"target_id": example["target_id"]}
    assert build_payload(job, result, checked_at, example["confirmed"]) == example


def test_contract_jobs_example_is_understood_by_worker(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    example = contract("worker_jobs_response.json")[0]
    api.jobs = [{**example, "url": f"{api.url}/status/200", "protocol": "http"}]
    assert cycle(client, config) == 1
    assert api.results[0]["target_id"] == example["target_id"]


# --- sprawdzenia ---


def test_cycle_sends_http_result(api: FakeApi, client: ApiClient, config: WorkerConfig) -> None:
    before = datetime.now(UTC)
    api.jobs = [job("a", f"{api.url}/status/503")]
    assert cycle(client, config) == 1
    result = api.results[0]
    assert result["target_id"] == "a"
    assert result["status_code"] == 503
    assert result["error_type"] == "http_5xx"
    assert result["ok"] is False
    checked_at = datetime.fromisoformat(result["checked_at"])
    assert checked_at.utcoffset() == timedelta(0)
    assert before <= checked_at <= datetime.now(UTC)


def test_cycle_sends_tcp_result(api: FakeApi, client: ApiClient, config: WorkerConfig) -> None:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        api.jobs = [job("tcp", f"127.0.0.1:{sock.getsockname()[1]}", "tcp")]
        cycle(client, config)
    assert api.results[0]["ok"] is True
    assert api.results[0]["status_code"] is None


def test_requests_as_many_jobs_as_can_run(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    cycle(client, config)
    assert api.requested_limits == [config.concurrency]


def test_empty_queue(api: FakeApi, client: ApiClient, config: WorkerConfig) -> None:
    assert cycle(client, config) == 0
    assert api.results == []


def test_jobs_run_in_parallel(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Bariera przejdzie tylko wtedy, gdy oba sprawdzenia trwają jednocześnie.
    barrier = threading.Barrier(2, timeout=5)

    def fake_check(url: str, timeout: float, verify: object = True) -> CheckResult:
        barrier.wait()
        return CheckResult(target=url, ok=True)

    monkeypatch.setattr(worker, "check_http", fake_check)
    api.jobs = [job("a", "http://a.test"), job("b", "http://b.test")]
    cycle(client, config)
    assert all(result["ok"] for result in api.results)
    assert len(api.results) == 2


def test_malformed_tcp_address_is_reported_as_other() -> None:
    result = run_check(job("x", "brak-portu", "tcp"), timeout=1)
    assert result.ok is False
    assert result.error_type is ErrorType.OTHER


def test_failing_check_does_not_stop_other_jobs(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def fake_check(url: str, timeout: float, verify: object = True) -> CheckResult:
        if "zly" in url:
            raise RuntimeError("awaria sprawdzenia")
        return CheckResult(target=url, ok=True)

    monkeypatch.setattr(worker, "check_http", fake_check)
    api.jobs = [job("zly", "http://zly.test"), job("dobry", "http://dobry.test")]
    cycle(client, config)
    by_id = {result["target_id"]: result for result in api.results}
    assert by_id["dobry"]["ok"] is True
    assert by_id["zly"]["error_type"] == "other"
    assert by_id["zly"]["error_message"] == "awaria sprawdzenia"


def test_unknown_protocol_is_skipped_without_false_alarm(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    api.jobs = [job("ftp", "ftp.example.com", "ftp")]
    assert cycle(client, config) == 1
    assert api.results == []


def test_icmp_job_is_pinged_and_reported(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    pinged: list[tuple[str, float]] = []

    def fake_icmp(host: str, timeout: float) -> CheckResult:
        pinged.append((host, timeout))
        return CheckResult(target=host, ok=True, response_time_ms=0.6)

    monkeypatch.setattr(worker, "check_icmp", fake_icmp)
    api.jobs = [job("p", "192.168.1.32", "icmp")]
    assert cycle(client, config) == 1
    assert pinged == [("192.168.1.32", config.check_timeout_s)]
    [result] = api.results
    assert result["target"] == "192.168.1.32"
    assert result["ok"] is True and result["status_code"] is None
    assert set(result) == set(contract("worker_result_request.json"))


def test_icmp_failure_is_confirmed_by_ping(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def no_answer(host: str, timeout: float) -> CheckResult:
        calls.append(host)
        return CheckResult(
            target=host, ok=False, error_type=ErrorType.TIMEOUT, error_message="brak odpowiedzi"
        )

    monkeypatch.setattr(worker, "check_icmp", no_answer)
    api.jobs = [job("p", "192.168.1.250", "icmp")]
    cycle(client, config)
    # Pierwsze sprawdzenie i trzy ponowienia potwierdzające, wszystkie pingiem.
    assert calls == ["192.168.1.250"] * 4
    assert api.results[0]["confirmed"] is True
    assert api.results[0]["error_type"] == "timeout"


def test_malformed_job_does_not_stop_worker(
    client: ApiClient, config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    process_job(client, {"url": "http://brak-pol"}, config, threading.Event())
    assert "job_error" in capsys.readouterr().out


# --- awarie API ---


def payload() -> dict:
    return {"target_id": "a", "checked_at": "2026-11-05T12:00:03+00:00", "ok": True}


def test_result_is_resent_after_server_error(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    api.result_statuses = [500, 503]
    response = send_result(client, payload(), config, threading.Event())
    assert response["id"] == contract("worker_result_response.json")["id"]
    assert len(api.results) == 1


def test_result_gives_up_after_all_attempts(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    api.result_statuses = [500, 500, 500, 201]
    assert send_result(client, payload(), config, threading.Event()) is None
    assert api.result_statuses == [201]


@pytest.mark.parametrize("status", [404, 422])
def test_rejected_result_is_not_resent(
    api: FakeApi, client: ApiClient, config: WorkerConfig, status: int
) -> None:
    api.result_statuses = [status, 201]
    assert send_result(client, payload(), config, threading.Event()) is None
    assert api.result_statuses == [201]


class FlakyClient:
    """Pierwsze odpytania kończą się błędem, potem worker zostaje zatrzymany."""

    def __init__(self, errors: list[Exception], stop: threading.Event) -> None:
        self.errors = errors
        self.stop = stop
        self.calls = 0

    def get_jobs(self, limit: int) -> list[dict]:
        self.calls += 1
        if self.errors:
            raise self.errors.pop(0)
        self.stop.set()
        return []


@pytest.mark.parametrize(
    "error",
    [httpx.ConnectError("api niedostępne"), httpx.ReadTimeout("wolno"), ValueError("zły JSON")],
)
def test_worker_survives_api_outage(config: WorkerConfig, error: Exception) -> None:
    stop = threading.Event()
    client = FlakyClient([error, error], stop)
    run(client, config, stop)
    assert client.calls == 3


def test_backoff_grows_and_is_capped(
    config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    stop = threading.Event()
    errors = [httpx.ConnectError("x") for _ in range(4)]
    run(FlakyClient(errors, stop), config, stop)
    delays = [json.loads(line)["retry_in_s"] for line in capsys.readouterr().out.splitlines()]
    assert delays == [0.01, 0.02, 0.04, 0.08]


def test_wrong_token_does_not_leak_or_stop_worker(
    api: FakeApi, config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    stop = threading.Event()
    bad = ApiClient(api.url, "tajny-zly-token", timeout=2)
    original = bad.get_jobs

    def get_jobs(limit: int) -> list[dict]:
        try:
            return original(limit)
        finally:
            stop.set()

    bad.get_jobs = get_jobs
    run(bad, config, stop)
    bad.close()
    output = capsys.readouterr().out
    assert "401" in output
    assert "tajny-zly-token" not in output


def test_stop_ends_loop_immediately(client: ApiClient, config: WorkerConfig) -> None:
    stop = threading.Event()
    stop.set()
    run(client, config, stop)


# --- potwierdzanie awarii ---


class SequenceCheck:
    """Kolejne wyniki sprawdzenia: True to sukces, False to porażka."""

    def __init__(self, outcomes: list[bool]) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def __call__(self, url: str, timeout: float, verify: object = True) -> CheckResult:
        self.calls += 1
        ok = self.outcomes.pop(0)
        return CheckResult(
            target=url,
            ok=ok,
            status_code=200 if ok else 500,
            error_type=None if ok else ErrorType.HTTP_5XX,
        )


def run_job(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    outcomes: list[bool],
    status: str = "up",
) -> SequenceCheck:
    check = SequenceCheck(outcomes)
    monkeypatch.setattr(worker, "check_http", check)
    process_job(client, {**job("a", "http://a.test"), "status": status}, config, threading.Event())
    return check


def test_success_is_not_retried(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = run_job(api, client, config, monkeypatch, [True])
    assert check.calls == 1
    assert api.results[0]["confirmed"] is False


def test_failure_is_confirmed_after_all_retries(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = run_job(api, client, config, monkeypatch, [False, False, False, False])
    assert check.calls == 1 + config.confirm_retries
    assert len(api.results) == 1
    assert api.results[0]["ok"] is False
    assert api.results[0]["confirmed"] is True


def test_recovery_during_retries_is_not_confirmed(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = run_job(api, client, config, monkeypatch, [False, False, True])
    assert check.calls == 3
    assert api.results[0]["ok"] is False
    assert api.results[0]["confirmed"] is False


def test_zero_retries_confirm_immediately(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = replace(config, confirm_retries=0)
    check = run_job(api, client, config, monkeypatch, [False])
    assert check.calls == 1
    assert api.results[0]["confirmed"] is True


def test_ongoing_outage_is_not_retried(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    check = run_job(api, client, config, monkeypatch, [False], status="down")
    assert check.calls == 1
    assert api.results[0]["confirmed"] is True


def test_retries_use_configured_delay(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    waits: list[float] = []

    class RecordingStop(threading.Event):
        def wait(self, timeout: float | None = None) -> bool:
            waits.append(timeout)
            return False

    config = replace(config, confirm_retries=2, confirm_delay_s=7)
    monkeypatch.setattr(worker, "check_http", SequenceCheck([False, False, False]))
    process_job(client, job("a", "http://a.test"), config, RecordingStop())
    assert waits == [7, 7]


def test_stop_during_retries_sends_nothing(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = threading.Event()
    stop.set()
    monkeypatch.setattr(worker, "check_http", SequenceCheck([False]))
    process_job(client, job("a", "http://a.test"), config, stop)
    assert api.results == []


# --- alerty ---


class AlertSpy:
    """Zamiast prawdziwych webhooków: zapisuje wiadomości per kanał, opcjonalnie z błędami."""

    def __init__(
        self, monkeypatch: pytest.MonkeyPatch, failures: dict[str, int] | None = None
    ) -> None:
        self.sent: list[tuple[str, dict]] = []
        self.failures = dict(failures or {})
        monkeypatch.setattr(worker, "post_webhook", self.post)

    def post(self, channel, url: str, payload: dict) -> None:
        if self.failures.get(channel.name):
            self.failures[channel.name] -= 1
            raise AlertError(f"kanał {channel.name} odrzucił wiadomość: HTTP 500")
        self.sent.append((channel.name, payload))

    def channels(self) -> list[str]:
        return [name for name, _ in self.sent]


@pytest.fixture
def slack_and_discord(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/services/tajny-slack")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "https://discord.test/api/webhooks/tajny-discord")


def test_no_alert_without_backend_decision(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch)
    run_job(api, client, config, monkeypatch, [False, False, False, False])
    assert spy.sent == []


def test_down_alert_is_sent_to_every_channel(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch)
    api.alert = {"type": "down", "downtime_seconds": None}
    run_job(api, client, config, monkeypatch, [False, False, False, False])
    assert spy.channels() == ["Slack", "Discord"]
    slack, discord = (payload for _, payload in spy.sent)
    assert slack["text"] == "🔴 Awaria: http://a.test"
    assert {"title": "Kod HTTP", "value": "500", "short": True} in slack["attachments"][0]["fields"]
    assert discord["embeds"][0]["title"] == "🔴 Awaria: http://a.test"


def test_only_slack_configured(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.slack.test/services/x")
    spy = AlertSpy(monkeypatch)
    api.alert = {"type": "down", "downtime_seconds": None}
    run_job(api, client, config, monkeypatch, [False, False, False, False])
    assert spy.channels() == ["Slack"]


def test_up_alert_has_downtime(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch)
    api.alert = {"type": "up", "downtime_seconds": 125}
    run_job(api, client, config, monkeypatch, [True], status="down")
    slack = dict(spy.sent)["Slack"]
    assert slack["text"] == "🟢 Powrót: http://a.test"
    assert slack["attachments"][0]["fields"][0]["value"] == "2 min 5 s"


def test_alert_is_retried_after_channel_error(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch, failures={"Slack": 2})
    api.alert = {"type": "down", "downtime_seconds": None}
    run_job(api, client, config, monkeypatch, [False, False, False, False])
    assert spy.channels() == ["Slack", "Discord"]


def test_blocked_discord_does_not_block_or_duplicate_slack(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    slack_and_discord,
) -> None:
    """Sieć zrywa połączenia z Discordem, a Slack działa."""
    spy = AlertSpy(monkeypatch, failures={"Discord": 10})
    api.alert = {"type": "down", "downtime_seconds": None}
    run_job(api, client, config, monkeypatch, [False, False, False, False])
    assert spy.channels() == ["Slack"]
    assert spy.failures["Discord"] == 7
    output = capsys.readouterr().out
    assert '"channel": "Discord"' in output and "alert_error" in output
    assert '"event": "alert_sent", "target_id": "a", "channel": "Slack"' in output


def test_missing_webhook_is_logged_without_stopping(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    api.alert = {"type": "down", "downtime_seconds": None}
    run_job(api, client, config, monkeypatch, [False, False, False, False])
    output = capsys.readouterr().out
    assert "SLACK_WEBHOOK_URL" in output and "DISCORD_WEBHOOK_URL" in output


def test_webhook_address_is_never_logged(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("SLACK_WEBHOOK_URL", "http://127.0.0.1:9/services/tajny-slack")
    monkeypatch.setenv("DISCORD_WEBHOOK_URL", "http://127.0.0.1:9/api/webhooks/tajny-discord")
    api.alert = {"type": "down", "downtime_seconds": None}
    run_job(api, client, config, monkeypatch, [False, False, False, False])
    output = capsys.readouterr().out
    assert "alert_error" in output
    assert "tajny" not in output


# --- kontrole okresowe ---


@pytest.fixture
def periodic_config(config: WorkerConfig) -> WorkerConfig:
    return replace(config, periodic_concurrency=2, check_timeout_s=5)


def check_job(target_id: str, kind: str, url: str) -> dict:
    return {
        "target_id": target_id,
        "kind": kind,
        "url": url,
        "host": "127.0.0.1",
        "claimed_until": "2026-11-05T12:02:00Z",
        "previous_screenshot_id": None,
    }


def periodic_cycle(client: ApiClient, config: WorkerConfig) -> int:
    with ThreadPoolExecutor(max_workers=config.periodic_concurrency) as pool:
        return worker.run_periodic_cycle(client, config, pool, threading.Event())


def test_load_config_periodic_concurrency() -> None:
    base = {"WORKER_API_URL": "http://vm1", "WORKER_TOKEN": "t"}
    assert load_config(base).periodic_concurrency == 2
    assert load_config({**base, "WORKER_PERIODIC_CONCURRENCY": "0"}).periodic_concurrency == 0
    with pytest.raises(ConfigError):
        load_config({**base, "WORKER_PERIODIC_CONCURRENCY": "-1"})


def test_worker_asks_only_for_its_kinds(
    api: FakeApi, client: ApiClient, periodic_config: WorkerConfig
) -> None:
    assert periodic_cycle(client, periodic_config) == 0
    assert api.checks_queries == [
        {"kinds": ["ssl,headers,content,dns,whois"], "limit": ["2"]}
    ]


def test_content_check_sends_contract_snapshot(
    api: FakeApi, client: ApiClient, periodic_config: WorkerConfig
) -> None:
    api.checks = [check_job("a", "content", f"{api.url}/status/200")]
    assert periodic_cycle(client, periodic_config) == 1
    [snapshot] = api.snapshots
    assert set(snapshot) == set(contract("worker_snapshot_request.json"))
    assert snapshot["target_id"] == "a"
    assert snapshot["kind"] == "content"
    assert snapshot["ok"] is True
    assert snapshot["error_type"] is None
    assert len(snapshot["hash"]) == 64
    assert set(snapshot["data"]) == set(contract("snapshot_data_examples.json")["content"])
    assert datetime.fromisoformat(snapshot["captured_at"]).tzinfo is not None


def test_failed_check_is_sent_as_failed_snapshot(
    api: FakeApi, client: ApiClient, periodic_config: WorkerConfig
) -> None:
    api.checks = [check_job("a", "headers", f"{api.url}/status/503")]
    periodic_cycle(client, periodic_config)
    [snapshot] = api.snapshots
    assert snapshot["ok"] is False
    assert snapshot["error_type"] == "http_5xx"
    assert snapshot["hash"] is None
    assert snapshot["data"] is None


def test_ssl_for_plain_http_is_sent_as_not_applicable(
    api: FakeApi, client: ApiClient, periodic_config: WorkerConfig
) -> None:
    api.checks = [check_job("a", "ssl", f"{api.url}/status/200")]
    periodic_cycle(client, periodic_config)
    assert api.snapshots[0]["error_type"] == "not_applicable"


def test_unknown_kind_is_skipped(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    api.checks = [check_job("a", "ping", f"{api.url}/status/200")]
    periodic_cycle(client, periodic_config)
    assert api.snapshots == []
    assert '"event": "job_skipped"' in capsys.readouterr().out


def test_snapshot_is_resent_after_server_error(
    api: FakeApi, client: ApiClient, periodic_config: WorkerConfig
) -> None:
    api.snapshot_statuses = [503, 201]
    api.checks = [check_job("a", "content", f"{api.url}/status/200")]
    periodic_cycle(client, periodic_config)
    assert len(api.snapshots) == 1


def test_rejected_snapshot_is_not_resent(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    api.snapshot_statuses = [422, 201]
    api.checks = [check_job("a", "content", f"{api.url}/status/200")]
    periodic_cycle(client, periodic_config)
    assert api.snapshots == []
    assert api.snapshot_statuses == [201]
    assert '"event": "snapshot_error"' in capsys.readouterr().out


def test_snapshot_is_logged_with_change_flag(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    api.checks = [check_job("a", "content", f"{api.url}/status/200")]
    periodic_cycle(client, periodic_config)
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    logged = next(line for line in lines if line["event"] == "snapshot")
    assert logged == {
        "event": "snapshot",
        "target_id": "a",
        "kind": "content",
        "ok": True,
        "error_type": None,
        "changed": True,
    }


class NxdomainResolver:
    """Atrapa resolvera: każda nazwa nie istnieje. Testy workera nie pytają prawdziwego DNS."""

    def resolve(self, name, rdtype, **kwargs):
        raise dns.resolver.NXDOMAIN(qnames=[dns.name.from_text(name)])


@pytest.fixture
def offline_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(checks_dns, "make_resolver", lambda *args, **kwargs: NxdomainResolver())


def test_contract_checks_example_is_understood_by_worker(
    api: FakeApi, client: ApiClient, periodic_config: WorkerConfig, offline_dns
) -> None:
    """Przykład z umowy ma rodzaje dns i screenshot: dns ten worker wykonuje,
    a screenshot należy do workera zrzutów, więc wraca jako not_applicable."""
    api.checks = contract("worker_checks_response.json")
    periodic_cycle(client, periodic_config)
    by_kind = {s["kind"]: s for s in api.snapshots}
    assert sorted(by_kind) == ["dns", "screenshot"]
    assert by_kind["dns"]["error_type"] == "not_found"
    assert by_kind["screenshot"]["error_type"] == "not_applicable"


def test_whois_check_sends_whois_hash_and_contract_data(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    record = SimpleNamespace(
        registrar="RESERVED-Internet Assigned Numbers Authority",
        creation_date=datetime(1995, 8, 14, 4, 0),
        expiration_date=datetime(2027, 8, 13, 4, 0),
        name_servers=["B.IANA-SERVERS.NET", "A.IANA-SERVERS.NET"],
    )
    asked = []
    monkeypatch.setattr(
        whois_lookup.whois, "whois", lambda domain, **kwargs: asked.append(domain) or record
    )
    api.checks = [{**check_job("a", "whois", "https://www.example.com"), "host": "www.example.com"}]
    periodic_cycle(client, periodic_config)
    [snapshot] = api.snapshots
    assert asked == ["example.com"]
    assert snapshot["ok"] is True
    assert snapshot["data"] == contract("snapshot_data_examples.json")["whois"]
    assert snapshot["hash"] == whois_lookup.whois_hash(whois_lookup.fetch_whois("example.com"))


def test_whois_for_ip_target_is_not_applicable(
    api: FakeApi, client: ApiClient, periodic_config: WorkerConfig
) -> None:
    api.checks = [check_job("a", "whois", f"{api.url}/status/200")]
    periodic_cycle(client, periodic_config)
    assert api.snapshots[0]["error_type"] == "not_applicable"


def test_old_backend_without_checks_is_logged_once(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Backend bez /worker/checks odpowiada 404: jeden wpis w logu, dostępność działa dalej."""
    monkeypatch.setattr(worker, "CHECKS_UNAVAILABLE_WAIT_S", 0.01)
    api.checks_status = 404
    api.jobs = [job("a", f"{api.url}/status/200")]
    stop = threading.Event()

    def stop_when_done() -> None:
        while len(api.checks_queries) < 3 or not api.results:
            if stop.wait(0.01):
                return
        stop.set()

    threading.Thread(target=stop_when_done, daemon=True).start()
    run(client, periodic_config, stop)
    output = capsys.readouterr().out
    assert output.count('"event": "checks_unavailable"') == 1
    assert len(api.results) == 1


def test_periodic_api_error_backs_off_without_stopping(
    periodic_config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    stop = threading.Event()

    class BrokenChecks:
        calls = 0

        def get_checks(self, kinds: tuple[str, ...], limit: int) -> list[dict]:
            self.calls += 1
            if self.calls == 3:
                stop.set()
            raise httpx.ConnectError("api niedostępne")

    worker.run_periodic(BrokenChecks(), periodic_config, stop)
    delays = [json.loads(line)["retry_in_s"] for line in capsys.readouterr().out.splitlines()]
    assert delays == [0.01, 0.02, 0.04]


def test_slow_periodic_check_does_not_block_availability(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    release = threading.Event()

    def slow_check(job: dict, timeout: float, ca_file: str | None = None):
        release.wait(5)
        raise ValueError("koniec testu")

    monkeypatch.setattr(worker, "run_periodic_check", slow_check)
    api.checks = [check_job("a", "content", f"{api.url}/status/200")]
    api.jobs = [job("b", f"{api.url}/status/200")]
    stop = threading.Event()

    def stop_after_result() -> None:
        while not api.results:
            if stop.wait(0.01):
                return
        stop.set()
        release.set()

    threading.Thread(target=stop_after_result, daemon=True).start()
    run(client, periodic_config, stop)
    # Wynik dostępności przyszedł, mimo że kontrola okresowa jeszcze czekała.
    assert len(api.results) == 1
    assert release.is_set()


# --- alerty z kontroli okresowych ---


def run_check_with_alert(
    api: FakeApi, client: ApiClient, config: WorkerConfig, alert: dict, kind: str = "content"
) -> None:
    api.snapshot_alert = alert
    api.checks = [check_job("a", kind, f"{api.url}/status/200")]
    periodic_cycle(client, config)


def test_cert_alert_goes_to_both_channels(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch)
    run_check_with_alert(api, client, periodic_config, contract("worker_snapshot_cert_alert.json"))
    assert spy.channels() == ["Slack", "Discord"]
    slack, discord = (payload for _, payload in spy.sent)
    assert slack["text"] == f"⚠️ Certyfikat wygasa: {api.url}/status/200"
    assert discord["embeds"][0]["title"] == f"⚠️ Certyfikat wygasa: {api.url}/status/200"
    assert [f["value"] for f in slack["attachments"][0]["fields"]] == [
        "2026-11-14 23:59 UTC",
        "9 dni",
    ]
    output = capsys.readouterr().out
    assert (
        '"event": "alert_sent", "target_id": "a", "channel": "Slack", '
        '"type": "cert_expiring", "kind": "content"' in output
    )


def test_dns_change_alert_lists_changes(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch)
    alert = contract("worker_snapshot_response.json")["alert"]
    run_check_with_alert(api, client, periodic_config, alert)
    _, slack = spy.sent[0]
    assert slack["text"].startswith("🟠 Zmiana DNS: ")
    fields = {f["title"]: f["value"] for f in slack["attachments"][0]["fields"]}
    assert fields["Rodzaj"] == "DNS"
    assert fields["Zmiany"] == alert["changes"][0].replace(">", "&gt;")


def test_blocked_discord_does_not_block_snapshot_alert_on_slack(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch, failures={"Discord": 10})
    run_check_with_alert(api, client, periodic_config, contract("worker_snapshot_cert_alert.json"))
    assert spy.channels() == ["Slack"]
    assert spy.failures["Discord"] == 7
    output = capsys.readouterr().out
    assert output.count('"event": "alert_error"') == 3
    assert "tajny" not in output


def test_unknown_snapshot_alert_is_logged_not_sent(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch)
    run_check_with_alert(api, client, periodic_config, {"type": "nowy_typ"})
    run_check_with_alert(api, client, periodic_config, {"type": "cert_expiring"})
    assert spy.sent == []
    output = capsys.readouterr().out
    assert output.count('"event": "alert_error"') == 2
    assert "niepoprawny alert" in output


def test_snapshot_alert_without_webhook_is_logged(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    capsys: pytest.CaptureFixture[str],
) -> None:
    run_check_with_alert(api, client, periodic_config, contract("worker_snapshot_cert_alert.json"))
    output = capsys.readouterr().out
    assert '"event": "alert_error"' in output and "SLACK_WEBHOOK_URL" in output


def test_snapshot_without_alert_sends_nothing(
    api: FakeApi,
    client: ApiClient,
    periodic_config: WorkerConfig,
    monkeypatch: pytest.MonkeyPatch,
    slack_and_discord,
) -> None:
    spy = AlertSpy(monkeypatch)
    run_check_with_alert(api, client, periodic_config, None)
    assert spy.sent == []


def test_log_lines_are_not_mixed_between_threads(capsys: pytest.CaptureFixture[str]) -> None:
    """Zdarzenia z wątku dostępności i kontroli okresowych nie sklejają się w jednej linii."""

    def burst(name: str) -> None:
        for i in range(300):
            worker._log("checked", target_id=f"{name}-{i}", ok=True)

    threads = [threading.Thread(target=burst, args=(name,)) for name in "abcd"]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1200
    assert all(json.loads(line)["event"] == "checked" for line in lines)
