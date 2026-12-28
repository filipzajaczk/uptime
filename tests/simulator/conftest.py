"""Wspólne fixture testów symulatora: prawdziwy serwer uvicorn na 127.0.0.1.

Ruch idzie tylko na lokalny port, zgodnie z docs/zalozenia.md („Bezpieczeństwo testów”).
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Callable, Iterator

import pytest
import uvicorn
from fastapi import FastAPI

from simulator.main import create_app

# Krótkie opóźnienie domyślne, żeby testy w CI trwały sekundy, a nie minuty.
TEST_DELAY_S = 0.2


class LiveServer:
    def __init__(self, app: FastAPI) -> None:
        self.app = app
        # Jak w Dockerfile (--no-server-header): nagłówek server ustawia cel, nie uvicorn.
        config = uvicorn.Config(
            app, host="127.0.0.1", port=0, log_level="critical", server_header=False
        )
        self._server = uvicorn.Server(config)
        self._thread = threading.Thread(target=self._server.run, daemon=True)

    def start(self) -> None:
        self._thread.start()
        deadline = time.monotonic() + 10
        while not self._server.started:
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("serwer symulatora nie wystartował")
            time.sleep(0.01)
        port = self._server.servers[0].sockets[0].getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=10)


@pytest.fixture
def live_simulator() -> Iterator[Callable[..., LiveServer]]:
    """Fabryka serwerów: live_simulator(**kwargs) przekazuje kwargs do create_app."""
    servers: list[LiveServer] = []

    def start(**kwargs) -> LiveServer:
        kwargs.setdefault("delay", TEST_DELAY_S)
        server = LiveServer(create_app(**kwargs))
        server.start()
        servers.append(server)
        return server

    yield start
    for server in servers:
        server.stop()


@pytest.fixture
def simulator_url(live_simulator: Callable[..., LiveServer]) -> str:
    return live_simulator().url


class LiveHttps:
    """Symulator z HTTPS: serwer HTTP i trzy serwery TLS (valid, expiring, expired) na portach 0."""

    def __init__(self, ca_dir, **kwargs) -> None:
        from simulator.serve import build_servers, serve
        from simulator.tls import PROFILES, enable_tls

        kwargs.setdefault("delay", TEST_DELAY_S)
        self.app = create_app(**kwargs)
        enable_tls(self.app, ca_dir, {name: 0 for name in PROFILES})
        self.ca_file = str(ca_dir / "ca.pem")
        self._servers = build_servers(
            self.app, host="127.0.0.1", http_port=0, log_level="critical"
        )
        self._thread = threading.Thread(
            target=lambda: asyncio.run(serve(self._servers)), daemon=True
        )

    def start(self) -> None:
        self._thread.start()
        deadline = time.monotonic() + 10
        while not all(server.started for server in self._servers):
            if time.monotonic() > deadline or not self._thread.is_alive():
                raise RuntimeError("serwery symulatora nie wystartowały")
            time.sleep(0.01)
        http, *https = (s.servers[0].sockets[0].getsockname()[1] for s in self._servers)
        self.url = f"http://127.0.0.1:{http}"
        self.ports = dict(zip(self.app.state.certs, https, strict=True))

    def stop(self) -> None:
        for server in self._servers:
            server.should_exit = True
        self._thread.join(timeout=10)


@pytest.fixture
def live_https(tmp_path) -> Iterator[LiveHttps]:
    server = LiveHttps(tmp_path / "ca")
    server.start()
    yield server
    server.stop()
