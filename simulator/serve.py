"""Start symulatora: HTTP i, gdy podano SIMULATOR_CA_DIR, trzy porty HTTPS w jednym procesie.

Wszystkie serwery obsługują tę samą aplikację, więc cele /t/<id> i ich ustawienia są wspólne
dla HTTP i HTTPS. Z katalogu głównego repozytorium (w kontenerze z /app):

    python -m simulator.serve
    SIMULATOR_CA_DIR=simulator/ca python -m simulator.serve

Bez HTTPS wystarczy też dotychczasowe `uvicorn main:app` z katalogu simulator/.
"""

from __future__ import annotations

import asyncio
import os

import uvicorn
from fastapi import FastAPI

from simulator.main import create_app
from simulator.tls import enable_tls

HTTP_PORT = 8000


class _Server(uvicorn.Server):
    """Serwer z grupy: sygnał zatrzymania (docker stop) kończy wszystkie serwery naraz."""

    def __init__(self, config: uvicorn.Config, group: list[uvicorn.Server]) -> None:
        super().__init__(config)
        self.group = group

    def handle_exit(self, sig, frame) -> None:
        for server in self.group:
            uvicorn.Server.handle_exit(server, sig, frame)


def build_servers(
    app: FastAPI, host: str = "0.0.0.0", http_port: int = HTTP_PORT, log_level: str | None = None
) -> list[uvicorn.Server]:
    """Serwer HTTP i po jednym serwerze HTTPS na każdy endpoint z app.state.certs."""
    group: list[uvicorn.Server] = []
    listeners = [(http_port, None)] + [(ep.port, ep.context) for ep in app.state.certs.values()]
    for port, context in listeners:
        # Bez logu dostępu (dysk VM2) i bez nagłówka server, który ustawia cel (headers).
        config = uvicorn.Config(
            app,
            host=host,
            port=port,
            access_log=False,
            server_header=False,
            lifespan="off",
            log_level=log_level or os.getenv("SIMULATOR_LOG_LEVEL", "info"),
        )
        config.load()
        # Kontekst TLS endpointu: reissue() podmienia w nim certyfikat bez restartu serwera.
        config.ssl = context
        group.append(_Server(config, group))
    return group


async def serve(servers: list[uvicorn.Server]) -> None:
    await asyncio.gather(*(server.serve() for server in servers))


def main() -> None:
    app = create_app()
    ca_dir = os.getenv("SIMULATOR_CA_DIR")
    if ca_dir:
        enable_tls(app, ca_dir)
    asyncio.run(serve(build_servers(app)))


if __name__ == "__main__":
    main()
