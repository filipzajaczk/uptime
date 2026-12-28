"""Worker zrzutów ekranu na VM3 (funkcja F5).

Pobiera zadania z GET /api/v1/worker/checks?kinds=screenshot, robi zrzut celu, porównuje go
z poprzednim zrzutem (previous_screenshot_id z zadania, obraz z GET /screenshots/{id}.webp)
i wysyła zrzut z obrazem różnicy do POST /api/v1/worker/screenshots. Format API: docs/api.md.

Zrzuty robimy po kolei jedną przeglądarką, po jednym zadaniu naraz, żeby zmieścić się
w 2 GB RAM na VM3 (obok workera sprawdzeń). Awarie API i pojedynczych zrzutów nie
zatrzymują workera.

Konfiguracja (zmienne środowiskowe):

    WORKER_API_URL                adres backendu, np. http://192.168.1.31:8000 (wymagany)
    WORKER_TOKEN                  token API workera, ten sam co workera sprawdzeń (wymagany)
    SCREENSHOT_POLL_SECONDS       odstęp między pytaniami o zadania, gdy kolejka jest pusta,
                                  domyślnie 30
    SCREENSHOT_FULL_PAGE          1 = zrzut całej strony, domyślnie 0 (okno 1280×720)
    SCREENSHOT_TIMEOUT_SECONDS    limit czasu ładowania strony, domyślnie 30

Uruchomienie lokalne:

    WORKER_API_URL=http://localhost:8000 WORKER_TOKEN=... python -m screenshots.worker
"""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

import httpx

from screenshots.capture import DEFAULT_TIMEOUT_S, ScreenshotResult, ScreenshotTaker
from screenshots.compare import Comparison, compare_screenshots, image_hash, image_size

DEFAULT_POLL_S = 30.0
API_TIMEOUT_S = 30.0
# Pusta odpowiedź API albo jego awaria: następna próba po minucie, a nie co kilka sekund.
API_UNAVAILABLE_WAIT_S = 60.0
POST_ATTEMPTS = 3
POST_RETRY_DELAY_S = 5.0
# Limit backendu na jeden plik (docs/api.md). Większy zrzut odsyłamy jako nieudany.
MAX_IMAGE_BYTES = 5 * 1024 * 1024


class ConfigError(ValueError):
    """Błędna konfiguracja workera."""


@dataclass(frozen=True)
class WorkerConfig:
    api_url: str
    token: str
    poll_s: float = DEFAULT_POLL_S
    full_page: bool = False
    timeout_s: float = DEFAULT_TIMEOUT_S
    post_retry_delay_s: float = POST_RETRY_DELAY_S


def load_config(env: Mapping[str, str] = os.environ) -> WorkerConfig:
    api_url = env.get("WORKER_API_URL", "").strip().rstrip("/")
    token = env.get("WORKER_TOKEN", "").strip()
    if not api_url:
        raise ConfigError("ustaw WORKER_API_URL, np. http://192.168.1.31:8000")
    if not token:
        raise ConfigError("ustaw WORKER_TOKEN (ten sam co w .env backendu)")
    try:
        poll_s = float(env.get("SCREENSHOT_POLL_SECONDS", DEFAULT_POLL_S))
        timeout_s = float(env.get("SCREENSHOT_TIMEOUT_SECONDS", DEFAULT_TIMEOUT_S))
    except ValueError as exc:
        raise ConfigError(f"niepoprawna liczba w konfiguracji: {exc}") from None
    if poll_s < 1:
        raise ConfigError("SCREENSHOT_POLL_SECONDS: co najmniej 1")
    if timeout_s <= 0:
        raise ConfigError("SCREENSHOT_TIMEOUT_SECONDS: liczba dodatnia")
    return WorkerConfig(
        api_url=api_url,
        token=token,
        poll_s=poll_s,
        full_page=env.get("SCREENSHOT_FULL_PAGE", "0") == "1",
        timeout_s=timeout_s,
    )


def _log(event: str, **fields: Any) -> None:
    print(json.dumps({"event": event, **fields}, ensure_ascii=False, default=str), flush=True)


class ApiClient:
    """Wywołania API workera zrzutów. `client` pozwala podać gotowego klienta httpx w testach."""

    def __init__(
        self,
        base_url: str,
        token: str,
        timeout: float = API_TIMEOUT_S,
        client: httpx.Client | None = None,
    ) -> None:
        self._client = client or httpx.Client(base_url=base_url, timeout=timeout)
        self._headers = {"Authorization": f"Bearer {token}"}

    def get_jobs(self, limit: int = 1) -> list[dict]:
        # Ten GET rezerwuje zadania (docs/api.md), więc nie ponawiamy go automatycznie.
        response = self._client.get(
            "/api/v1/worker/checks",
            params={"kinds": "screenshot", "limit": limit},
            headers=self._headers,
        )
        response.raise_for_status()
        return response.json()

    def get_screenshot(self, screenshot_id: str) -> bytes | None:
        """Plik poprzedniego zrzutu albo None, gdy backend go nie ma (404)."""
        response = self._client.get(
            f"/api/v1/screenshots/{screenshot_id}.webp", headers=self._headers
        )
        if response.status_code == 404:
            return None
        response.raise_for_status()
        return response.content

    def post_screenshot(self, meta: dict, image: bytes | None, diff: bytes | None) -> dict:
        files: dict[str, tuple] = {"meta": (None, json.dumps(meta), "application/json")}
        if image is not None:
            files["image"] = ("image.webp", image, "image/webp")
        if diff is not None:
            files["diff"] = ("diff.webp", diff, "image/webp")
        response = self._client.post(
            "/api/v1/worker/screenshots", files=files, headers=self._headers
        )
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._client.close()


def build_meta(
    job: dict,
    result: ScreenshotResult,
    image: bytes | None,
    comparison: Comparison | None,
) -> dict:
    """Część `meta` dla POST /worker/screenshots (docs/api.md)."""
    meta: dict[str, Any] = {
        "target_id": job["target_id"],
        "captured_at": result.captured_at.isoformat(),
        "ok": image is not None,
        "error_type": None,
        "error_message": None,
        "hash": None,
        "width": None,
        "height": None,
        "previous_screenshot_id": None,
        "diff_percent": None,
    }
    if image is None:
        meta["error_type"] = result.error_type.value if result.error_type else "other"
        meta["error_message"] = (result.error_message or "zrzut nieudany")[:500]
        return meta
    width, height = image_size(image)
    meta.update(hash=image_hash(image), width=width, height=height)
    if comparison is not None:
        meta["previous_screenshot_id"] = job["previous_screenshot_id"]
        meta["diff_percent"] = comparison.diff_percent
    return meta


def _is_retryable(exc: httpx.HTTPError) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def send_with_retries(
    send: Callable[[], dict], config: WorkerConfig, stop: threading.Event, target_id: str
) -> dict | None:
    """Wysyła zrzut; błąd sieci i 5xx ponawia, 4xx tylko zapisuje w logu (zły zrzut)."""
    for attempt in range(1, POST_ATTEMPTS + 1):
        try:
            return send()
        except httpx.HTTPError as exc:
            retry = _is_retryable(exc) and attempt < POST_ATTEMPTS
            detail = exc.response.text[:300] if isinstance(exc, httpx.HTTPStatusError) else ""
            _log(
                "screenshot_error",
                target_id=target_id,
                attempt=attempt,
                error=str(exc),
                detail=detail,
                retry=retry,
            )
            if not retry or stop.wait(config.post_retry_delay_s * attempt):
                return None
    return None


def compare_with_previous(api: ApiClient, job: dict, image: bytes) -> Comparison | None:
    """Porównanie z poprzednim zrzutem. Brak poprzedniego albo jego pliku: None (jak pierwszy)."""
    previous_id = job.get("previous_screenshot_id")
    if not previous_id:
        return None
    try:
        previous = api.get_screenshot(previous_id)
        if previous is None:
            _log("previous_missing", target_id=job["target_id"], previous_id=previous_id)
            return None
        return compare_screenshots(previous, image)
    except Exception as exc:
        # Uszkodzony albo niedostępny poprzedni zrzut nie blokuje wysłania nowego.
        _log("compare_error", target_id=job["target_id"], previous_id=previous_id, error=repr(exc))
        return None


def process_job(
    api: ApiClient,
    taker: ScreenshotTaker,
    job: dict,
    config: WorkerConfig,
    stop: threading.Event,
) -> None:
    """Jedno zadanie zrzutu; nie rzuca wyjątków. Bez wysłanego wyniku rezerwacja wygasa."""
    target_id = job.get("target_id")
    try:
        result, image = taker.grab(job["url"], target_id)
        if image is not None and len(image) > MAX_IMAGE_BYTES:
            result = ScreenshotResult(
                target_id=result.target_id,
                url=result.url,
                ok=False,
                captured_at=result.captured_at,
                duration_ms=result.duration_ms,
                error_message=f"zrzut ma {len(image)} B, limit API to {MAX_IMAGE_BYTES} B",
            )
            image = None
        comparison = compare_with_previous(api, job, image) if image is not None else None
        meta = build_meta(job, result, image, comparison)
        diff = comparison.diff_webp if comparison is not None else None
        response = send_with_retries(
            lambda: api.post_screenshot(meta, image, diff), config, stop, target_id
        )
        if response is None:
            return
        _log(
            "screenshot",
            target_id=target_id,
            ok=meta["ok"],
            error_type=meta["error_type"],
            status_code=result.status_code,
            size_bytes=len(image) if image is not None else None,
            duration_ms=result.duration_ms,
            diff_percent=meta["diff_percent"],
            changed=response.get("changed"),
        )
    except Exception as exc:
        _log("job_error", target_id=target_id, error=repr(exc))


def run_cycle(
    api: ApiClient, taker: ScreenshotTaker, config: WorkerConfig, stop: threading.Event
) -> int:
    """Pobiera jedno zadanie i je wykonuje. Zwraca liczbę zadań (0 albo 1)."""
    jobs = api.get_jobs(limit=1)
    for job in jobs:
        if stop.is_set():
            break
        process_job(api, taker, job, config, stop)
    return len(jobs)


def run(
    api: ApiClient, taker: ScreenshotTaker, config: WorkerConfig, stop: threading.Event
) -> None:
    unavailable_logged = False
    while not stop.is_set():
        try:
            count = run_cycle(api, taker, config, stop)
        except httpx.HTTPError as exc:
            # Np. backend w trakcie wdrożenia; logujemy raz na serię błędów, nie co minutę.
            if not unavailable_logged:
                _log("checks_unavailable", error=str(exc), retry_in_s=API_UNAVAILABLE_WAIT_S)
                unavailable_logged = True
            stop.wait(API_UNAVAILABLE_WAIT_S)
            continue
        unavailable_logged = False
        if count == 0:
            stop.wait(config.poll_s)


def main() -> int:
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"Błąd konfiguracji: {exc}", file=sys.stderr)
        return 2
    stop = threading.Event()

    def _stop(signum: int, frame: object) -> None:
        # docker stop wysyła SIGTERM: kończymy bieżący zrzut i zamykamy przeglądarkę.
        stop.set()

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    api = ApiClient(config.api_url, config.token)
    _log("started", api_url=config.api_url, full_page=config.full_page, poll_s=config.poll_s)
    try:
        with ScreenshotTaker(full_page=config.full_page, timeout_s=config.timeout_s) as taker:
            run(api, taker, config, stop)
    finally:
        api.close()
    _log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
