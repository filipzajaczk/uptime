"""Zrzuty ekranu celów (podstawa funkcji F5).

Jedna przeglądarka Chromium jest współdzielona przez kolejne zrzuty, a każdy zrzut
dostaje świeży kontekst (bez ciasteczek i pamięci podręcznej poprzedniego celu).
Zrzuty zapisujemy jako bezstratny WebP: piksele są identyczne z PNG (drobny tekst i porównanie
„przed/po” bez artefaktów kompresji), a pliki mniejsze od PNG (docs/zrzuty-ekranu.md).

Użycie z linii poleceń:

    python -m screenshots.capture http://192.168.1.32/
    python -m screenshots.capture http://192.168.1.32/ --full-page --output-dir zrzuty
"""

from __future__ import annotations

import argparse
import io
import json
import re
import sys
import time
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from enum import Enum
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from PIL import Image
from playwright.sync_api import Browser, Playwright, sync_playwright
from playwright.sync_api import Error as PlaywrightError
from playwright.sync_api import TimeoutError as PlaywrightTimeoutError

DEFAULT_OUTPUT_DIR = Path("screenshots_output")
DEFAULT_TIMEOUT_S = 30.0
DEFAULT_VIEWPORT = (1280, 720)
# Chwila na dorysowanie strony po zdarzeniu load (czcionki, leniwe obrazki).
# Nie czekamy na "networkidle": strony z ciągłym ruchem (reklamy, analityka) nigdy go nie osiągają.
SETTLE_MS = 500
# W kontenerze /dev/shm ma domyślnie 64 MB, za mało dla Chromium przy większych stronach.
CHROMIUM_ARGS = ["--disable-dev-shm-usage"]


class ErrorType(str, Enum):
    """Typy błędów o tych samych nazwach co w checker.availability.

    Nie importujemy checkera, żeby obraz zrzutów nie potrzebował jego zależności.
    """

    TIMEOUT = "timeout"
    DNS = "dns"
    TLS = "tls"
    CONNECTION_REFUSED = "connection_refused"
    OTHER = "other"


@dataclass(frozen=True)
class ScreenshotResult:
    target_id: str
    url: str
    ok: bool
    captured_at: datetime
    path: str | None = None
    size_bytes: int | None = None
    duration_ms: float | None = None
    status_code: int | None = None
    """Kod HTTP strony; zrzut strony z błędem 5xx też jest wykonywany (materiał dowodowy)."""
    error_type: ErrorType | None = None
    error_message: str | None = None

    def to_dict(self) -> dict:
        data = asdict(self)
        data["captured_at"] = self.captured_at.isoformat()
        if self.error_type is not None:
            data["error_type"] = self.error_type.value
        return data


# Chromium zgłasza błędy sieci tekstem "net::ERR_...", Playwright nie ma na nie osobnych wyjątków.
_NET_ERRORS = (
    ("ERR_NAME_NOT_RESOLVED", ErrorType.DNS),
    ("ERR_NAME_RESOLUTION_FAILED", ErrorType.DNS),
    ("ERR_CONNECTION_REFUSED", ErrorType.CONNECTION_REFUSED),
    ("ERR_CERT_", ErrorType.TLS),
    ("ERR_SSL_", ErrorType.TLS),
    ("TIMED_OUT", ErrorType.TIMEOUT),
)


def classify_error(exc: BaseException) -> ErrorType:
    if isinstance(exc, PlaywrightTimeoutError):
        return ErrorType.TIMEOUT
    message = str(exc)
    for marker, error_type in _NET_ERRORS:
        if marker in message:
            return error_type
    return ErrorType.OTHER


_UNSAFE_CHARS = re.compile(r"[^A-Za-z0-9_.-]+")


def safe_target_id(value: str) -> str:
    """Identyfikator celu bezpieczny jako część nazwy pliku (bez / \\ .. itp.)."""
    cleaned = _UNSAFE_CHARS.sub("_", value).strip("._")
    return cleaned[:100] or "cel"


def default_target_id(url: str) -> str:
    return safe_target_id(urlsplit(url).netloc or url)


def screenshot_filename(target_id: str, at: datetime) -> str:
    # Mikrosekundy w nazwie, żeby dwa szybkie zrzuty tego samego celu się nie nadpisały.
    return f"{safe_target_id(target_id)}_{at.astimezone(UTC):%Y%m%dT%H%M%S%fZ}.webp"


def png_to_webp(png: bytes) -> bytes:
    # Playwright zapisuje tylko PNG i JPEG, więc WebP robimy z PNG przez Pillow.
    # Bezstratnie: kompresja stratna przy zmianie jednej cyfry zmienia piksele w całym
    # obrazie, co psuje porównanie „przed/po” (pomiar w docs/zrzuty-ekranu.md).
    with Image.open(io.BytesIO(png)) as image:
        buffer = io.BytesIO()
        image.save(buffer, format="WEBP", lossless=True)
    return buffer.getvalue()


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def _first_line(exc: BaseException) -> str:
    # Błędy Playwrighta mają po pierwszej linii długi "Call log", który nie mieści się w alercie.
    text = str(exc).strip()
    return text.splitlines()[0] if text else type(exc).__name__


class ScreenshotTaker:
    """Robi kolejne zrzuty jedną przeglądarką. Używać jako menedżera kontekstu:

        with ScreenshotTaker("zrzuty") as taker:
            result = taker.take("http://192.168.1.32/", target_id="symulator")
    """

    def __init__(
        self,
        output_dir: str | Path = DEFAULT_OUTPUT_DIR,
        *,
        viewport: tuple[int, int] = DEFAULT_VIEWPORT,
        full_page: bool = False,
        timeout_s: float = DEFAULT_TIMEOUT_S,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.viewport = viewport
        self.full_page = full_page
        self.timeout_s = timeout_s
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None

    def __enter__(self) -> Self:
        self._playwright = sync_playwright().start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self.close()

    def close(self) -> None:
        if self._browser is not None:
            try:
                self._browser.close()
            except PlaywrightError:
                pass
            self._browser = None
        if self._playwright is not None:
            self._playwright.stop()
            self._playwright = None

    def _get_browser(self) -> Browser:
        if self._playwright is None:
            raise RuntimeError("ScreenshotTaker należy używać w bloku with")
        # Przeglądarka mogła paść (np. przez brak pamięci); uruchamiamy nową zamiast kończyć pracę.
        if self._browser is None or not self._browser.is_connected():
            self._browser = self._playwright.chromium.launch(args=CHROMIUM_ARGS)
        return self._browser

    def grab(self, url: str, target_id: str | None = None) -> tuple[ScreenshotResult, bytes | None]:
        """Zrzut jednego celu jako bajty WebP, bez zapisu na dysk (worker wysyła go do API).

        Każdy błąd zamieniamy na wynik z ok=False i bajtami None, żeby nie przerwać kolejnych
        zrzutów.
        """
        if "://" not in url:
            url = f"https://{url}"
        target_id = safe_target_id(target_id) if target_id else default_target_id(url)
        captured_at = datetime.now(UTC)
        start = time.perf_counter()
        context = None
        try:
            width, height = self.viewport
            context = self._get_browser().new_context(
                viewport={"width": width, "height": height},
                reduced_motion="reduce",
            )
            page = context.new_page()
            page.set_default_timeout(self.timeout_s * 1000)
            response = page.goto(url, wait_until="load")
            page.wait_for_timeout(SETTLE_MS)
            png = page.screenshot(type="png", full_page=self.full_page, animations="disabled")
            webp = png_to_webp(png)
        except Exception as exc:
            result = ScreenshotResult(
                target_id=target_id,
                url=url,
                ok=False,
                captured_at=captured_at,
                duration_ms=_elapsed_ms(start),
                error_type=classify_error(exc),
                error_message=_first_line(exc),
            )
            return result, None
        finally:
            if context is not None:
                try:
                    context.close()
                except PlaywrightError:
                    pass
        result = ScreenshotResult(
            target_id=target_id,
            url=url,
            ok=True,
            captured_at=captured_at,
            size_bytes=len(webp),
            duration_ms=_elapsed_ms(start),
            status_code=response.status if response is not None else None,
        )
        return result, webp

    def take(self, url: str, target_id: str | None = None) -> ScreenshotResult:
        """Zrzut jednego celu zapisany w output_dir. Błąd daje wynik z ok=False, nie wyjątek."""
        result, webp = self.grab(url, target_id)
        if webp is None:
            return result
        path = self.output_dir / screenshot_filename(result.target_id, result.captured_at)
        try:
            # Katalog tworzymy dopiero przy zapisie: worker z grab() nie zapisuje plików.
            self.output_dir.mkdir(parents=True, exist_ok=True)
            path.write_bytes(webp)
        except OSError as exc:
            return replace(
                result, ok=False, size_bytes=None, error_type=ErrorType.OTHER, error_message=str(exc)
            )
        return replace(result, path=str(path))


def take_screenshot(
    url: str,
    target_id: str | None = None,
    output_dir: str | Path = DEFAULT_OUTPUT_DIR,
    **options,
) -> ScreenshotResult:
    """Pojedynczy zrzut z własną przeglądarką. Przy wielu zrzutach lepiej użyć ScreenshotTaker."""
    with ScreenshotTaker(output_dir, **options) as taker:
        return taker.take(url, target_id)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Robi zrzuty ekranu podanych adresów (WebP).")
    parser.add_argument("urls", nargs="+", metavar="URL")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR), help="katalog na zrzuty")
    parser.add_argument("--full-page", action="store_true", help="zrzut całej strony, nie tylko okna")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT_S, help="limit czasu w sekundach")
    args = parser.parse_args(argv)

    all_ok = True
    with ScreenshotTaker(args.output_dir, full_page=args.full_page, timeout_s=args.timeout) as taker:
        for url in args.urls:
            result = taker.take(url)
            all_ok = all_ok and result.ok
            print(json.dumps(result.to_dict(), ensure_ascii=False), flush=True)
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
