"""Testy HTTPS symulatora: własne CA, trzy certyfikaty i ich zmiana bez restartu.

Certyfikaty sprawdza prawdziwe check_certificate z checkera (tylko wywołanie, bez zmian),
z cafile = CA symulatora. Serwery działają na 127.0.0.1, na portach przydzielonych przez system.
"""

from __future__ import annotations

import os
import ssl
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from checker.checks.certificate import check_certificate
from simulator.main import create_app
from simulator.tls import CA_KEY_FILE, enable_tls, load_or_create_ca


def _cert(server, name: str, cafile: str | None = "ca"):
    cafile = server.ca_file if cafile == "ca" else cafile
    return check_certificate("127.0.0.1", server.ports[name], timeout=5, cafile=cafile)


def _not_after(snapshot) -> datetime:
    return datetime.fromisoformat(snapshot.data["not_after"])


def test_valid_certificate_trusted(live_https) -> None:
    snapshot = _cert(live_https, "valid")
    assert snapshot.ok
    assert snapshot.data["trusted"] is True
    assert snapshot.data["verify_error"] is None
    assert snapshot.data["issuer"] == "CN=Uptime Simulator CA, O=Uptime, C=PL"
    assert snapshot.data["subject"] == "CN=uptime-simulator valid, O=Uptime, C=PL"
    assert snapshot.data["san"] == ["127.0.0.1", "192.168.1.32", "localhost"]
    assert _not_after(snapshot) - datetime.now(UTC) > timedelta(days=364)


def test_expiring_certificate_trusted_with_date(live_https) -> None:
    snapshot = _cert(live_https, "expiring")
    assert snapshot.data["trusted"] is True
    left = _not_after(snapshot) - datetime.now(UTC)
    # 7 dni od startu, czyli mniej niż domyślne cert_warning_days (14).
    assert timedelta(days=7) - timedelta(minutes=1) < left <= timedelta(days=7)


def test_expired_certificate_not_trusted(live_https) -> None:
    snapshot = _cert(live_https, "expired")
    assert snapshot.ok
    assert snapshot.data["trusted"] is False
    assert "expired" in snapshot.data["verify_error"]
    assert _not_after(snapshot) < datetime.now(UTC)


def test_without_simulator_ca_not_trusted(live_https) -> None:
    snapshot = _cert(live_https, "valid", cafile=None)
    assert snapshot.ok
    assert snapshot.data["trusted"] is False


def test_same_targets_over_https(live_https) -> None:
    context = ssl.create_default_context(cafile=live_https.ca_file)
    https = f"https://127.0.0.1:{live_https.ports['valid']}"
    assert "Serwis testowy" in httpx.get(f"{https}/t/demo", verify=context).text
    # Ustawienia celu z HTTP widać po HTTPS, bo to ta sama aplikacja.
    httpx.patch(f"{live_https.url}/admin/targets/demo", json={"content": "defaced"})
    assert "STRONA PODMIENIONA" in httpx.get(f"{https}/t/demo", verify=context).text
    httpx.patch(f"{live_https.url}/admin/targets/demo", json={"mode": "500"})
    assert httpx.get(f"{https}/t/demo", verify=context).status_code == 500
    assert httpx.get(f"{https}/health", verify=context).json()["status"] == "ok"


def test_ca_pem_download(live_https) -> None:
    response = httpx.get(f"{live_https.url}/ca.pem")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/x-pem-file"
    with open(live_https.ca_file, "rb") as file:
        assert response.content == file.read()
    assert b"PRIVATE KEY" not in response.content


def test_https_disabled_without_ca_dir() -> None:
    client = TestClient(create_app(delay=0))
    assert client.get("/ca.pem").status_code == 404
    assert client.get("/admin/certs").status_code == 409
    assert client.put("/admin/certs/valid").status_code == 409


def test_ca_persists_and_server_certs_are_new(tmp_path) -> None:
    first, second = create_app(delay=0), create_app(delay=0)
    ca1 = enable_tls(first, tmp_path)
    ca2 = enable_tls(second, tmp_path)
    assert ca1.cert_pem == ca2.cert_pem
    assert load_or_create_ca(tmp_path).cert_pem == ca1.cert_pem
    serials = {app.state.certs["valid"].cert.serial_number for app in (first, second)}
    assert len(serials) == 2


@pytest.mark.skipif(os.name == "nt", reason="prawa plików POSIX")
def test_ca_key_private(tmp_path) -> None:
    load_or_create_ca(tmp_path)
    assert (tmp_path / CA_KEY_FILE).stat().st_mode & 0o777 == 0o600


def test_reissue_changes_certificate_without_restart(live_https) -> None:
    before = _cert(live_https, "valid")
    response = httpx.put(f"{live_https.url}/admin/certs/valid")
    assert response.status_code == 200
    body = response.json()
    after = _cert(live_https, "valid")
    assert after.data["serial"] == body["serial"] != before.data["serial"]
    assert after.data["trusted"] is True
    assert body["days"] == 365

    httpx.put(f"{live_https.url}/admin/certs/valid", json={"days": -1}).raise_for_status()
    expired = _cert(live_https, "valid")
    assert expired.data["trusted"] is False
    assert "expired" in expired.data["verify_error"]

    httpx.put(f"{live_https.url}/admin/certs/expired", json={"days": 30}).raise_for_status()
    assert _cert(live_https, "expired").data["trusted"] is True


def test_list_certs(live_https) -> None:
    certs = httpx.get(f"{live_https.url}/admin/certs").json()
    assert set(certs) == {"valid", "expiring", "expired"}
    assert certs["expiring"]["days"] == 7
    assert certs["expired"]["days"] == -1
    assert certs["valid"]["not_after"].endswith("Z")


@pytest.mark.parametrize(
    ("name", "body", "code"),
    [
        ("inny", None, 404),
        ("valid", {"days": 4000}, 422),
        ("valid", {"days": "dużo"}, 422),
        ("valid", {"serial": 1}, 422),
    ],
)
def test_reissue_validation(live_https, name: str, body, code: int) -> None:
    response = httpx.put(f"{live_https.url}/admin/certs/{name}", json=body)
    assert response.status_code == code


def test_certs_require_token(tmp_path) -> None:
    app = create_app(delay=0, admin_token="sekret")
    enable_tls(app, tmp_path)
    client = TestClient(app)
    assert client.get("/admin/certs").status_code == 401
    assert client.put("/admin/certs/valid").status_code == 401
    good = {"X-Admin-Token": "sekret"}
    assert client.put("/admin/certs/valid", headers=good).status_code == 200
    # CA jest publiczne, więc /ca.pem nie wymaga tokenu.
    assert client.get("/ca.pem").status_code == 200


# --- handshake w pamięci: bez gniazd, więc bez wpływu programów, które przechwytują TLS ---


def _handshake(server_context: ssl.SSLContext, cafile: str, host: str) -> str | None:
    """Handshake TLS przez MemoryBIO z kontekstem klienta z checkera. None, gdy się udał."""
    from checker.checks.certificate import verified_context

    c_in, c_out, s_in, s_out = (ssl.MemoryBIO() for _ in range(4))
    client = verified_context(cafile).wrap_bio(c_in, c_out, server_hostname=host)
    server = server_context.wrap_bio(s_in, s_out, server_side=True)
    for _ in range(10):
        for side in (client, server):
            try:
                side.do_handshake()
            except ssl.SSLWantReadError:
                pass
            except ssl.SSLCertVerificationError as exc:
                return exc.verify_message
            except ssl.SSLError:
                pass  # serwer widzi alert klienta, błąd zgłasza klient
        if data := c_out.read():
            s_in.write(data)
        if data := s_out.read():
            c_in.write(data)
    try:
        client.do_handshake()
    except ssl.SSLCertVerificationError as exc:
        return exc.verify_message
    return None


@pytest.mark.parametrize("host", ["127.0.0.1", "192.168.1.32", "localhost"])
def test_certificates_verify_in_memory(tmp_path, host: str) -> None:
    # Ścisła weryfikacja X.509 (domyślna od Pythona 3.13) też musi przejść.
    app = create_app(delay=0)
    enable_tls(app, tmp_path)
    cafile = str(tmp_path / "ca.pem")
    certs = app.state.certs
    assert _handshake(certs["valid"].context, cafile, host) is None
    assert _handshake(certs["expiring"].context, cafile, host) is None
    assert "expired" in _handshake(certs["expired"].context, cafile, host)
    certs["valid"].reissue(-1)
    assert "expired" in _handshake(certs["valid"].context, cafile, host)


def test_stop_signal_stops_all_servers(tmp_path) -> None:
    import signal

    from simulator.serve import build_servers

    app = create_app(delay=0)
    enable_tls(app, tmp_path)
    servers = build_servers(app, host="127.0.0.1", http_port=0, log_level="critical")
    assert len(servers) == 4
    # docker stop: sygnał trafia do jednego serwera, a zatrzymać się mają wszystkie.
    servers[-1].handle_exit(signal.SIGTERM, None)
    assert all(server.should_exit for server in servers)


# --- worker z CA symulatora (WORKER_CA_FILE) ---


def _job(url: str, kind: str | None = None) -> dict:
    job = {"target_id": "t", "url": url, "protocol": "https", "host": "127.0.0.1"}
    if kind:
        job["kind"] = kind
    return job


def test_worker_availability_trusts_simulator_ca(live_https) -> None:
    from checker.worker import run_check

    valid = f"https://127.0.0.1:{live_https.ports['valid']}/t/demo-ok"
    expired = f"https://127.0.0.1:{live_https.ports['expired']}/t/demo-ok"
    assert run_check(_job(valid), 5, live_https.ca_file).ok
    # Bez CA symulatora cel HTTPS na VM2 wyglądałby na awarię TLS.
    assert run_check(_job(valid), 5).error_type == "tls"
    # Wygasły certyfikat to awaria TLS także z CA, jak w przeglądarce.
    assert run_check(_job(expired), 5, live_https.ca_file).error_type == "tls"


def test_worker_periodic_checks_trust_simulator_ca(live_https) -> None:
    from checker.checks import run_periodic_check

    url = f"https://127.0.0.1:{live_https.ports['expiring']}/t/demo-ok"
    for kind in ("headers", "content"):
        assert run_periodic_check(_job(url, kind), 5, live_https.ca_file).ok, kind
        assert run_periodic_check(_job(url, kind), 5).error_type == "tls", kind
    ssl_snapshot = run_periodic_check(_job(url, "ssl"), 5, live_https.ca_file)
    assert ssl_snapshot.data["trusted"] is True
