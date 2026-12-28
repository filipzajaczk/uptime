"""Worker sprawdzeń na VM3: dostępność (F2) i kontrole okresowe (F3, F4).

Pętla dostępności pobiera zadania z backendu, wykonuje check_http / check_tcp / check_icmp
i odsyła wyniki.
Nieudane sprawdzenie potwierdza kilkoma szybkimi ponowieniami, a alert wysyła wtedy,
gdy backend zgłosi zmianę stanu celu.
Pętla kontroli okresowych działa obok, we własnym wątku: pobiera GET /worker/checks
(certyfikat, nagłówki, treść, DNS, WHOIS), wykonuje kontrolę i odsyła migawkę do POST /worker/snapshots.
Format API: docs/api.md. Awarie API i pojedynczych sprawdzeń nie zatrzymują workera.

Konfiguracja (zmienne środowiskowe):

    WORKER_API_URL              adres backendu, np. http://192.168.1.31:8000 (wymagany)
    WORKER_TOKEN                token API workera (wymagany)
    WORKER_CONCURRENCY          liczba równoległych sprawdzeń, domyślnie 4
    WORKER_POLL_SECONDS         odstęp między odpytaniami API, domyślnie 5
    WORKER_CHECK_TIMEOUT        limit czasu sprawdzenia w sekundach, domyślnie 10
    WORKER_CONFIRM_RETRIES      liczba ponowień potwierdzających awarię, domyślnie 3
    WORKER_CONFIRM_DELAY_SECONDS  odstęp między ponowieniami, domyślnie 5
    WORKER_PERIODIC_CONCURRENCY   liczba równoległych kontroli okresowych, domyślnie 2; 0 je wyłącza
    WORKER_CA_FILE              plik PEM z dodatkowym zaufanym CA (np. CA symulatora na VM2),
                                dla sprawdzeń HTTPS i kontroli certyfikatu, nagłówków i treści
    SLACK_WEBHOOK_URL           adres webhooka Slacka (sekret)
    DISCORD_WEBHOOK_URL         adres webhooka Discorda (sekret); bez obu webhooków alerty są wyłączone

Uruchomienie lokalne:

    WORKER_API_URL=http://localhost:8000 WORKER_TOKEN=... python -m checker.worker
"""

from __future__ import annotations

import json
import os
import signal
import ssl
import sys
import threading
from collections.abc import Callable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx
from dotenv import load_dotenv

from checker.alerts import (
    AlertError,
    Channel,
    configured_channels,
    missing_webhooks_message,
    post_webhook,
    snapshot_alert_content,
)
from checker.availability import (
    DEFAULT_TIMEOUT,
    CheckResult,
    ErrorType,
    check_http,
    check_icmp,
    check_tcp,
    tls_verify,
)
from checker.checks import CHECKS, run_periodic_check

DEFAULT_CONCURRENCY = 4
DEFAULT_PERIODIC_CONCURRENCY = 2
# Rodzaje kontroli okresowych, o które ten worker pyta backend. DNS i WHOIS dochodzą osobno.
PERIODIC_KINDS: tuple[str, ...] = tuple(kind.value for kind in CHECKS)
# Backend bez /worker/checks (starsza wersja) odpowiada 404: pytamy wtedy rzadko i bez szumu w logu.
CHECKS_UNAVAILABLE_WAIT_S = 60.0
DEFAULT_POLL_S = 5.0
API_TIMEOUT_S = 10.0
MAX_BACKOFF_S = 60.0
# Backend odrzuca duplikaty po target_id + checked_at (docs/api.md), więc wysyłkę można ponawiać.
SEND_ATTEMPTS = 3
ALERT_ATTEMPTS = 3
DEFAULT_CONFIRM_RETRIES = 3
DEFAULT_CONFIRM_DELAY_S = 5.0
# Rezerwacja celu w backendzie trwa 120 s, ponowienia muszą się w niej zmieścić.
CLAIM_S = 120.0


class ConfigError(ValueError):
    """Błędna konfiguracja workera."""


@dataclass(frozen=True)
class WorkerConfig:
    api_url: str
    token: str
    concurrency: int = DEFAULT_CONCURRENCY
    poll_s: float = DEFAULT_POLL_S
    check_timeout_s: float = DEFAULT_TIMEOUT
    retry_delay_s: float = 1.0
    confirm_retries: int = DEFAULT_CONFIRM_RETRIES
    confirm_delay_s: float = DEFAULT_CONFIRM_DELAY_S
    periodic_concurrency: int = DEFAULT_PERIODIC_CONCURRENCY
    ca_file: str | None = None


def load_config(env: Mapping[str, str] = os.environ) -> WorkerConfig:
    api_url = env.get("WORKER_API_URL", "").strip().rstrip("/")
    token = env.get("WORKER_TOKEN", "").strip()
    if not api_url:
        raise ConfigError("brak WORKER_API_URL")
    if not token:
        raise ConfigError("brak WORKER_TOKEN")
    try:
        concurrency = int(env.get("WORKER_CONCURRENCY", DEFAULT_CONCURRENCY))
        poll_s = float(env.get("WORKER_POLL_SECONDS", DEFAULT_POLL_S))
        check_timeout_s = float(env.get("WORKER_CHECK_TIMEOUT", DEFAULT_TIMEOUT))
        confirm_retries = int(env.get("WORKER_CONFIRM_RETRIES", DEFAULT_CONFIRM_RETRIES))
        confirm_delay_s = float(env.get("WORKER_CONFIRM_DELAY_SECONDS", DEFAULT_CONFIRM_DELAY_S))
        periodic_concurrency = int(
            env.get("WORKER_PERIODIC_CONCURRENCY", DEFAULT_PERIODIC_CONCURRENCY)
        )
    except ValueError as exc:
        raise ConfigError(f"niepoprawna liczba w konfiguracji: {exc}") from None
    if concurrency < 1:
        raise ConfigError("WORKER_CONCURRENCY musi być co najmniej 1")
    if poll_s <= 0 or check_timeout_s <= 0:
        raise ConfigError("WORKER_POLL_SECONDS i WORKER_CHECK_TIMEOUT muszą być dodatnie")
    if confirm_retries < 0 or confirm_delay_s < 0:
        raise ConfigError("ponowienia nie mogą być ujemne")
    if periodic_concurrency < 0:
        raise ConfigError("WORKER_PERIODIC_CONCURRENCY nie może być ujemne")
    ca_file = env.get("WORKER_CA_FILE", "").strip() or None
    if ca_file is not None:
        # Błąd w pliku CA wychodzi przy starcie, a nie dopiero jako `tls` przy każdym celu HTTPS.
        try:
            tls_verify(ca_file)
        except (OSError, ssl.SSLError) as exc:
            raise ConfigError(f"WORKER_CA_FILE: nie można wczytać CA z {ca_file}: {exc}") from None
    if check_timeout_s + confirm_retries * (confirm_delay_s + check_timeout_s) >= CLAIM_S:
        raise ConfigError(f"ponowienia muszą zmieścić się w rezerwacji celu ({CLAIM_S:g} s)")
    return WorkerConfig(
        api_url,
        token,
        concurrency,
        poll_s,
        check_timeout_s,
        confirm_retries=confirm_retries,
        confirm_delay_s=confirm_delay_s,
        periodic_concurrency=periodic_concurrency,
        ca_file=ca_file,
    )


_LOG_LOCK = threading.Lock()


def _log(event: str, **fields: Any) -> None:
    # print() pisze tekst i znak nowej linii osobno, więc wątki dostępności i kontroli okresowych
    # potrafiły skleić dwa zdarzenia w jednej linii. Cała linia idzie jednym zapisem pod blokadą.
    line = json.dumps({"event": event, **fields}, ensure_ascii=False) + "\n"
    with _LOG_LOCK:
        sys.stdout.write(line)
        sys.stdout.flush()


class ApiClient:
    """Klient API workera (docs/api.md). Błędy HTTP i sieci zgłasza jako httpx.HTTPError."""

    def __init__(self, base_url: str, token: str, timeout: float = API_TIMEOUT_S) -> None:
        self._client = httpx.Client(
            base_url=base_url,
            headers={"Authorization": f"Bearer {token}"},
            timeout=timeout,
        )

    def get_jobs(self, limit: int) -> list[dict]:
        response = self._client.get("/api/v1/worker/jobs", params={"limit": limit})
        response.raise_for_status()
        return response.json()

    def post_result(self, payload: dict) -> dict:
        response = self._client.post("/api/v1/worker/results", json=payload)
        response.raise_for_status()
        return response.json()

    def get_checks(self, kinds: tuple[str, ...], limit: int) -> list[dict]:
        response = self._client.get(
            "/api/v1/worker/checks", params={"kinds": ",".join(kinds), "limit": limit}
        )
        response.raise_for_status()
        return response.json()

    def post_snapshot(self, payload: dict) -> dict:
        response = self._client.post("/api/v1/worker/snapshots", json=payload)
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._client.close()


def _split_host_port(address: str) -> tuple[str, int]:
    host, sep, port = address.rpartition(":")
    if not sep or not host:
        raise ValueError(f"oczekiwano adresu host:port, jest {address!r}")
    return host.strip("[]"), int(port)


def run_check(job: dict, timeout: float, ca_file: str | None = None) -> CheckResult:
    """Wykonuje sprawdzenie; błąd zamienia na wynik, żeby nie przerwać pracy workera."""
    url = job["url"]
    try:
        if job["protocol"] == "tcp":
            return check_tcp(*_split_host_port(url), timeout=timeout)
        if job["protocol"] == "icmp":
            return check_icmp(url, timeout=timeout)
        return check_http(url, timeout=timeout, verify=tls_verify(ca_file))
    except Exception as exc:
        return CheckResult(
            target=url,
            ok=False,
            error_type=ErrorType.OTHER,
            error_message=str(exc) or type(exc).__name__,
        )


def confirm_failure(job: dict, config: WorkerConfig, stop: threading.Event) -> bool | None:
    """Ponawia sprawdzenie. True: awaria potwierdzona, False: cel odpowiedział, None: stop."""
    # Trwającej awarii nie potwierdzamy ponownie, żeby nie obciążać celu i nie blokować wątków.
    if job.get("status") == "down":
        return True
    for _ in range(config.confirm_retries):
        if stop.wait(config.confirm_delay_s):
            return None
        if run_check(job, config.check_timeout_s, config.ca_file).ok:
            _log("failure_not_confirmed", target_id=job["target_id"])
            return False
    return True


def build_payload(
    job: dict, result: CheckResult, checked_at: datetime, confirmed: bool = False
) -> dict:
    """CheckResult nie zna identyfikatora z bazy ani czasu, więc dokleja je worker."""
    return {
        "target_id": job["target_id"],
        "checked_at": checked_at.isoformat(),
        **result.to_dict(),
        "confirmed": confirmed,
    }


def _is_retryable(exc: httpx.HTTPError) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code >= 500
    return True


def _post_with_retries(
    post: Callable[[dict], dict],
    payload: dict,
    config: WorkerConfig,
    stop: threading.Event,
    error_event: str,
) -> dict | None:
    """Wysyła treść i zwraca odpowiedź API. Odrzucona treść (4xx) nie jest ponawiana.

    Ponawianie jest bezpieczne: backend rozpoznaje powtórkę po target_id i czasie (docs/api.md).
    """
    delay = config.retry_delay_s
    for attempt in range(1, SEND_ATTEMPTS + 1):
        try:
            return post(payload)
        except httpx.HTTPError as exc:
            _log(error_event, target_id=payload["target_id"], attempt=attempt, error=repr(exc))
            if not _is_retryable(exc) or attempt == SEND_ATTEMPTS or stop.wait(delay):
                return None
            delay *= 2
    return None


def send_result(
    client: ApiClient, payload: dict, config: WorkerConfig, stop: threading.Event
) -> dict | None:
    """Odsyła wynik sprawdzenia dostępności i zwraca odpowiedź API."""
    return _post_with_retries(client.post_result, payload, config, stop, "result_error")


def send_snapshot(
    client: ApiClient, payload: dict, config: WorkerConfig, stop: threading.Event
) -> dict | None:
    """Odsyła migawkę kontroli okresowej i zwraca odpowiedź API."""
    return _post_with_retries(client.post_snapshot, payload, config, stop, "snapshot_error")


def send_alert(
    alert: dict | None,
    job: dict,
    result: CheckResult,
    config: WorkerConfig,
    stop: threading.Event,
) -> None:
    """Wysyła alert o awarii lub powrocie wskazany przez backend na każdy ustawiony kanał.

    Błąd kanału nie zatrzymuje workera ani pozostałych kanałów. Ponawiamy tylko kanał,
    który zawiódł, żeby na działający kanał nie trafiały duplikaty.
    """
    if alert is None:
        return

    def build(channel: Channel) -> dict:
        if alert["type"] == "down":
            return channel.build_down(result)
        return channel.build_up(job["url"], alert.get("downtime_seconds"))

    _deliver(build, {"target_id": job["target_id"]}, {"type": alert["type"]}, config, stop)


def _deliver(
    build: Callable[[Channel], dict],
    ids: dict[str, Any],
    details: dict[str, Any],
    config: WorkerConfig,
    stop: threading.Event,
) -> None:
    """Wysyła wiadomość na każdy ustawiony kanał, każdy z własnymi ponowieniami.

    Ponawiamy tylko kanał, który zawiódł, żeby na działający nie trafiały duplikaty.
    `ids` i `details` trafiają do logu: pierwsze przed nazwą kanału, drugie po niej.
    """
    channels = configured_channels()
    if not channels:
        _log("alert_error", **ids, error=missing_webhooks_message())
        return
    for channel, url in channels:
        payload = build(channel)
        for attempt in range(1, ALERT_ATTEMPTS + 1):
            try:
                post_webhook(channel, url, payload)
            except AlertError as exc:
                _log("alert_error", **ids, channel=channel.name, attempt=attempt, error=str(exc))
                if attempt == ALERT_ATTEMPTS or stop.wait(config.retry_delay_s):
                    break
            else:
                _log("alert_sent", **ids, channel=channel.name, **details)
                break


def process_job(client: ApiClient, job: dict, config: WorkerConfig, stop: threading.Event) -> None:
    """Obsługuje jedno zadanie; nie rzuca wyjątków. Bez wyniku rezerwacja celu po prostu wygasa."""
    try:
        if job["protocol"] not in ("http", "https", "tcp", "icmp"):
            _log("job_skipped", target_id=job["target_id"], protocol=job["protocol"])
            return
        # Początek, a nie koniec sprawdzenia: długi timeout nie przesuwa kolejnych terminów.
        checked_at = datetime.now(UTC)
        result = run_check(job, config.check_timeout_s, config.ca_file)
        confirmed = False if result.ok else confirm_failure(job, config, stop)
        if confirmed is None:
            return
        payload = build_payload(job, result, checked_at, confirmed)
        response = send_result(client, payload, config, stop)
        if response is None:
            return
        _log(
            "checked",
            target_id=job["target_id"],
            ok=result.ok,
            confirmed=confirmed,
            status_code=result.status_code,
            error_type=payload["error_type"],
        )
        send_alert(response.get("alert"), job, result, config, stop)
    except Exception as exc:
        _log("job_error", job=job, error=repr(exc))


def send_snapshot_alert(
    alert: dict | None, job: dict, config: WorkerConfig, stop: threading.Event
) -> None:
    """Wysyła alert z kontroli okresowej: zmiana WHOIS/DNS albo kończący się certyfikat.

    Typy i pola są w docs/api.md, „Alerty z kontroli okresowych”. Nieznany typ zapisujemy
    w logu zamiast wysyłać pustą wiadomość.
    """
    if alert is None:
        return
    ids = {"target_id": job["target_id"]}
    details = {"type": alert.get("type"), "kind": job["kind"]}
    try:
        snapshot_alert_content(job["url"], alert)
    except (KeyError, TypeError, ValueError) as exc:
        _log("alert_error", **ids, **details, error=f"niepoprawny alert: {exc!r}")
        return
    _deliver(lambda channel: channel.build_snapshot(job["url"], alert), ids, details, config, stop)


def process_check(client: ApiClient, job: dict, config: WorkerConfig, stop: threading.Event) -> None:
    """Obsługuje jedną kontrolę okresową; nie rzuca wyjątków. Bez migawki rezerwacja wygasa."""
    try:
        # Jak w dostępności: czas początku kontroli, a nie końca (docs/api.md).
        captured_at = datetime.now(UTC)
        try:
            snapshot = run_periodic_check(job, config.check_timeout_s, config.ca_file)
        except ValueError:
            _log("job_skipped", target_id=job["target_id"], kind=job.get("kind"))
            return
        payload = snapshot.to_payload(job["target_id"], captured_at)
        response = send_snapshot(client, payload, config, stop)
        if response is None:
            return
        _log(
            "snapshot",
            target_id=job["target_id"],
            kind=payload["kind"],
            ok=snapshot.ok,
            error_type=payload["error_type"],
            changed=response.get("changed"),
        )
        send_snapshot_alert(response.get("alert"), job, config, stop)
    except Exception as exc:
        _log("check_error", job=job, error=repr(exc))


def run_periodic_cycle(
    client: ApiClient,
    config: WorkerConfig,
    pool: ThreadPoolExecutor,
    stop: threading.Event,
) -> int:
    """Pobiera kontrole okresowe i wykonuje je równolegle. Zwraca liczbę zadań."""
    jobs = client.get_checks(PERIODIC_KINDS, config.periodic_concurrency)
    list(pool.map(lambda job: process_check(client, job, config, stop), jobs))
    return len(jobs)


def run_periodic(client: ApiClient, config: WorkerConfig, stop: threading.Event) -> None:
    """Pętla kontroli okresowych. Jej błędy nie spowalniają sprawdzeń dostępności."""
    backoff = config.poll_s
    unavailable = False
    with ThreadPoolExecutor(max_workers=config.periodic_concurrency) as pool:
        while not stop.is_set():
            try:
                count = run_periodic_cycle(client, config, pool, stop)
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code != 404:
                    _log("checks_api_error", error=repr(exc), retry_in_s=backoff)
                    stop.wait(backoff)
                    backoff = min(backoff * 2, MAX_BACKOFF_S)
                    continue
                # Backend jeszcze bez /worker/checks: jeden wpis w logu, potem ciche ponawianie.
                if not unavailable:
                    _log("checks_unavailable", retry_in_s=CHECKS_UNAVAILABLE_WAIT_S)
                    unavailable = True
                stop.wait(CHECKS_UNAVAILABLE_WAIT_S)
                continue
            except (httpx.HTTPError, ValueError) as exc:
                _log("checks_api_error", error=repr(exc), retry_in_s=backoff)
                stop.wait(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                continue
            if unavailable:
                _log("checks_available")
                unavailable = False
            backoff = config.poll_s
            # Pełna paczka oznacza, że w kolejce może czekać więcej kontroli.
            if count < config.periodic_concurrency:
                stop.wait(config.poll_s)


def run_cycle(
    client: ApiClient,
    config: WorkerConfig,
    pool: ThreadPoolExecutor,
    stop: threading.Event,
) -> int:
    """Pobiera zadania i wykonuje je równolegle. Zwraca liczbę zadań."""
    jobs = client.get_jobs(config.concurrency)
    list(pool.map(lambda job: process_job(client, job, config, stop), jobs))
    return len(jobs)


def run(client: ApiClient, config: WorkerConfig, stop: threading.Event) -> None:
    """Uruchamia pętlę kontroli okresowych w tle i pętlę dostępności; po stop kończy obie."""
    periodic: threading.Thread | None = None
    if config.periodic_concurrency > 0:
        periodic = threading.Thread(
            target=run_periodic, args=(client, config, stop), name="periodic", daemon=True
        )
        periodic.start()
    try:
        run_availability(client, config, stop)
    finally:
        stop.set()
        if periodic is not None:
            periodic.join()


def run_availability(client: ApiClient, config: WorkerConfig, stop: threading.Event) -> None:
    """Pętla dostępności: działa do ustawienia stop, a przy awarii API czeka coraz dłużej."""
    backoff = config.poll_s
    with ThreadPoolExecutor(max_workers=config.concurrency) as pool:
        while not stop.is_set():
            try:
                count = run_cycle(client, config, pool, stop)
            except (httpx.HTTPError, ValueError) as exc:
                _log("api_error", error=repr(exc), retry_in_s=backoff)
                stop.wait(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_S)
                continue
            backoff = config.poll_s
            # Pełna paczka oznacza, że w kolejce może czekać więcej zadań.
            if count < config.concurrency:
                stop.wait(config.poll_s)


def main() -> int:
    load_dotenv()
    try:
        config = load_config()
    except ConfigError as exc:
        print(f"Błąd konfiguracji: {exc}", file=sys.stderr)
        return 2
    stop = threading.Event()
    # docker stop wysyła SIGTERM; kończymy po bieżących sprawdzeniach.
    signal.signal(signal.SIGTERM, lambda signum, frame: stop.set())
    signal.signal(signal.SIGINT, lambda signum, frame: stop.set())
    channels = [channel.name for channel, _ in configured_channels()]
    _log(
        "started",
        api_url=config.api_url,
        concurrency=config.concurrency,
        periodic_kinds=list(PERIODIC_KINDS) if config.periodic_concurrency else [],
        periodic_concurrency=config.periodic_concurrency,
        alert_channels=channels,
        ca_file=config.ca_file,
    )
    if not channels:
        _log("alerts_disabled", reason=missing_webhooks_message())
    client = ApiClient(config.api_url, config.token)
    try:
        run(client, config, stop)
    finally:
        client.close()
    _log("stopped")
    return 0


if __name__ == "__main__":
    sys.exit(main())
