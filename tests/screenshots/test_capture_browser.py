"""Testy zrzutów na prawdziwym Chromium i lokalnym serwerze HTTP (bez ruchu na zewnątrz).

Gdy Chromium nie jest zainstalowany (np. w obrazie python:3.12-slim w CI), testy są pomijane.
Lokalnie: python -m playwright install chromium
"""

import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PIL import Image
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import sync_playwright

from screenshots.capture import ErrorType, ScreenshotTaker, take_screenshot

PAGES = {
    "/": (200, "<html><body style='background:#2ecc71'><h1>OK</h1></body></html>"),
    "/dluga": (200, "<html><body style='margin:0'><div style='height:2000px'></div></body></html>"),
    "/blad": (500, "<html><body><h1>Internal Server Error</h1></body></html>"),
}


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/wolna":
            time.sleep(3)
        status, body = PAGES.get(self.path, (200, "<html><body>wolna</body></html>"))
        data = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        pass


@pytest.fixture(scope="module", autouse=True)
def require_chromium():
    try:
        with sync_playwright() as pw:
            pw.chromium.launch().close()
    except PlaywrightError as exc:
        pytest.skip(f"Chromium niedostępny: {str(exc).splitlines()[0]}")


@pytest.fixture(scope="module")
def server_url():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}"
    server.shutdown()
    server.server_close()


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def test_screenshot_saved_as_webp_with_viewport_size(server_url, tmp_path):
    result = take_screenshot(f"{server_url}/", target_id="lokalny", output_dir=tmp_path)
    assert result.ok, result.error_message
    assert result.status_code == 200
    path = Path(result.path)
    assert path.parent == tmp_path
    assert path.name.startswith("lokalny_") and path.suffix == ".webp"
    assert path.stat().st_size == result.size_bytes > 0
    with Image.open(path) as image:
        assert image.format == "WEBP"
        assert image.size == (1280, 720)


def test_full_page_captures_whole_page(server_url, tmp_path):
    result = take_screenshot(f"{server_url}/dluga", output_dir=tmp_path, full_page=True)
    assert result.ok, result.error_message
    with Image.open(result.path) as image:
        assert image.size[1] >= 2000


def test_server_error_page_is_still_captured(server_url, tmp_path):
    result = take_screenshot(f"{server_url}/blad", output_dir=tmp_path)
    assert result.ok
    assert result.status_code == 500


def test_failures_do_not_stop_next_screenshots(server_url, tmp_path):
    with ScreenshotTaker(tmp_path, timeout_s=1) as taker:
        refused = taker.take(f"http://127.0.0.1:{_free_port()}/", target_id="odmowa")
        slow = taker.take(f"{server_url}/wolna", target_id="wolna")
        ok = taker.take(f"{server_url}/", target_id="dobry")

    assert not refused.ok and refused.error_type == ErrorType.CONNECTION_REFUSED
    assert refused.path is None
    assert not slow.ok and slow.error_type == ErrorType.TIMEOUT
    assert ok.ok
    assert [p.name.split("_")[0] for p in tmp_path.iterdir()] == ["dobry"]
