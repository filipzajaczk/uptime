"""Testy powiadomień Slack i Discord.

Zamiast prawdziwych usług używamy lokalnych serwerów, które zapisują otrzymane wiadomości.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from checker.alerts import (
    COLOR_CERT,
    COLOR_CHANGE,
    COLOR_DOWN,
    COLOR_UP,
    SLACK_ENV_VAR,
    WEBHOOK_ENV_VAR,
    AlertError,
    build_down_payload,
    build_slack_down_payload,
    build_slack_snapshot_alert_payload,
    build_slack_up_payload,
    build_snapshot_alert_payload,
    build_up_payload,
    configured_channels,
    format_days_left,
    format_duration,
    format_not_after,
    get_webhook_url,
    main,
    send_down_alert,
    send_snapshot_alert,
    send_up_alert,
    snapshot_alert_content,
)
from checker.availability import CheckResult, ErrorType

AT = datetime(2026, 10, 24, 12, 0, tzinfo=UTC)


@pytest.fixture(autouse=True)
def no_real_webhooks(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(WEBHOOK_ENV_VAR, raising=False)
    monkeypatch.delenv(SLACK_ENV_VAR, raising=False)


class _FakeWebhook:
    def __init__(self, url: str, received: list[dict], status: list[int]) -> None:
        self.url = url
        self.received = received
        self._status = status

    def respond_with(self, status: int) -> None:
        self._status[0] = status


@pytest.fixture
def fake_webhook() -> Iterator[_FakeWebhook]:
    yield from _serve_fake_webhook()


@pytest.fixture
def second_webhook() -> Iterator[_FakeWebhook]:
    """Drugi lokalny serwer, żeby sprawdzić wysyłkę na dwa kanały naraz."""
    yield from _serve_fake_webhook()


def _serve_fake_webhook() -> Iterator[_FakeWebhook]:
    received: list[dict] = []
    status = [204]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers["Content-Length"])
            received.append(json.loads(self.rfile.read(length)))
            self.send_response(status[0])
            self.send_header("Content-Length", "0")
            self.end_headers()

        def log_message(self, format: str, *args) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address[:2]
    yield _FakeWebhook(f"http://{host}:{port}/api/webhooks/1/token", received, status)
    server.shutdown()
    server.server_close()


DOWN = CheckResult(
    target="https://example.com",
    ok=False,
    status_code=503,
    error_type=ErrorType.HTTP_5XX,
    error_message="Service Unavailable",
)


def test_down_payload() -> None:
    embed = build_down_payload(DOWN, at=AT)["embeds"][0]
    assert "Awaria" in embed["title"] and "https://example.com" in embed["title"]
    assert embed["color"] == COLOR_DOWN
    assert embed["timestamp"] == "2026-10-24T12:00:00+00:00"
    values = {f["name"]: f["value"] for f in embed["fields"]}
    assert values == {
        "Typ błędu": "http_5xx",
        "Kod HTTP": "503",
        "Szczegóły": "Service Unavailable",
    }


def test_down_payload_trims_long_message() -> None:
    result = CheckResult(target="x", ok=False, error_type=ErrorType.OTHER, error_message="a" * 5000)
    fields = build_down_payload(result)["embeds"][0]["fields"]
    assert len(fields[-1]["value"]) == 1024


def test_up_payload() -> None:
    embed = build_up_payload("https://example.com", downtime_s=125, at=AT)["embeds"][0]
    assert "Powrót" in embed["title"]
    assert embed["color"] == COLOR_UP
    assert embed["fields"][0]["value"] == "2 min 5 s"


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [(0, "0 s"), (45, "45 s"), (60, "1 min"), (3725, "1 h 2 min 5 s"), (7200, "2 h")],
)
def test_format_duration(seconds: float, expected: str) -> None:
    assert format_duration(seconds) == expected


def test_webhook_url_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(WEBHOOK_ENV_VAR, "https://discord.test/hook")
    assert get_webhook_url() == "https://discord.test/hook"


def test_missing_webhook_url_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv(WEBHOOK_ENV_VAR, raising=False)
    with pytest.raises(AlertError, match=WEBHOOK_ENV_VAR):
        get_webhook_url()


def test_send_down_and_up_alert(
    fake_webhook: _FakeWebhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(WEBHOOK_ENV_VAR, fake_webhook.url)
    send_down_alert(DOWN)
    send_up_alert("https://example.com", downtime_s=30)
    titles = [msg["embeds"][0]["title"] for msg in fake_webhook.received]
    assert titles == ["🔴 Awaria: https://example.com", "🟢 Powrót: https://example.com"]


def test_rejected_message_raises_without_leaking_url(fake_webhook: _FakeWebhook) -> None:
    fake_webhook.respond_with(404)
    with pytest.raises(AlertError) as exc_info:
        send_up_alert("x", webhook_url=fake_webhook.url)
    assert "404" in str(exc_info.value)
    assert "token" not in str(exc_info.value)


def test_unreachable_webhook_raises_without_leaking_url() -> None:
    with pytest.raises(AlertError) as exc_info:
        send_up_alert("x", webhook_url="http://127.0.0.1:1/api/webhooks/1/token")
    assert "token" not in str(exc_info.value)


# --- Slack ---


def test_slack_down_payload() -> None:
    payload = build_slack_down_payload(DOWN, at=AT)
    assert payload["text"] == "🔴 Awaria: https://example.com"
    attachment = payload["attachments"][0]
    assert attachment["color"] == f"#{COLOR_DOWN:06X}"
    assert attachment["ts"] == int(AT.timestamp())
    assert attachment["fields"] == [
        {"title": "Typ błędu", "value": "http_5xx", "short": True},
        {"title": "Kod HTTP", "value": "503", "short": True},
        {"title": "Szczegóły", "value": "Service Unavailable", "short": False},
    ]


def test_slack_up_payload() -> None:
    payload = build_slack_up_payload("https://example.com", downtime_s=125, at=AT)
    assert payload["text"] == "🟢 Powrót: https://example.com"
    assert payload["attachments"][0]["color"] == f"#{COLOR_UP:06X}"
    assert payload["attachments"][0]["fields"][0]["value"] == "2 min 5 s"


def test_slack_payload_escapes_markup() -> None:
    result = CheckResult(
        target="https://a.test/?x=1&y=<2>",
        ok=False,
        error_type=ErrorType.OTHER,
        error_message="<b>&",
    )
    payload = build_slack_down_payload(result)
    assert payload["text"] == "🔴 Awaria: https://a.test/?x=1&amp;y=&lt;2&gt;"
    assert payload["attachments"][0]["fields"][-1]["value"] == "&lt;b&gt;&amp;"


def test_slack_payload_trims_long_message() -> None:
    result = CheckResult(target="x", ok=False, error_type=ErrorType.OTHER, error_message="a" * 5000)
    assert len(build_slack_down_payload(result)["attachments"][0]["fields"][-1]["value"]) == 1024


def test_configured_channels_slack_first() -> None:
    env = {SLACK_ENV_VAR: " https://hooks.slack.test/s ", WEBHOOK_ENV_VAR: "https://discord.test/d"}
    assert [(ch.name, url) for ch, url in configured_channels(env)] == [
        ("Slack", "https://hooks.slack.test/s"),
        ("Discord", "https://discord.test/d"),
    ]
    assert [ch.name for ch, _ in configured_channels({SLACK_ENV_VAR: "https://s"})] == ["Slack"]
    assert configured_channels({SLACK_ENV_VAR: "  "}) == []


def test_send_to_slack_only(fake_webhook: _FakeWebhook, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SLACK_ENV_VAR, fake_webhook.url)
    send_down_alert(DOWN)
    assert [msg["text"] for msg in fake_webhook.received] == ["🔴 Awaria: https://example.com"]


def test_send_to_both_channels(
    fake_webhook: _FakeWebhook, second_webhook: _FakeWebhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SLACK_ENV_VAR, fake_webhook.url)
    monkeypatch.setenv(WEBHOOK_ENV_VAR, second_webhook.url)
    send_up_alert("https://example.com", downtime_s=30)
    assert fake_webhook.received[0]["text"] == "🟢 Powrót: https://example.com"
    assert second_webhook.received[0]["embeds"][0]["title"] == "🟢 Powrót: https://example.com"


def test_failing_channel_does_not_block_other(
    fake_webhook: _FakeWebhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SLACK_ENV_VAR, fake_webhook.url)
    monkeypatch.setenv(WEBHOOK_ENV_VAR, "http://127.0.0.1:1/api/webhooks/1/token")
    with pytest.raises(AlertError) as exc_info:
        send_down_alert(DOWN)
    assert "Discord" in str(exc_info.value) and "Slack" not in str(exc_info.value)
    assert "token" not in str(exc_info.value)
    assert len(fake_webhook.received) == 1


def test_no_channel_configured_raises() -> None:
    with pytest.raises(AlertError, match=SLACK_ENV_VAR):
        send_down_alert(DOWN)


# --- Alerty z kontroli okresowych ---

CONTRACT = Path(__file__).parents[1] / "contract"
DNS_ALERT = json.loads((CONTRACT / "worker_snapshot_response.json").read_text(encoding="utf-8"))[
    "alert"
]
CERT_ALERT = json.loads((CONTRACT / "worker_snapshot_cert_alert.json").read_text(encoding="utf-8"))


def test_dns_change_payloads() -> None:
    embed = build_snapshot_alert_payload("https://example.com", DNS_ALERT, at=AT)["embeds"][0]
    assert embed["title"] == "🟠 Zmiana DNS: https://example.com"
    assert embed["color"] == COLOR_CHANGE
    assert embed["fields"] == [
        {"name": "Rodzaj", "value": "DNS", "inline": True},
        {"name": "Zmiany", "value": DNS_ALERT["changes"][0], "inline": False},
    ]
    slack = build_slack_snapshot_alert_payload("https://example.com", DNS_ALERT, at=AT)
    assert slack["text"] == "🟠 Zmiana DNS: https://example.com"
    assert slack["attachments"][0]["color"] == f"#{COLOR_CHANGE:06X}"


def test_whois_change_lists_every_line() -> None:
    alert = {"type": "change", "kind": "whois", "changes": ["rejestrator: A → B", "NS: x → y"]}
    embed = build_snapshot_alert_payload("https://example.com", alert)["embeds"][0]
    assert embed["title"] == "🟠 Zmiana WHOIS: https://example.com"
    assert embed["fields"][1]["value"] == "rejestrator: A → B\nNS: x → y"


def test_change_without_description_has_placeholder() -> None:
    alert = {"type": "change", "kind": "dns", "changes": []}
    # Discord odrzuca pole z pustą wartością, więc zawsze coś wpisujemy.
    assert (
        build_snapshot_alert_payload("x", alert)["embeds"][0]["fields"][1]["value"]
        == "brak opisu zmian"
    )


def test_long_change_list_is_trimmed_with_ellipsis() -> None:
    alert = {"type": "change", "kind": "dns", "changes": ["TXT: " + "a" * 3000]}
    value = build_slack_snapshot_alert_payload("x", alert)["attachments"][0]["fields"][1]["value"]
    assert len(value) == 1024 and value.endswith("…")


def test_cert_expiring_payloads() -> None:
    embed = build_snapshot_alert_payload("https://example.com", CERT_ALERT, at=AT)["embeds"][0]
    assert embed["title"] == "⚠️ Certyfikat wygasa: https://example.com"
    assert embed["color"] == COLOR_CERT
    assert [(f["name"], f["value"]) for f in embed["fields"]] == [
        ("Ważny do", "2026-11-14 23:59 UTC"),
        ("Pozostało", "9 dni"),
    ]


def test_expired_certificate_is_red() -> None:
    alert = {"type": "cert_expiring", "not_after": "2026-11-01T10:00:00+02:00", "days_left": -3}
    embed = build_snapshot_alert_payload("https://example.com", alert)["embeds"][0]
    assert embed["title"] == "⛔ Certyfikat wygasł: https://example.com"
    assert embed["color"] == COLOR_DOWN
    assert [f["value"] for f in embed["fields"]] == ["2026-11-01 08:00 UTC", "wygasł 2 dni temu"]


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (14, "14 dni"),
        (2, "2 dni"),
        (1, "1 dzień"),
        (0, "wygasa dziś"),
        # Pełne doby zaokrąglone w dół: −1 to mniej niż doba od wygaśnięcia, −2 to jedna doba.
        (-1, "wygasł w ciągu ostatniej doby"),
        (-2, "wygasł 1 dzień temu"),
        (-4, "wygasł 3 dni temu"),
    ],
)
def test_format_days_left(days: int, expected: str) -> None:
    assert format_days_left(days) == expected


def test_format_not_after_keeps_unparsable_text() -> None:
    assert format_not_after("jutro") == "jutro"


def test_snapshot_alert_slack_escapes_markup() -> None:
    alert = {"type": "change", "kind": "dns", "changes": ["TXT: <a> & b"]}
    payload = build_slack_snapshot_alert_payload("https://a.test/?x=<1>", alert)
    assert payload["text"] == "🟠 Zmiana DNS: https://a.test/?x=&lt;1&gt;"
    assert payload["attachments"][0]["fields"][1]["value"] == "TXT: &lt;a&gt; &amp; b"


@pytest.mark.parametrize("alert", [{"type": "down"}, {"type": "nowy"}, {}])
def test_unknown_snapshot_alert_type_raises(alert: dict) -> None:
    with pytest.raises(ValueError):
        snapshot_alert_content("x", alert)


def test_send_snapshot_alert_to_both_channels(
    fake_webhook: _FakeWebhook, second_webhook: _FakeWebhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SLACK_ENV_VAR, fake_webhook.url)
    monkeypatch.setenv(WEBHOOK_ENV_VAR, second_webhook.url)
    send_snapshot_alert("https://example.com", CERT_ALERT)
    assert fake_webhook.received[0]["text"] == "⚠️ Certyfikat wygasa: https://example.com"
    assert (
        second_webhook.received[0]["embeds"][0]["title"]
        == "⚠️ Certyfikat wygasa: https://example.com"
    )


def test_send_snapshot_alert_rejects_bad_alert_before_sending(
    fake_webhook: _FakeWebhook, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(SLACK_ENV_VAR, fake_webhook.url)
    with pytest.raises(ValueError):
        send_snapshot_alert("https://example.com", {"type": "nowy"})
    assert fake_webhook.received == []


def test_cli_change_and_cert(
    fake_webhook: _FakeWebhook, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv(SLACK_ENV_VAR, fake_webhook.url)
    assert main(["change", "https://example.com", "--kind", "whois", "--change", "NS: a → b"]) == 0
    assert (
        main(
            [
                "cert",
                "https://example.com",
                "--not-after",
                "2026-11-14T23:59:59Z",
                "--days-left",
                "9",
            ]
        )
        == 0
    )
    texts = [message["text"] for message in fake_webhook.received]
    assert texts == [
        "🟠 Zmiana WHOIS: https://example.com",
        "⚠️ Certyfikat wygasa: https://example.com",
    ]
    assert "Wysłano powiadomienie" in capsys.readouterr().out
