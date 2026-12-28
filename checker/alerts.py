"""Powiadomienia F6 przez webhook Slack i Discord: awaria i powrót celu, zmiana WHOIS/DNS
oraz kończący się certyfikat.

Używa ich worker (checker/worker.py). Alert idzie na każdy kanał, który ma
ustawiony webhook. Adresy webhooków są sekretami: czytamy je ze zmiennych środowiskowych
SLACK_WEBHOOK_URL i DISCORD_WEBHOOK_URL (lokalnie z pliku .env) i nigdy nie wypisujemy
ich w komunikatach.
Format Slacka przyjmuje też Mattermost.

Użycie z linii poleceń (wysyła na wszystkie ustawione kanały):

    python -m checker.alerts down https://example.com --error timeout
    python -m checker.alerts up https://example.com --downtime 125
    python -m checker.alerts check https://example.com
    python -m checker.alerts change https://example.com --kind dns --change "NS: a → b"
    python -m checker.alerts cert https://example.com --not-after 2026-11-14T23:59:59Z --days-left 9
"""

from __future__ import annotations

import argparse
import os
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

import httpx
from dotenv import load_dotenv

from checker.availability import CheckResult, ErrorType, check_http

WEBHOOK_ENV_VAR = "DISCORD_WEBHOOK_URL"
SLACK_ENV_VAR = "SLACK_WEBHOOK_URL"
BOT_NAME = "Uptime"
COLOR_DOWN = 0xE74C3C
COLOR_UP = 0x2ECC71
COLOR_CHANGE = 0xE67E22
COLOR_CERT = 0xF1C40F
REQUEST_TIMEOUT = 10.0
# Nazwy rodzajów migawek w wiadomości (docs/api.md, „Alerty z kontroli okresowych”).
KIND_LABELS = {"dns": "DNS", "whois": "WHOIS", "ssl": "certyfikatu"}
# Discord i Slack ucinają długie pola; 1024 znaki mieszczą się w obu.
MAX_FIELD_LENGTH = 1024


class AlertError(Exception):
    """Nie udało się wysłać powiadomienia."""


def get_webhook_url() -> str:
    url = os.environ.get(WEBHOOK_ENV_VAR, "").strip()
    if not url:
        raise AlertError(f"brak zmiennej środowiskowej {WEBHOOK_ENV_VAR} (uzupełnij plik .env)")
    return url


def format_duration(seconds: float) -> str:
    seconds = round(seconds)
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    parts = [f"{hours} h"] if hours else []
    if minutes:
        parts.append(f"{minutes} min")
    if secs or not parts:
        parts.append(f"{secs} s")
    return " ".join(parts)


def _now() -> datetime:
    return datetime.now(UTC)


# Treść alertu jest wspólna dla kanałów: (nazwa, wartość, w jednej linii z innymi).
Field = tuple[str, str, bool]


def _down_fields(result: CheckResult) -> list[Field]:
    fields = [("Typ błędu", result.error_type.value if result.error_type else "nieznany", True)]
    if result.status_code is not None:
        fields.append(("Kod HTTP", str(result.status_code), True))
    if result.error_message:
        fields.append(("Szczegóły", result.error_message[:MAX_FIELD_LENGTH], False))
    return fields


def _up_fields(downtime_s: float | None) -> list[Field]:
    if downtime_s is None:
        return []
    return [("Czas niedostępności", format_duration(downtime_s), True)]


def _trim(text: str) -> str:
    """Wartość pola mieści się w limicie obu kanałów; ucięcie oznaczamy wielokropkiem."""
    return text if len(text) <= MAX_FIELD_LENGTH else text[: MAX_FIELD_LENGTH - 1] + "…"


def _days(n: int) -> str:
    return "1 dzień" if n == 1 else f"{n} dni"


def format_days_left(days_left: int) -> str:
    """`days_left` z backendu to pełne doby do not_after zaokrąglone w dół (docs/api.md).

    Dla wygasłego certyfikatu −1 znaczy „wygasł w ciągu ostatniej doby”, −2 „wygasł dobę temu”,
    czyli od wygaśnięcia minęło −days_left − 1 pełnych dób.
    """
    if days_left > 0:
        return _days(days_left)
    if days_left == 0:
        return "wygasa dziś"
    elapsed = -days_left - 1
    return "wygasł w ciągu ostatniej doby" if elapsed == 0 else f"wygasł {_days(elapsed)} temu"


def format_not_after(value: str) -> str:
    """„2026-11-14T23:59:59Z” → „2026-11-14 23:59 UTC”; niepoprawny tekst zostaje bez zmian."""
    try:
        parsed = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return str(value)
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(UTC)
    return parsed.strftime("%Y-%m-%d %H:%M UTC")


def snapshot_alert_content(target: str, alert: dict) -> tuple[str, int, list[Field]]:
    """Tytuł, kolor i pola alertu z kontroli okresowej (odpowiedź POST /worker/snapshots).

    Typy z docs/api.md: `change` (zmiana WHOIS lub DNS) i `cert_expiring`. Inny typ to błąd
    umowy, więc ValueError, a nie wiadomość z pustą treścią.
    """
    if alert.get("type") == "change":
        kind = str(alert.get("kind", ""))
        label = KIND_LABELS.get(kind, kind.upper())
        changes = [str(line) for line in alert.get("changes") or []]
        fields: list[Field] = [
            ("Rodzaj", label, True),
            ("Zmiany", _trim("\n".join(changes)) if changes else "brak opisu zmian", False),
        ]
        return f"🟠 Zmiana {label}: {target}", COLOR_CHANGE, fields
    if alert.get("type") == "cert_expiring":
        days_left = int(alert["days_left"])
        fields = [
            ("Ważny do", format_not_after(alert["not_after"]), True),
            ("Pozostało", format_days_left(days_left), True),
        ]
        if days_left < 0:
            return f"⛔ Certyfikat wygasł: {target}", COLOR_DOWN, fields
        return f"⚠️ Certyfikat wygasa: {target}", COLOR_CERT, fields
    raise ValueError(f"nieznany typ alertu: {alert.get('type')!r}")


def _discord_payload(title: str, color: int, fields: list[Field], at: datetime | None) -> dict:
    return {
        "username": BOT_NAME,
        "embeds": [
            {
                "title": title,
                "color": color,
                "fields": [{"name": n, "value": v, "inline": i} for n, v, i in fields],
                "timestamp": (at or _now()).isoformat(),
            }
        ],
    }


def _slack_escape(text: str) -> str:
    # Slack traktuje &, < i > jako znaczniki, więc w zwykłym tekście trzeba je zamienić.
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _slack_payload(title: str, color: int, fields: list[Field], at: datetime | None) -> dict:
    # `text` trafia do powiadomienia na telefonie, `attachments` daje kolorowy pasek i pola.
    return {
        "username": BOT_NAME,
        "text": _slack_escape(title),
        "attachments": [
            {
                "color": f"#{color:06X}",
                "fields": [
                    {"title": n, "value": _slack_escape(v), "short": i} for n, v, i in fields
                ],
                "ts": int((at or _now()).timestamp()),
            }
        ],
    }


def build_down_payload(result: CheckResult, at: datetime | None = None) -> dict:
    return _discord_payload(f"🔴 Awaria: {result.target}", COLOR_DOWN, _down_fields(result), at)


def build_up_payload(target: str, downtime_s: float | None = None, at: datetime | None = None) -> dict:
    return _discord_payload(f"🟢 Powrót: {target}", COLOR_UP, _up_fields(downtime_s), at)


def build_slack_down_payload(result: CheckResult, at: datetime | None = None) -> dict:
    return _slack_payload(f"🔴 Awaria: {result.target}", COLOR_DOWN, _down_fields(result), at)


def build_slack_up_payload(
    target: str, downtime_s: float | None = None, at: datetime | None = None
) -> dict:
    return _slack_payload(f"🟢 Powrót: {target}", COLOR_UP, _up_fields(downtime_s), at)


def build_snapshot_alert_payload(target: str, alert: dict, at: datetime | None = None) -> dict:
    return _discord_payload(*snapshot_alert_content(target, alert), at)


def build_slack_snapshot_alert_payload(target: str, alert: dict, at: datetime | None = None) -> dict:
    return _slack_payload(*snapshot_alert_content(target, alert), at)


@dataclass(frozen=True)
class Channel:
    name: str
    env_var: str
    build_down: Callable[[CheckResult], dict]
    build_up: Callable[[str, float | None], dict]
    build_snapshot: Callable[[str, dict], dict]


DISCORD = Channel(
    "Discord", WEBHOOK_ENV_VAR, build_down_payload, build_up_payload, build_snapshot_alert_payload
)
SLACK = Channel(
    "Slack",
    SLACK_ENV_VAR,
    build_slack_down_payload,
    build_slack_up_payload,
    build_slack_snapshot_alert_payload,
)
CHANNELS = (SLACK, DISCORD)


def configured_channels(env: Mapping[str, str] = os.environ) -> list[tuple[Channel, str]]:
    """Kanały z ustawionym webhookiem, w kolejności z CHANNELS."""
    return [(ch, url) for ch in CHANNELS if (url := env.get(ch.env_var, "").strip())]


def missing_webhooks_message() -> str:
    names = " ani ".join(ch.env_var for ch in CHANNELS)
    return f"brak {names} (uzupełnij plik .env)"


def post_webhook(channel: Channel, url: str, payload: dict) -> None:
    """Wysyła wiadomość na webhook. Przy błędzie rzuca AlertError bez adresu webhooka w treści."""
    try:
        response = httpx.post(url, json=payload, timeout=REQUEST_TIMEOUT)
    except httpx.HTTPError as exc:
        raise AlertError(f"błąd połączenia z kanałem {channel.name}: {type(exc).__name__}") from None
    if response.status_code >= 400:
        raise AlertError(
            f"kanał {channel.name} odrzucił wiadomość: HTTP {response.status_code} {response.text[:200]}"
        )


def send_discord(payload: dict, webhook_url: str | None = None) -> None:
    post_webhook(DISCORD, webhook_url or get_webhook_url(), payload)


def _send_everywhere(build: Callable[[Channel], dict], webhook_url: str | None) -> None:
    """Wysyła na każdy ustawiony kanał; błąd jednego nie blokuje pozostałych.

    Podany `webhook_url` oznacza jeden webhook Discorda (starszy sposób wywołania).
    """
    targets = [(DISCORD, webhook_url)] if webhook_url else configured_channels()
    if not targets:
        raise AlertError(missing_webhooks_message())
    errors = []
    for channel, url in targets:
        try:
            post_webhook(channel, url, build(channel))
        except AlertError as exc:
            errors.append(str(exc))
    if errors:
        raise AlertError("; ".join(errors))


def send_down_alert(result: CheckResult, webhook_url: str | None = None) -> None:
    _send_everywhere(lambda ch: ch.build_down(result), webhook_url)


def send_up_alert(target: str, downtime_s: float | None = None, webhook_url: str | None = None) -> None:
    _send_everywhere(lambda ch: ch.build_up(target, downtime_s), webhook_url)


def send_snapshot_alert(target: str, alert: dict, webhook_url: str | None = None) -> None:
    """Alert z kontroli okresowej (zmiana WHOIS/DNS, certyfikat) na wszystkie kanały."""
    snapshot_alert_content(target, alert)  # nieznany typ: ValueError przed wysyłką
    _send_everywhere(lambda ch: ch.build_snapshot(target, alert), webhook_url)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(
        description="Wysyła testowe powiadomienie na wszystkie ustawione kanały (Slack, Discord)."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    down = sub.add_parser("down", help="powiadomienie o awarii")
    down.add_argument("target")
    down.add_argument("--error", default="timeout", choices=[e.value for e in ErrorType], help="typ błędu")
    down.add_argument("--status", type=int, help="kod HTTP")
    up = sub.add_parser("up", help="powiadomienie o powrocie")
    up.add_argument("target")
    up.add_argument("--downtime", type=float, help="czas niedostępności w sekundach")
    check = sub.add_parser("check", help="sprawdź cel i wyślij alert, jeśli jest niedostępny")
    check.add_argument("url")
    change = sub.add_parser("change", help="powiadomienie o zmianie WHOIS lub DNS")
    change.add_argument("target")
    change.add_argument("--kind", default="dns", choices=["dns", "whois"], help="rodzaj zmiany")
    change.add_argument(
        "--change", action="append", default=[], help="linia opisu zmiany, można powtórzyć"
    )
    cert = sub.add_parser("cert", help="powiadomienie o kończącym się certyfikacie")
    cert.add_argument("target")
    cert.add_argument("--not-after", required=True, help="koniec ważności, np. 2026-11-14T23:59:59Z")
    cert.add_argument("--days-left", type=int, required=True, help="pełne dni do końca ważności")
    args = parser.parse_args(argv)

    try:
        if args.command == "change":
            send_snapshot_alert(
                args.target, {"type": "change", "kind": args.kind, "changes": args.change}
            )
        elif args.command == "cert":
            alert = {"type": "cert_expiring", "not_after": args.not_after, "days_left": args.days_left}
            send_snapshot_alert(args.target, alert)
        elif args.command == "down":
            result = CheckResult(target=args.target, ok=False, status_code=args.status, error_type=ErrorType(args.error))
            send_down_alert(result)
        elif args.command == "up":
            send_up_alert(args.target, args.downtime)
        else:
            result = check_http(args.url)
            if result.ok:
                print(f"{result.target} jest dostępny, alert nie został wysłany")
                return 0
            send_down_alert(result)
    except AlertError as exc:
        print(f"Błąd: {exc}", file=sys.stderr)
        return 1
    print("Wysłano powiadomienie")
    return 0


if __name__ == "__main__":
    sys.exit(main())
