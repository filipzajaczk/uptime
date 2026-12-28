"""Worker zrzutów na lokalnym serwerze udającym API z docs/api.md, bez przeglądarki."""

from __future__ import annotations

import io
import json
import threading
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from email.parser import BytesParser
from email.policy import HTTP
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from PIL import Image

from screenshots import worker
from screenshots.capture import ErrorType, ScreenshotResult
from screenshots.compare import image_hash
from screenshots.worker import ApiClient, ConfigError, WorkerConfig, load_config

TOKEN = "token-testowy"
TARGET = "6efadee8-800f-416f-baa8-f39f63c527e9"
PREVIOUS = "c9a1c2d4-1111-4222-8333-444455556666"
CONTRACT = Path(__file__).resolve().parents[1] / "contract"


def contract(name: str):
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


def webp(color=(255, 255, 255), box=None) -> bytes:
    image = Image.new("RGB", (100, 50), color)
    if box is not None:
        image.paste(Image.new("RGB", (box[2] - box[0], box[3] - box[1]), (0, 0, 0)), box[:2])
    buffer = io.BytesIO()
    image.save(buffer, format="WEBP", lossless=True)
    return buffer.getvalue()


class FakeApi:
    def __init__(self) -> None:
        self.url = ""
        self.jobs: list[dict] = []
        self.checks_queries: list[dict] = []
        self.checks_status = 200
        self.files: dict[str, bytes] = {}
        self.uploads: list[dict] = []
        self.upload_statuses: list[int] = []
        self.unauthorized = 0


def parse_multipart(content_type: str, body: bytes) -> dict[str, tuple[str | None, bytes]]:
    message = BytesParser(policy=HTTP).parsebytes(
        f"Content-Type: {content_type}\r\n\r\n".encode() + body
    )
    return {
        part.get_param("name", header="content-disposition"): (
            part.get_content_type(),
            part.get_payload(decode=True),
        )
        for part in message.iter_parts()
    }


@pytest.fixture
def api() -> Iterator[FakeApi]:
    state = FakeApi()

    class Handler(BaseHTTPRequestHandler):
        def _reply(self, status: int, body: object = None, raw: bytes | None = None) -> None:
            data = raw if raw is not None else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "image/webp" if raw is not None else "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _authorized(self) -> bool:
            if self.headers.get("Authorization") == f"Bearer {TOKEN}":
                return True
            state.unauthorized += 1
            self._reply(401, {"detail": "Nieprawidłowy token workera"})
            return False

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path.startswith("/api/v1/screenshots/"):
                screenshot_id = url.path.rsplit("/", 1)[1].removesuffix(".webp")
                if screenshot_id in state.files:
                    self._reply(200, raw=state.files[screenshot_id])
                else:
                    self._reply(404, {"detail": "Zrzut ekranu nie istnieje"})
            elif not self._authorized():
                return
            elif url.path == "/api/v1/worker/checks":
                query = parse_qs(url.query)
                state.checks_queries.append(query)
                if state.checks_status != 200:
                    self._reply(state.checks_status, {"detail": "błąd"})
                    return
                limit = int(query["limit"][0])
                jobs, state.jobs = state.jobs[:limit], state.jobs[limit:]
                self._reply(200, jobs)

        def do_POST(self) -> None:
            if not self._authorized():
                return
            body = self.rfile.read(int(self.headers["Content-Length"]))
            status = state.upload_statuses.pop(0) if state.upload_statuses else 201
            if status != 201:
                self._reply(status, {"detail": "błąd"})
                return
            parts = parse_multipart(self.headers["Content-Type"], body)
            meta = json.loads(parts["meta"][1])
            state.uploads.append({"meta": meta, "parts": parts})
            changed = meta["diff_percent"] is not None and meta["diff_percent"] >= 5.0
            self._reply(
                201,
                {
                    **contract("worker_snapshot_response.json"),
                    "kind": "screenshot",
                    "changed": changed,
                    "alert": None,
                },
            )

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
    return WorkerConfig(api.url, TOKEN, poll_s=1, post_retry_delay_s=0)


@pytest.fixture
def client(config: WorkerConfig) -> Iterator[ApiClient]:
    api_client = ApiClient(config.api_url, config.token, timeout=5)
    yield api_client
    api_client.close()


class FakeTaker:
    """Zamiast przeglądarki: zwraca kolejne obrazy z listy albo błąd dla adresu z „zly”."""

    def __init__(self, *images: bytes) -> None:
        self.images = list(images)
        self.urls: list[str] = []

    def grab(self, url, target_id=None):
        self.urls.append(url)
        now = datetime.now(UTC)
        if "zly" in url:
            result = ScreenshotResult(
                target_id, url, ok=False, captured_at=now, error_type=ErrorType.DNS,
                error_message="net::ERR_NAME_NOT_RESOLVED",
            )
            return result, None
        image = self.images.pop(0)
        result = ScreenshotResult(
            target_id, url, ok=True, captured_at=now, size_bytes=len(image), status_code=200
        )
        return result, image


def job(previous: str | None = None, url: str = "http://192.168.1.32/t/demo") -> dict:
    return {
        "target_id": TARGET,
        "kind": "screenshot",
        "url": url,
        "host": "192.168.1.32",
        "claimed_until": "2026-11-05T12:05:00Z",
        "previous_screenshot_id": previous,
    }


def cycle(client: ApiClient, taker: FakeTaker, config: WorkerConfig) -> int:
    return worker.run_cycle(client, taker, config, threading.Event())


# --- konfiguracja --------------------------------------------------------------------------


def test_load_config_requires_api_and_token() -> None:
    with pytest.raises(ConfigError):
        load_config({"WORKER_TOKEN": "t"})
    with pytest.raises(ConfigError):
        load_config({"WORKER_API_URL": "http://vm1:8000"})


def test_load_config_defaults_and_options() -> None:
    base = {"WORKER_API_URL": "http://vm1:8000/", "WORKER_TOKEN": "t"}
    config = load_config(base)
    assert config.api_url == "http://vm1:8000"
    assert config.poll_s == 30 and config.full_page is False and config.timeout_s == 30
    config = load_config({**base, "SCREENSHOT_FULL_PAGE": "1", "SCREENSHOT_POLL_SECONDS": "5"})
    assert config.full_page is True and config.poll_s == 5
    for bad in ({"SCREENSHOT_POLL_SECONDS": "0"}, {"SCREENSHOT_TIMEOUT_SECONDS": "abc"}):
        with pytest.raises(ConfigError):
            load_config({**base, **bad})


# --- cykl workera ----------------------------------------------------------------------------


def test_worker_asks_only_for_screenshot_jobs_one_at_a_time(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    assert cycle(client, FakeTaker(), config) == 0
    assert api.checks_queries == [{"kinds": ["screenshot"], "limit": ["1"]}]
    assert api.unauthorized == 0


def test_first_screenshot_is_sent_without_diff(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    image = webp()
    api.jobs = [job()]
    assert cycle(client, FakeTaker(image), config) == 1
    [upload] = api.uploads
    meta = upload["meta"]
    assert set(meta) == set(contract("worker_screenshot_meta.json"))
    assert meta["target_id"] == TARGET and meta["ok"] is True
    assert meta["hash"] == image_hash(image)
    assert (meta["width"], meta["height"]) == (100, 50)
    assert meta["previous_screenshot_id"] is None and meta["diff_percent"] is None
    assert datetime.fromisoformat(meta["captured_at"]).tzinfo is not None
    assert upload["parts"]["image"] == ("image/webp", image)
    assert "diff" not in upload["parts"]


def test_changed_page_sends_diff_percent_and_diff_image(
    api: FakeApi, client: ApiClient, config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    api.files[PREVIOUS] = webp()
    api.jobs = [job(previous=PREVIOUS)]
    cycle(client, FakeTaker(webp(box=(0, 0, 50, 10))), config)  # 500 z 5000 pikseli
    [upload] = api.uploads
    assert upload["meta"]["previous_screenshot_id"] == PREVIOUS
    assert upload["meta"]["diff_percent"] == 10.0
    content_type, diff = upload["parts"]["diff"]
    assert content_type == "image/webp"
    with Image.open(io.BytesIO(diff)) as image:
        assert image.format == "WEBP" and image.size == (100, 50)
    logged = [json.loads(line) for line in capsys.readouterr().out.splitlines()]
    assert {"event": "screenshot", "changed": True, "diff_percent": 10.0}.items() <= next(
        line for line in logged if line["event"] == "screenshot"
    ).items()


def test_unchanged_page_has_zero_diff(api: FakeApi, client: ApiClient, config: WorkerConfig) -> None:
    api.files[PREVIOUS] = webp()
    api.jobs = [job(previous=PREVIOUS)]
    cycle(client, FakeTaker(webp()), config)
    assert api.uploads[0]["meta"]["diff_percent"] == 0.0


def test_missing_previous_file_is_treated_as_first(
    api: FakeApi, client: ApiClient, config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    api.jobs = [job(previous=PREVIOUS)]
    cycle(client, FakeTaker(webp()), config)
    meta = api.uploads[0]["meta"]
    assert meta["ok"] is True and meta["diff_percent"] is None
    assert meta["previous_screenshot_id"] is None
    assert '"event": "previous_missing"' in capsys.readouterr().out


def test_broken_previous_file_does_not_block_upload(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    api.files[PREVIOUS] = b"to nie jest obraz"
    api.jobs = [job(previous=PREVIOUS)]
    cycle(client, FakeTaker(webp()), config)
    assert api.uploads[0]["meta"]["ok"] is True
    assert api.uploads[0]["meta"]["diff_percent"] is None


def test_failed_capture_is_sent_without_image(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    api.jobs = [job(previous=PREVIOUS, url="http://zly.invalid/")]
    cycle(client, FakeTaker(), config)
    [upload] = api.uploads
    meta = upload["meta"]
    assert meta["ok"] is False and meta["error_type"] == "dns"
    assert meta["error_message"] == "net::ERR_NAME_NOT_RESOLVED"
    assert meta["hash"] is None and meta["width"] is None and meta["diff_percent"] is None
    assert set(upload["parts"]) == {"meta"}


def test_too_big_screenshot_is_sent_as_failed(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(worker, "MAX_IMAGE_BYTES", 10)
    api.jobs = [job()]
    cycle(client, FakeTaker(webp()), config)
    meta = api.uploads[0]["meta"]
    assert meta["ok"] is False and meta["error_type"] == "other"
    assert "limit" in meta["error_message"]
    assert set(api.uploads[0]["parts"]) == {"meta"}


def test_upload_is_retried_after_server_error(
    api: FakeApi, client: ApiClient, config: WorkerConfig
) -> None:
    api.upload_statuses = [503, 201]
    api.jobs = [job()]
    cycle(client, FakeTaker(webp()), config)
    assert len(api.uploads) == 1


def test_rejected_upload_is_not_retried(
    api: FakeApi, client: ApiClient, config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    api.upload_statuses = [422, 201]
    api.jobs = [job()]
    cycle(client, FakeTaker(webp()), config)
    assert api.uploads == []
    assert api.upload_statuses == [201]
    assert '"event": "screenshot_error"' in capsys.readouterr().out


def test_api_outage_is_logged_once_and_waits(
    api: FakeApi,
    client: ApiClient,
    config: WorkerConfig,
    capsys: pytest.CaptureFixture[str],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api.checks_status = 503
    stop = threading.Event()
    waits: list[float] = []

    def fake_wait(timeout: float) -> bool:
        waits.append(timeout)
        if len(waits) == 3:
            stop.set()
        return stop.is_set()

    monkeypatch.setattr(stop, "wait", fake_wait)
    worker.run(client, FakeTaker(), config, stop)
    assert waits == [worker.API_UNAVAILABLE_WAIT_S] * 3
    assert capsys.readouterr().out.count('"event": "checks_unavailable"') == 1


def test_empty_queue_waits_poll_interval(
    api: FakeApi, client: ApiClient, config: WorkerConfig, monkeypatch: pytest.MonkeyPatch
) -> None:
    stop = threading.Event()
    waits: list[float] = []

    def fake_wait(timeout: float) -> bool:
        waits.append(timeout)
        stop.set()
        return True

    monkeypatch.setattr(stop, "wait", fake_wait)
    worker.run(client, FakeTaker(), replace(config, poll_s=7), stop)
    assert waits == [7]


def test_one_bad_job_does_not_stop_the_next(
    api: FakeApi, client: ApiClient, config: WorkerConfig, capsys: pytest.CaptureFixture[str]
) -> None:
    class BrokenTaker(FakeTaker):
        def grab(self, url, target_id=None):
            if "wybuch" in url:
                raise RuntimeError("przeglądarka padła")
            return super().grab(url, target_id)

    taker = BrokenTaker(webp())
    api.jobs = [job(url="http://wybuch.test/")]
    cycle(client, taker, config)
    api.jobs = [job()]
    cycle(client, taker, config)
    assert len(api.uploads) == 1
    assert '"event": "job_error"' in capsys.readouterr().out
