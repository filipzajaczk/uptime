"""Sterowanie symulatorem awarii i rejestracja jego celów w backendzie.

Tylko biblioteka standardowa, więc na VM1 lub VM3 wystarczy python3. Porty 80 i 8000
nie są wystawione na zewnątrz, więc skrypt uruchamia się z sieci wewnętrznej.

    python3 simulator/simctl.py register --demo --apply-modes
    python3 simulator/simctl.py register --certs   # cele HTTPS: ważny, wygasający, wygasły
    python3 simulator/simctl.py register --count 100 --dry-run
    python3 simulator/simctl.py mode demo-ok 500
    python3 simulator/simctl.py mode demo-ok 200
    python3 simulator/simctl.py content demo-tresc defaced
    python3 simulator/simctl.py headers demo-naglowki none
    python3 simulator/simctl.py headers demo-naglowki x-frame-options,server
    python3 simulator/simctl.py cert valid                 # nowy numer seryjny
    python3 simulator/simctl.py cert expiring --days 3
    python3 simulator/simctl.py certs
    python3 simulator/simctl.py list

Token administratora (jeśli symulator go wymaga) jest w zmiennej SIMULATOR_ADMIN_TOKEN.
"""

from __future__ import annotations

import argparse
import http.client
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

DEFAULT_SIM_URL = "http://192.168.1.32"
DEFAULT_API_URL = "http://192.168.1.31:8000"
# docs/zalozenia.md, „Bezpieczeństwo testów”: ruch testowy i awarie tylko na własnych stronach na VM2.
ALLOWED_SIM_HOSTS = frozenset({"192.168.1.32", "127.0.0.1", "localhost"})
DEMO_FILE = Path(__file__).with_name("targets.demo.json")
PAGE_SIZE = 1000
TIMEOUT_S = 10.0
# Najkrótszy interwał to 15 s. Liczba celów jak limit w symulatorze.
MIN_INTERVAL_S = 15
MAX_INTERVAL_S = 86400
MAX_COUNT = 1000
# Cele do kontroli certyfikatów: cel `demo-cert` po HTTPS na porcie każdego certyfikatu (porty na
# VM2, playbook simulator.yml; lokalnie --https-ports 8443,8444,8445). Tylko kontrola `ssl`, bo
# treść, nagłówki i zrzuty mają własne cele demo po HTTP. Własny identyfikator, bo stan celu jest
# wspólny dla HTTP i HTTPS: `mode demo-ok 500` nie może zepsuć celów certyfikatów. Nie ma go
# w targets.demo.json (symulator obsługuje nieznany cel trybem domyślnym 200), bo wtedy
# `register --demo` dodałby też zbędny cel HTTP /t/demo-cert.
CERT_TARGETS = (("ważny", 443), ("wygasający", 8444), ("wygasły", 8445))
CERT_TARGET_ID = "demo-cert"
# Te same nazwy co w symulatorze (main.HEADER_NAMES) i w docs/api.md.
HEADER_NAMES = (
    "strict-transport-security",
    "content-security-policy",
    "x-frame-options",
    "x-content-type-options",
    "referrer-policy",
    "server",
)


class SimctlError(Exception):
    pass


def check_sim_url(url: str) -> str:
    parts = urllib.parse.urlsplit(url)
    if parts.scheme not in ("http", "https") or parts.hostname not in ALLOWED_SIM_HOSTS:
        allowed = ", ".join(sorted(ALLOWED_SIM_HOSTS))
        raise SimctlError(f"symulator musi być na VM2 lub lokalnie ({allowed}), a jest: {url}")
    return url.rstrip("/")


def request(method: str, url: str, body: Any = None, token: str | None = None) -> Any:
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/json")
    req.add_header("User-Agent", "uptime-simctl")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Admin-Token", token)
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT_S) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode(errors="replace")
        raise SimctlError(f"{method} {url}: {exc.code} {detail}") from None
    except (OSError, http.client.HTTPException) as exc:
        # URLError, timeout i zerwane połączenie (RemoteDisconnected) to podklasy tych dwóch.
        reason = getattr(exc, "reason", None) or exc
        raise SimctlError(f"{method} {url}: brak połączenia ({reason})") from None
    return json.loads(raw) if raw else None


def load_demo() -> dict[str, dict]:
    return json.loads(DEMO_FILE.read_text(encoding="utf-8"))


def target_ids(args: argparse.Namespace) -> list[str]:
    if args.demo:
        return list(load_demo())
    return [f"{args.prefix}-{i:03d}" for i in range(1, args.count + 1)]


def existing_urls(api: str) -> set[str]:
    urls: set[str] = set()
    skip = 0
    while True:
        query = urllib.parse.urlencode({"skip": skip, "limit": PAGE_SIZE})
        page = request("GET", f"{api}/api/v1/targets/?{query}")
        urls.update(target["url"] for target in page)
        if len(page) < PAGE_SIZE:
            return urls
        skip += PAGE_SIZE


def cert_payloads(sim: str, args: argparse.Namespace) -> list[dict]:
    """Po jednym celu HTTPS na certyfikat symulatora, z kontrolą certyfikatu (`ssl`)."""
    host = urllib.parse.urlsplit(sim).hostname
    ports = args.https_ports or [port for _, port in CERT_TARGETS]
    if len(ports) != len(CERT_TARGETS):
        raise SimctlError(f"--https-ports: podaj {len(CERT_TARGETS)} porty (ważny, wygasający, wygasły)")
    payloads = []
    for (label, _), port in zip(CERT_TARGETS, ports, strict=True):
        origin = f"https://{host}" if port == 443 else f"https://{host}:{port}"
        payloads.append(
            {
                "name": f"Symulator HTTPS, certyfikat {label}",
                "url": f"{origin}/t/{CERT_TARGET_ID}",
                "protocol": "https",
                "check_interval_seconds": args.interval,
                "weight": args.weight,
                "checks": ["ssl"],
            }
        )
    return payloads


def target_payload(sim: str, target_id: str, args: argparse.Namespace) -> dict:
    return {
        "name": f"Symulator {target_id}",
        "url": f"{sim}/t/{target_id}",
        "protocol": urllib.parse.urlsplit(sim).scheme,
        "check_interval_seconds": args.interval,
        "weight": args.weight,
    }


def check_register_args(args: argparse.Namespace) -> None:
    # Te same granice co w backendzie (app/schemas/target.py), żeby błąd był od razu czytelny.
    if args.count is not None and not 1 <= args.count <= MAX_COUNT:
        raise SimctlError(f"--count musi być w zakresie 1–{MAX_COUNT}")
    if not MIN_INTERVAL_S <= args.interval <= MAX_INTERVAL_S:
        raise SimctlError(f"--interval musi być w zakresie {MIN_INTERVAL_S}–{MAX_INTERVAL_S} s")
    if not 1 <= args.weight <= 10:
        raise SimctlError("--weight musi być w zakresie 1–10")


def cmd_register(args: argparse.Namespace) -> None:
    sim, api = args.sim, args.api.rstrip("/")
    known = existing_urls(api)
    if args.certs:
        payloads = cert_payloads(sim, args)
    else:
        payloads = [target_payload(sim, target_id, args) for target_id in target_ids(args)]
    for payload in payloads:
        if payload["url"] in known:
            print(f"pominięto  {payload['url']} (już jest w backendzie)")
        elif args.dry_run:
            print(f"dodałbym   {payload['url']}")
        else:
            created = request("POST", f"{api}/api/v1/targets/", payload)
            print(f"dodano     {payload['url']} (id {created['id']})")
    if args.apply_modes and args.demo:
        if args.dry_run:
            print(f"ustawiłbym tryby demo w {sim}")
        else:
            request("PUT", f"{sim}/admin/targets", load_demo(), args.token)
            print(f"ustawiono tryby demo w {sim}")


def cmd_mode(args: argparse.Namespace) -> None:
    body: dict[str, Any] = {"mode": args.mode}
    for field in ("delay", "period", "fail_mode", "start_in", "duration"):
        value = getattr(args, field)
        if value is not None:
            body[field] = value
    # PATCH, a nie PUT: zmiana trybu zostawia treść i nagłówki celu (np. podmienioną stronę
    # na pokazie), a pola trybu ustawia od nowa tak samo jak PUT (simulator/main.py, _patch).
    result = request("PATCH", f"{args.sim}/admin/targets/{args.id}", body, args.token)
    print(json.dumps(result, ensure_ascii=False))


def parse_headers(value: str) -> str | list[str]:
    """secure, none albo nazwy nagłówków po przecinku."""
    if value in ("secure", "none"):
        return value
    names = [name.strip().lower() for name in value.split(",") if name.strip()]
    unknown = [name for name in names if name not in HEADER_NAMES]
    if unknown or not names:
        allowed = ", ".join(HEADER_NAMES)
        raise SimctlError(f"nieznane nagłówki: {', '.join(unknown) or value}. Dostępne: {allowed}")
    return names


def patch_target(args: argparse.Namespace, changes: dict) -> None:
    # PATCH zmienia tylko podane pole, więc tryb celu i fazy flap zostają bez zmian.
    result = request("PATCH", f"{args.sim}/admin/targets/{args.id}", changes, args.token)
    print(json.dumps(result, ensure_ascii=False))


def cmd_content(args: argparse.Namespace) -> None:
    patch_target(args, {"content": args.variant})


def cmd_headers(args: argparse.Namespace) -> None:
    patch_target(args, {"headers": parse_headers(args.headers)})


def cmd_cert(args: argparse.Namespace) -> None:
    # Nowy certyfikat (nowy klucz i numer seryjny). Bez --days ta sama ważność co ostatnio.
    body = None if args.days is None else {"days": args.days}
    result = request("PUT", f"{args.sim}/admin/certs/{args.name}", body, args.token)
    print(json.dumps(result, ensure_ascii=False))


def cmd_certs(args: argparse.Namespace) -> None:
    result = request("GET", f"{args.sim}/admin/certs", token=args.token)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def cmd_reset(args: argparse.Namespace) -> None:
    request("DELETE", f"{args.sim}/admin/targets/{args.id}", token=args.token)
    print(f"{args.id}: tryb domyślny")


def cmd_list(args: argparse.Namespace) -> None:
    result = request("GET", f"{args.sim}/admin/targets", token=args.token)
    print(json.dumps(result, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Sterowanie symulatorem awarii (VM2).")
    parser.add_argument(
        "--sim",
        default=os.getenv("SIMULATOR_URL", DEFAULT_SIM_URL),
        help=f"adres symulatora (domyślnie {DEFAULT_SIM_URL})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    register = sub.add_parser("register", help="dodaj cele symulatora do backendu")
    register.add_argument(
        "--api",
        default=os.getenv("UPTIME_API_URL", DEFAULT_API_URL),
        help=f"adres backendu (domyślnie {DEFAULT_API_URL})",
    )
    which = register.add_mutually_exclusive_group(required=True)
    which.add_argument("--demo", action="store_true", help="cele z targets.demo.json")
    which.add_argument("--count", type=int, help="N celów <prefix>-001…N, np. do ewaluacji")
    which.add_argument(
        "--certs",
        action="store_true",
        help="3 cele HTTPS z kontrolą ssl: certyfikat ważny, wygasający i wygasły",
    )
    register.add_argument(
        "--https-ports",
        type=lambda text: [int(port) for port in text.split(",")],
        help="porty HTTPS przy --certs (domyślnie 443,8444,8445 jak na VM2)",
    )
    register.add_argument("--prefix", default="sim", help="przedrostek id przy --count")
    register.add_argument("--interval", type=int, default=60, help="interwał w s (min. 15)")
    register.add_argument("--weight", type=int, default=5, help="waga celu 1–10")
    register.add_argument("--apply-modes", action="store_true", help="ustaw tryby demo")
    register.add_argument("--dry-run", action="store_true", help="tylko pokaż, co by zrobił")
    register.set_defaults(func=cmd_register)

    mode = sub.add_parser("mode", help="zmień tryb celu, np. mode demo-ok 500")
    mode.add_argument("id")
    mode.add_argument("mode", choices=["200", "500", "delay", "drop", "flap", "window"])
    mode.add_argument("--delay", type=float, help="opóźnienie w s (delay)")
    mode.add_argument("--period", type=float, help="długość fazy w s (flap)")
    mode.add_argument("--fail-mode", choices=["500", "delay", "drop"], help="awaria (flap, window)")
    mode.add_argument("--start-in", type=float, help="za ile s zaczyna się okno (window)")
    mode.add_argument("--duration", type=float, help="długość okna w s (window)")
    mode.set_defaults(func=cmd_mode)

    content = sub.add_parser("content", help="zmień treść celu, np. content demo-tresc defaced")
    content.add_argument("id")
    content.add_argument("variant", choices=["normal", "defaced"])
    content.set_defaults(func=cmd_content)

    headers = sub.add_parser(
        "headers", help="zmień nagłówki celu: secure, none albo nazwy po przecinku"
    )
    headers.add_argument("id")
    headers.add_argument("headers", help="secure, none albo np. x-frame-options,server")
    headers.set_defaults(func=cmd_headers)

    cert = sub.add_parser("cert", help="nowy certyfikat HTTPS, np. cert expiring --days 3")
    cert.add_argument("name", choices=["valid", "expiring", "expired"])
    cert.add_argument(
        "--days", type=int, help="ważność w dniach od teraz (≤ 0: wygasły), domyślnie jak dotąd"
    )
    cert.set_defaults(func=cmd_cert)

    certs = sub.add_parser("certs", help="pokaż certyfikaty HTTPS")
    certs.set_defaults(func=cmd_certs)

    reset = sub.add_parser("reset", help="przywróć tryb domyślny celu")
    reset.add_argument("id")
    reset.set_defaults(func=cmd_reset)

    listing = sub.add_parser("list", help="pokaż ustawienia celów")
    listing.set_defaults(func=cmd_list)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    args.token = os.getenv("SIMULATOR_ADMIN_TOKEN") or None
    try:
        args.sim = check_sim_url(args.sim)
        if args.command == "register":
            check_register_args(args)
        args.func(args)
    except SimctlError as exc:
        print(f"błąd: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
