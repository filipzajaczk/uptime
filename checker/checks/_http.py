"""Wspólne pobieranie strony dla kontroli nagłówków i treści."""

from __future__ import annotations

import ssl
from dataclasses import dataclass

import httpx

from checker.availability import USER_AGENT, classify_exception, classify_status
from checker.snapshots import Snapshot, SnapshotError, SnapshotKind, failed

# Więcej nie czytamy: limit pamięci workera na VM3 to 256 MB, a treść i tak przycinamy.
MAX_BODY_BYTES = 2_000_000
MAX_REDIRECTS = 5


@dataclass(frozen=True)
class Page:
    status_code: int
    headers: httpx.Headers
    body: bytes
    encoding: str
    content_type: str


def fetch(url: str, timeout: float, max_bytes: int = MAX_BODY_BYTES, verify: bool | ssl.SSLContext = True) -> Page:
    """GET z przekierowaniami jak w check_http; czyta najwyżej max_bytes treści."""
    if "://" not in url:
        url = f"https://{url}"
    with httpx.Client(
        timeout=timeout,
        follow_redirects=True,
        max_redirects=MAX_REDIRECTS,
        headers={"User-Agent": USER_AGENT},
        verify=verify,
    ) as client, client.stream("GET", url) as response:
        chunks: list[bytes] = []
        size = 0
        for chunk in response.iter_bytes():
            chunks.append(chunk)
            size += len(chunk)
            if size >= max_bytes:
                break
        return Page(
            status_code=response.status_code,
            headers=response.headers,
            body=b"".join(chunks)[:max_bytes],
            encoding=response.charset_encoding or "utf-8",
            content_type=response.headers.get("content-type", "").split(";")[0].strip().lower(),
        )


def fetch_failure(kind: SnapshotKind, exc: BaseException) -> Snapshot:
    return failed(kind, SnapshotError(classify_exception(exc).value), str(exc) or type(exc).__name__)


def status_failure(kind: SnapshotKind, page: Page) -> Snapshot | None:
    """Strona błędu (4xx, 5xx) nie jest stanem celu do porównania, więc migawka jest nieudana.

    Inaczej każda awaria wyglądałaby jak zmiana treści i nagłówków, a powrót jak druga zmiana.
    """
    error = classify_status(page.status_code)
    if error is None:
        return None
    return failed(kind, SnapshotError(error.value), f"HTTP {page.status_code}")
