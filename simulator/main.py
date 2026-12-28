"""Symulator awarii: strona testowa na VM2, która udaje wiele niezależnych celów.

Każdy cel ma adres /t/{id} i własny tryb, wariant treści i zestaw nagłówków, które można
zmienić w trakcie działania przez /admin/targets. Stan jest tylko w pamięci procesu:
bez plików i bez historii na dysku.
"""

from __future__ import annotations

import asyncio
import os
import secrets
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path as FilePath
from typing import Annotated, Literal, get_args

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Path, Query, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    field_validator,
    model_validator,
)

# Tryby bez stanu: można je podać w adresie (?mode=) i użyć jako awarii w flap/window.
SimpleMode = Literal["200", "500", "delay", "drop"]
FailMode = Literal["500", "delay", "drop"]
Mode = Literal["200", "500", "delay", "drop", "flap", "window"]
SIMPLE_MODES: tuple[str, ...] = get_args(SimpleMode)
MODES: tuple[str, ...] = get_args(Mode)

DEFAULT_DELAY_S = 5.0
# Górna granica, żeby jedno żądanie nie trzymało połączenia w nieskończoność.
MAX_DELAY_S = 60.0
DEFAULT_FLAP_PERIOD_S = 30.0
DEFAULT_FAIL_MODE = "500"
MAX_PERIOD_S = 86400.0
# Limit chroni pamięć VM2 (1 GB); ewaluacja optymalizatora potrzebuje ok. 100 celów.
MAX_TARGETS = 1000
TARGET_ID_PATTERN = r"^[a-z0-9][a-z0-9-]{0,63}$"
# Jak tls.MAX_DAYS. main.py nie importuje tls, żeby `uvicorn main:app` działał bez HTTPS.
MAX_CERT_DAYS = 3650

TargetId = Annotated[str, StringConstraints(pattern=TARGET_ID_PATTERN)]
Delay = Annotated[float, Field(ge=0, le=MAX_DELAY_S)]
Seconds = Annotated[float, Field(gt=0, le=MAX_PERIOD_S)]

# Wariant strony celu: normal albo podmieniona (defaced), do kontroli content i zrzutów.
ContentVariant = Literal["normal", "defaced"]
# Nagłówki bezpieczeństwa z docs/api.md (kontrola headers), w tej samej kolejności.
HeaderName = Literal[
    "strict-transport-security",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
    "server",
]
HEADER_NAMES: tuple[str, ...] = get_args(HeaderName)
SECURE_HEADERS: dict[str, str] = {
    "strict-transport-security": "max-age=31536000",
    "content-security-policy": "default-src 'self'",
    "x-frame-options": "DENY",
    "x-content-type-options": "nosniff",
    "referrer-policy": "same-origin",
    "server": "uptime-simulator",
}
# secure: wszystkie nagłówki, none: żaden, lista: tylko wskazane.
HeadersSetting = Literal["secure", "none"] | list[HeaderName]

# Strony są stałe (bez dat i losowości), więc hash treści zmienia się tylko przy zmianie wariantu.
PAGES: dict[str, str] = {
    "normal": """<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>Serwis testowy CSIRT</title>
<style>
body { margin: 0; font-family: sans-serif; background: #f4f7fb; color: #1c2b3a; }
main { max-width: 720px; margin: 48px auto; padding: 0 16px; }
h1 { color: #1f5fa8; }
</style>
</head>
<body>
<main>
<h1>Serwis testowy CSIRT</h1>
<p>To jest strona testowa symulatora, którą monitor dostępności sprawdza zamiast prawdziwych serwisów.</p>
<p>Strona działa poprawnie. Treść i wygląd są stałe, więc każda zmiana oznacza zmianę po stronie celu.</p>
<p>Kontakt w sprawie incydentów: zespół reagowania, dyżur całodobowy.</p>
</main>
</body>
</html>
""",
    "defaced": """<!doctype html>
<html lang="pl">
<head>
<meta charset="utf-8">
<title>HACKED BY SIMULATOR</title>
<style>
body { margin: 0; font-family: monospace; background: #111111; color: #e6e6e6; }
.banner { background: #c40000; color: #ffffff; padding: 24px 16px; text-align: center;
  font-size: 32px; font-weight: bold; }
main { max-width: 720px; margin: 48px auto; padding: 0 16px; }
</style>
</head>
<body>
<div class="banner">STRONA PODMIENIONA</div>
<main>
<h1>Hacked by simulator</h1>
<p>Ta strona została podmieniona. To symulowany defacement do testów monitora zmian.</p>
<p>Oryginalna treść serwisu zniknęła, a w jej miejscu jest komunikat napastnika.</p>
</main>
</body>
</html>
""",
}


class TargetConfig(BaseModel):
    """Ustawienia jednego celu. Pola None oznaczają wartości domyślne symulatora.

    - delay: opóźnienie trybu delay (także jako fail_mode),
    - period: flap, czyli tyle sekund działa, potem tyle samo nie działa, i tak na zmianę,
    - fail_mode: jak cel nie działa w flap i window (domyślnie 500),
    - window: okno awarii [start, end) albo względnie start_in i duration
      w sekundach od chwili ustawienia trybu,
    - content: wariant strony w trybie 200 (domyślnie normal),
    - headers: nagłówki bezpieczeństwa odpowiedzi (domyślnie none).
    """

    model_config = ConfigDict(extra="forbid")

    mode: Mode = "200"
    delay: Delay | None = None
    period: Seconds | None = None
    fail_mode: FailMode | None = None
    start: AwareDatetime | None = None
    end: AwareDatetime | None = None
    start_in: Annotated[float, Field(ge=0, le=MAX_PERIOD_S)] | None = None
    duration: Seconds | None = None
    content: ContentVariant | None = None
    headers: HeadersSetting | None = None

    @field_validator("headers")
    @classmethod
    def unique_headers(cls, value: HeadersSetting | None) -> HeadersSetting | None:
        # Kolejność jak w docs/api.md, bez powtórzeń.
        if isinstance(value, list):
            return [name for name in HEADER_NAMES if name in value]
        return value

    @model_validator(mode="after")
    def check_fields_for_mode(self) -> TargetConfig:
        absolute = self.start is not None or self.end is not None
        relative = self.start_in is not None or self.duration is not None
        if self.mode == "window":
            if absolute and relative:
                raise ValueError("okno podaj jako start i end albo jako start_in i duration")
            if absolute and (self.start is None or self.end is None or self.end <= self.start):
                raise ValueError("okno wymaga start i end, przy czym start < end")
            if not absolute and self.duration is None:
                raise ValueError("tryb window wymaga start i end albo duration")
        elif absolute or relative:
            raise ValueError("start, end, start_in i duration dotyczą tylko trybu window")
        if self.period is not None and self.mode != "flap":
            raise ValueError("period dotyczy tylko trybu flap")
        if self.fail_mode is not None and self.mode not in ("flap", "window"):
            raise ValueError("fail_mode dotyczy tylko trybów flap i window")
        return self

    def anchored(self, now: float) -> TargetConfig:
        """Okno względne zamienia na bezwzględne, liczone od chwili ustawienia."""
        if self.duration is None:
            return self
        start = now + (self.start_in or 0)
        return self.model_copy(
            update={
                "start": datetime.fromtimestamp(start, UTC),
                "end": datetime.fromtimestamp(start + self.duration, UTC),
                "start_in": None,
                "duration": None,
            }
        )


@dataclass(frozen=True)
class Target:
    config: TargetConfig
    # Chwila ustawienia trybu: od niej liczą się fazy flap.
    since: float


def current_mode(config: TargetConfig, since: float, now: float) -> str:
    """Tryb bez stanu, który obowiązuje w chwili now."""
    if config.mode == "flap":
        period = config.period or DEFAULT_FLAP_PERIOD_S
        # Pierwsza faza po ustawieniu trybu to działanie, druga to awaria.
        failing = int((now - since) // period) % 2 == 1
    elif config.mode == "window":
        failing = config.start.timestamp() <= now < config.end.timestamp()
    else:
        return config.mode
    return (config.fail_mode or DEFAULT_FAIL_MODE) if failing else "200"


def _delay_from_env() -> float:
    value = float(os.getenv("SIMULATOR_DELAY_SECONDS", DEFAULT_DELAY_S))
    if not 0 <= value <= MAX_DELAY_S:
        raise ValueError(f"SIMULATOR_DELAY_SECONDS musi być w zakresie 0–{MAX_DELAY_S:g}")
    return value


async def _broken_body():
    # Sam wyjątek FastAPI zamienia na odpowiedź 500. Wyjątek rzucony już po wysłaniu
    # nagłówków sprawia, że serwer zrywa połączenie w trakcie odpowiedzi.
    raise ConnectionAbortedError("Drop connection")
    yield b""  # pragma: no cover


async def respond(mode: str, delay: float) -> Response:
    """Odpowiedź dla trybu bez stanu. asyncio.sleep nie blokuje innych żądań."""
    if mode == "200":
        return Response(content="OK", status_code=200)
    if mode == "500":
        return Response(content="Internal Server Error", status_code=500)
    if mode == "delay":
        await asyncio.sleep(delay)
        return Response(content="Delayed OK", status_code=200)
    if mode == "drop":
        return StreamingResponse(_broken_body())
    return Response(
        content=(
            f"Nieznany tryb. W adresie dostępne: {', '.join(SIMPLE_MODES)}. "
            "Tryby flap i window ustawia się przez /admin/targets."
        ),
        status_code=400,
    )


def header_values(setting: HeadersSetting | None) -> dict[str, str]:
    if setting == "secure":
        return dict(SECURE_HEADERS)
    if isinstance(setting, list):
        return {name: SECURE_HEADERS[name] for name in setting}
    return {}


async def respond_target(mode: str, delay: float, config: TargetConfig | None) -> Response:
    """Odpowiedź celu /t/{id}: w trybie 200 strona HTML wariantu i nagłówki celu."""
    if mode == "200":
        variant = (config.content if config else None) or "normal"
        response: Response = HTMLResponse(PAGES[variant])
    else:
        response = await respond(mode, delay)
    # Przy drop nagłówki i tak nie mają znaczenia, bo odpowiedź się urywa.
    if config and not isinstance(response, StreamingResponse):
        response.headers.update(header_values(config.headers))
    return response


class CertRequest(BaseModel):
    """Zmiana certyfikatu TLS: days to ważność od teraz (≤ 0 daje certyfikat wygasły)."""

    model_config = ConfigDict(extra="forbid")

    days: Annotated[int, Field(ge=-MAX_CERT_DAYS, le=MAX_CERT_DAYS)] | None = None


TargetsFile = TypeAdapter(dict[TargetId, TargetConfig])


def _store(app: FastAPI, configs: dict[str, TargetConfig]) -> None:
    now = app.state.clock()
    for target_id, config in configs.items():
        app.state.targets[target_id] = Target(config.anchored(now), since=now)


def _patch(app: FastAPI, target_id: str, changes: dict) -> None:
    """Zmienia tylko podane pola celu. Fazy flap liczą się od nowa tylko przy zmianie trybu."""
    now = app.state.clock()
    old: Target | None = app.state.targets.get(target_id)
    base = old.config.model_dump(exclude_none=True) if old else {}
    if "mode" in changes:
        # Nowy tryb ustawia cel od nowa, zostają tylko treść i nagłówki.
        base = {k: v for k, v in base.items() if k in ("content", "headers")}
    config = TargetConfig.model_validate({**base, **changes})
    since = old.since if old and "mode" not in changes else now
    app.state.targets[target_id] = Target(config.anchored(now), since=since)


def _describe(target: Target) -> dict:
    return target.config.model_dump(mode="json", exclude_none=True)


def load_targets_file(path: str) -> dict[str, TargetConfig]:
    """Wczytuje cele z pliku JSON {"id": {"mode": ...}, ...}. Plik jest tylko czytany."""
    configs = TargetsFile.validate_json(FilePath(path).read_bytes())
    if len(configs) > MAX_TARGETS:
        raise ValueError(f"{path}: więcej niż {MAX_TARGETS} celów")
    return configs


def _admin_router(app: FastAPI) -> APIRouter:
    def require_token(x_admin_token: Annotated[str | None, Header()] = None) -> None:
        token = app.state.admin_token
        if token and not (x_admin_token and secrets.compare_digest(x_admin_token, token)):
            raise HTTPException(status_code=401, detail="Brak lub zły nagłówek X-Admin-Token")

    router = APIRouter(prefix="/admin", dependencies=[Depends(require_token)])
    targets: dict[str, Target] = app.state.targets

    def check_limit(new_ids: set[str]) -> None:
        if len(targets.keys() | new_ids) > MAX_TARGETS:
            raise HTTPException(status_code=409, detail=f"Limit celów: {MAX_TARGETS}")

    @router.get("/targets")
    async def list_targets() -> dict:
        return {
            "default_mode": app.state.default_mode,
            "delay": app.state.delay,
            "targets": {tid: _describe(t) for tid, t in sorted(targets.items())},
        }

    @router.put("/targets/{target_id}")
    async def set_target(
        config: TargetConfig, target_id: Annotated[str, Path(pattern=TARGET_ID_PATTERN)]
    ) -> dict:
        check_limit({target_id})
        _store(app, {target_id: config})
        return {"id": target_id, **_describe(targets[target_id])}

    @router.put("/targets")
    async def set_targets(configs: dict[TargetId, TargetConfig]) -> dict:
        check_limit(set(configs))
        _store(app, configs)
        return {"updated": sorted(configs)}

    @router.patch("/targets/{target_id}")
    async def patch_target(
        changes: dict, target_id: Annotated[str, Path(pattern=TARGET_ID_PATTERN)]
    ) -> dict:
        # Np. {"content": "defaced"} albo {"headers": "none"}, bez zmiany trybu i jego faz.
        check_limit({target_id})
        try:
            _patch(app, target_id, changes)
        except ValidationError as exc:
            raise HTTPException(
                status_code=422, detail=exc.errors(include_url=False, include_context=False)
            ) from None
        return {"id": target_id, **_describe(targets[target_id])}

    def tls_endpoints() -> dict:
        # Endpointy TLS dołącza serve.py (simulator/tls.py). Sam `uvicorn main:app` ich nie ma.
        if not app.state.certs:
            raise HTTPException(status_code=409, detail="HTTPS wyłączony (brak SIMULATOR_CA_DIR)")
        return app.state.certs

    @router.get("/certs")
    async def list_certs() -> dict:
        return {name: ep.describe() for name, ep in tls_endpoints().items()}

    @router.put("/certs/{name}")
    async def reissue_cert(name: str, body: CertRequest | None = None) -> dict:
        endpoints = tls_endpoints()
        if name not in endpoints:
            raise HTTPException(status_code=404, detail=f"Certyfikaty: {', '.join(endpoints)}")
        endpoint = endpoints[name]
        # Nowy klucz i numer seryjny. Bez days ten sam okres ważności, liczony od teraz.
        endpoint.reissue(body.days if body else None)
        return {"name": name, **endpoint.describe()}

    @router.delete("/targets/{target_id}", status_code=204)
    async def reset_target(
        target_id: Annotated[str, Path(pattern=TARGET_ID_PATTERN)],
    ) -> Response:
        # Cel wraca do trybu domyślnego. Usunięcie nieznanego celu też kończy się 204.
        targets.pop(target_id, None)
        return Response(status_code=204)

    return router


def create_app(
    default_mode: str | None = None,
    delay: float | None = None,
    admin_token: str | None = None,
    targets_file: str | None = None,
) -> FastAPI:
    app = FastAPI(title="Symulator awarii")
    app.state.default_mode = default_mode or os.getenv("SIMULATOR_MODE", "200")
    if app.state.default_mode not in SIMPLE_MODES:
        raise ValueError(f"SIMULATOR_MODE musi być jednym z: {', '.join(SIMPLE_MODES)}")
    app.state.delay = _delay_from_env() if delay is None else delay
    # Pusty token oznacza brak ochrony endpointów /admin (sieć wewnętrzna jest zamknięta).
    app.state.admin_token = admin_token or os.getenv("SIMULATOR_ADMIN_TOKEN") or None
    app.state.targets = {}
    # HTTPS: CA i endpointy TLS ustawia serve.py (tls.enable_tls). Domyślnie wyłączony.
    app.state.ca_pem = None
    app.state.certs = {}
    # Zegar (sekundy od epoki) do podmiany w testach flap i window.
    app.state.clock = time.time
    # Zestaw celów na start, np. targets.demo.json. Okna względne liczą się od startu.
    targets_file = targets_file or os.getenv("SIMULATOR_TARGETS_FILE")
    if targets_file:
        _store(app, load_targets_file(targets_file))

    def pick_delay(request_delay: float | None, config_delay: float | None = None) -> float:
        for value in (request_delay, config_delay):
            if value is not None:
                return value
        return app.state.delay

    @app.get("/")
    async def simulate(
        mode: str | None = None,
        delay: Annotated[float | None, Query(ge=0, le=MAX_DELAY_S)] = None,
    ) -> Response:
        # Parametry z URL mają pierwszeństwo przed ustawieniami ze zmiennych środowiskowych.
        return await respond(mode or app.state.default_mode, pick_delay(delay))

    @app.get("/t/{target_id}")
    async def simulate_target(
        target_id: Annotated[str, Path(pattern=TARGET_ID_PATTERN)],
        mode: str | None = None,
        delay: Annotated[float | None, Query(ge=0, le=MAX_DELAY_S)] = None,
    ) -> Response:
        target: Target | None = app.state.targets.get(target_id)
        if mode is None:
            # Cel bez ustawień działa w trybie domyślnym, więc ewaluacja na ~100 celach
            # nie wymaga wcześniejszej konfiguracji.
            mode = (
                current_mode(target.config, target.since, app.state.clock())
                if target
                else app.state.default_mode
            )
        config = target.config if target else None
        return await respond_target(
            mode, pick_delay(delay, config.delay if config else None), config
        )

    @app.get("/ca.pem")
    async def ca_pem() -> Response:
        # Publiczny certyfikat CA symulatora, np. do cafile w checkerze. Klucza CA nie wydajemy.
        if not app.state.ca_pem:
            raise HTTPException(status_code=404, detail="HTTPS wyłączony (brak SIMULATOR_CA_DIR)")
        return Response(app.state.ca_pem, media_type="application/x-pem-file")

    @app.get("/health")
    async def health() -> dict:
        return {"status": "ok", "targets": len(app.state.targets)}

    app.include_router(_admin_router(app))
    return app


app = create_app()
