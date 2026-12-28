"""Testy kontroli okresowych: certyfikat, nagłówki, treść i wspólne migawki.

Wszystko działa lokalnie (127.0.0.1). Certyfikaty generujemy w teście: własne CA, certyfikat
ważny, wygasły i samopodpisany. Żadnego ruchu do cudzych serwisów.
"""

from __future__ import annotations

import json
import socket
import ssl
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from ipaddress import IPv4Address
from pathlib import Path
from typing import ClassVar

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from checker import checks
from checker.checks import content as content_module
from checker.checks import run_periodic_check
from checker.checks.certificate import check_certificate, verified_context
from checker.checks.content import check_content, visible_text
from checker.checks.headers import SECURITY_HEADERS, check_headers
from checker.snapshots import (
    HASHED_FIELDS,
    Snapshot,
    SnapshotError,
    SnapshotKind,
    failed,
    snapshot_hash,
)

CONTRACT = Path(__file__).parents[1] / "contract"
NOW = datetime.now(UTC)


def contract(name: str):
    return json.loads((CONTRACT / name).read_text(encoding="utf-8"))


# --- PKI testowe -----------------------------------------------------------------------------


def _name(common_name: str, org: str | None = None) -> x509.Name:
    attrs = [x509.NameAttribute(NameOID.COUNTRY_NAME, "PL")]
    if org:
        attrs.append(x509.NameAttribute(NameOID.ORGANIZATION_NAME, org))
    attrs.append(x509.NameAttribute(NameOID.COMMON_NAME, common_name))
    return x509.Name(attrs)


def _certificate(
    subject: x509.Name,
    key: ec.EllipticCurvePrivateKey,
    issuer: x509.Name,
    issuer_key: ec.EllipticCurvePrivateKey,
    not_before: datetime,
    not_after: datetime,
    *,
    ca: bool = False,
    serial: int | None = None,
) -> x509.Certificate:
    builder = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(issuer)
        .public_key(key.public_key())
        .serial_number(serial or x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
        # KeyUsage, SKI i AKI wymaga ścisła weryfikacja (VERIFY_X509_STRICT, domyślna od
        # Pythona 3.13). Bez AKI weryfikacja kończy się „Missing Authority Key Identifier”.
        .add_extension(
            x509.KeyUsage(
                digital_signature=not ca,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=ca,
                crl_sign=ca,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(issuer_key.public_key()),
            critical=False,
        )
    )
    if not ca:
        builder = builder.add_extension(
            x509.SubjectAlternativeName(
                [x509.DNSName("localhost"), x509.IPAddress(IPv4Address("127.0.0.1"))]
            ),
            critical=False,
        )
    return builder.sign(issuer_key, hashes.SHA256())


class Pki:
    """Pliki PEM: CA oraz trzy certyfikaty serwera (ważny, wygasły, samopodpisany)."""

    def __init__(self, directory: Path) -> None:
        self.dir = directory
        ca_key = ec.generate_private_key(ec.SECP256R1())
        ca_name = _name("Uptime Test CA", "Uptime")
        ca_cert = _certificate(
            ca_name,
            ca_key,
            ca_name,
            ca_key,
            NOW - timedelta(days=30),
            NOW + timedelta(days=365),
            ca=True,
        )
        self.ca_file = self._write("ca.pem", ca_cert)
        self.valid = self._leaf(
            "valid", ca_name, ca_key, NOW - timedelta(days=1), NOW + timedelta(days=90), 0x1A2B
        )
        self.expired = self._leaf(
            "expired", ca_name, ca_key, NOW - timedelta(days=90), NOW - timedelta(days=1)
        )
        self.self_signed = self._leaf(
            "self", None, None, NOW - timedelta(days=1), NOW + timedelta(days=30)
        )

    def _write(self, name: str, cert: x509.Certificate) -> str:
        path = self.dir / name
        path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return str(path)

    def _leaf(
        self, name, issuer, issuer_key, not_before, not_after, serial=None
    ) -> tuple[str, str]:
        key = ec.generate_private_key(ec.SECP256R1())
        subject = _name("localhost")
        cert = _certificate(
            subject, key, issuer or subject, issuer_key or key, not_before, not_after, serial=serial
        )
        key_path = self.dir / f"{name}.key"
        key_path.write_bytes(
            key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        return self._write(f"{name}.pem", cert), str(key_path)


@pytest.fixture(scope="module")
def pki(tmp_path_factory: pytest.TempPathFactory) -> Pki:
    return Pki(tmp_path_factory.mktemp("pki"))


# --- Serwery testowe -------------------------------------------------------------------------

PAGE = """<!doctype html>
<html><head><title>Urząd demo</title>
<style>body { color: red }</style>
<script>var secret = "nie pokazuj";</script></head>
<body><!-- komentarz -->
<h1>Strona   testowa</h1><p>Akapit&nbsp;pierwszy</p><p>drugi</p>
<noscript>włącz JS</noscript>
</body></html>"""


class _Handler(BaseHTTPRequestHandler):
    routes: ClassVar[dict[str, tuple[int, dict[str, str], bytes]]] = {}

    def do_GET(self) -> None:
        status, headers, body = self.routes.get(self.path, (404, {}, b"nie ma"))
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args) -> None:
        pass


ROUTES = {
    "/": (
        200,
        {
            "Content-Type": "text/html; charset=utf-8",
            "Strict-Transport-Security": "max-age=31536000",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Referrer-Policy": "same-origin",
            "Set-Cookie": "sesja=1",
        },
        PAGE.encode("utf-8"),
    ),
    "/redirect": (302, {"Location": "/"}, b""),
    "/plain": (
        200,
        {"Content-Type": "text/plain; charset=utf-8"},
        "  tekst\n\n  zwykły  ".encode(),
    ),
    "/error": (503, {"Content-Type": "text/html"}, b"<h1>awaria</h1>"),
}


@pytest.fixture
def make_server() -> Iterator[Callable[[tuple[str, str] | None], str]]:
    servers: list[ThreadingHTTPServer] = []

    def start(cert_and_key: tuple[str, str] | None = None) -> str:
        handler = type("Handler", (_Handler,), {"routes": ROUTES})
        server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        scheme = "http"
        if cert_and_key:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(*cert_and_key)
            server.socket = context.wrap_socket(server.socket, server_side=True)
            scheme = "https"
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers.append(server)
        return f"{scheme}://127.0.0.1:{server.server_address[1]}"

    yield start
    for server in servers:
        server.shutdown()
        server.server_close()


def _port(url: str) -> int:
    return int(url.rsplit(":", 1)[1])


@pytest.fixture
def closed_port() -> int:
    # Na Windows odmowa połączenia przychodzi dopiero po około 2 s, stąd timeout 5 s w testach.
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def silent_port() -> Iterator[int]:
    """Port, który przyjmuje połączenie, ale nic nie odpowiada (handshake TLS się nie kończy)."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        yield sock.getsockname()[1]


# --- Migawki i hash --------------------------------------------------------------------------


def test_snapshot_hash_reproduces_contract_example() -> None:
    request = contract("worker_snapshot_request.json")
    assert snapshot_hash(request["kind"], request["data"]) == request["hash"]


def test_snapshot_hash_uses_only_hashed_fields() -> None:
    ssl_data = contract("snapshot_data_examples.json")["ssl"]
    base = snapshot_hash("ssl", ssl_data)
    assert (
        snapshot_hash("ssl", {**ssl_data, "trusted": False, "not_before": "2000-01-01T00:00:00Z"})
        == base
    )
    for field in HASHED_FIELDS[SnapshotKind.SSL]:
        changed = {**ssl_data, field: "inna wartość"}
        assert snapshot_hash("ssl", changed) != base, field


@pytest.mark.parametrize("kind", ["whois", "screenshot"])
def test_snapshot_hash_refuses_kinds_with_own_hash(kind: str) -> None:
    with pytest.raises(ValueError):
        snapshot_hash(kind, {})


def test_payload_has_exactly_the_contract_fields() -> None:
    request = contract("worker_snapshot_request.json")
    snapshot = Snapshot(SnapshotKind.DNS, ok=True, data=request["data"])
    payload = snapshot.to_payload(
        request["target_id"], datetime.fromisoformat(request["captured_at"])
    )
    assert payload == request


def test_failed_payload_has_no_hash_and_no_data() -> None:
    payload = failed(SnapshotKind.CONTENT, SnapshotError.TIMEOUT, "x" * 1000).to_payload("t", NOW)
    assert payload["ok"] is False
    assert payload["hash"] is None and payload["data"] is None
    assert payload["error_type"] == "timeout"
    assert len(payload["error_message"]) == 500


# --- Certyfikat ------------------------------------------------------------------------------


def test_certificate_trusted_by_extra_ca(pki: Pki, make_server) -> None:
    url = make_server(pki.valid)
    snapshot = check_certificate("127.0.0.1", _port(url), timeout=5, cafile=pki.ca_file)
    assert snapshot.ok
    data = snapshot.data
    assert set(data) == set(contract("snapshot_data_examples.json")["ssl"])
    assert data["trusted"] is True and data["verify_error"] is None
    assert data["issuer"] == "CN=Uptime Test CA, O=Uptime, C=PL"
    assert data["subject"] == "CN=localhost, C=PL"
    assert data["serial"] == "1a2b"
    assert data["san"] == ["127.0.0.1", "localhost"]
    assert data["not_after"].endswith("Z")
    assert datetime.fromisoformat(data["not_after"]) > NOW
    assert snapshot.hash == snapshot_hash("ssl", data)


def test_certificate_without_ca_is_read_but_not_trusted(pki: Pki, make_server) -> None:
    url = make_server(pki.valid)
    snapshot = check_certificate("127.0.0.1", _port(url), timeout=5)
    assert snapshot.ok
    assert snapshot.data["trusted"] is False
    assert snapshot.data["verify_error"]
    assert snapshot.data["issuer"] == "CN=Uptime Test CA, O=Uptime, C=PL"


def test_expired_certificate_has_dates(pki: Pki, make_server) -> None:
    url = make_server(pki.expired)
    snapshot = check_certificate("127.0.0.1", _port(url), timeout=5, cafile=pki.ca_file)
    assert snapshot.ok
    assert snapshot.data["trusted"] is False
    assert "expired" in snapshot.data["verify_error"]
    assert datetime.fromisoformat(snapshot.data["not_after"]) < NOW


def test_self_signed_certificate(pki: Pki, make_server) -> None:
    url = make_server(pki.self_signed)
    snapshot = check_certificate("127.0.0.1", _port(url), timeout=5)
    assert snapshot.ok
    assert snapshot.data["trusted"] is False
    assert snapshot.data["issuer"] == snapshot.data["subject"] == "CN=localhost, C=PL"


def test_trust_does_not_change_hash(pki: Pki, make_server) -> None:
    url = make_server(pki.valid)
    trusted = check_certificate("127.0.0.1", _port(url), timeout=5, cafile=pki.ca_file)
    untrusted = check_certificate("127.0.0.1", _port(url), timeout=5)
    assert trusted.data["trusted"] != untrusted.data["trusted"]
    assert trusted.hash == untrusted.hash


def test_certificate_on_plain_http_is_tls_error(make_server) -> None:
    url = make_server(None)
    snapshot = check_certificate("127.0.0.1", _port(url), timeout=5)
    assert not snapshot.ok
    assert snapshot.error_type is SnapshotError.TLS
    assert snapshot.data is None


def test_certificate_connection_refused(closed_port: int) -> None:
    snapshot = check_certificate("127.0.0.1", closed_port, timeout=5)
    assert snapshot.error_type is SnapshotError.CONNECTION_REFUSED


def test_certificate_timeout(silent_port: int) -> None:
    snapshot = check_certificate("127.0.0.1", silent_port, timeout=0.5)
    assert snapshot.error_type is SnapshotError.TIMEOUT


# --- Nagłówki --------------------------------------------------------------------------------


def test_headers_lists_security_headers_and_missing(make_server) -> None:
    snapshot = check_headers(make_server(None) + "/", timeout=5)
    assert snapshot.ok
    data = snapshot.data
    assert set(data) == set(contract("snapshot_data_examples.json")["headers"])
    assert list(data["headers"]) == list(SECURITY_HEADERS)
    assert data["headers"]["x-frame-options"] == "DENY"
    assert data["headers"]["content-security-policy"] is None
    # Serwer testowy z http.server sam dodaje nagłówek Server.
    assert data["headers"]["server"]
    assert data["missing"] == ["content-security-policy"]
    assert data["status_code"] == 200


def test_headers_follow_redirect(make_server) -> None:
    snapshot = check_headers(make_server(None) + "/redirect", timeout=5)
    assert snapshot.ok and snapshot.data["status_code"] == 200
    assert snapshot.data["headers"]["x-frame-options"] == "DENY"


def test_headers_hash_ignores_other_headers(make_server) -> None:
    base = make_server(None)
    a = check_headers(base + "/", timeout=5)
    b = check_headers(base + "/redirect", timeout=5)
    assert a.hash == b.hash


def test_headers_over_https_with_extra_ca(pki: Pki, make_server) -> None:
    url = make_server(pki.valid) + "/"
    snapshot = check_headers(url, timeout=5, verify=verified_context(pki.ca_file))
    assert snapshot.ok
    untrusted = check_headers(url, timeout=5)
    assert untrusted.error_type is SnapshotError.TLS


def test_headers_of_error_page_are_a_failed_snapshot(make_server) -> None:
    snapshot = check_headers(make_server(None) + "/error", timeout=5)
    assert not snapshot.ok
    assert snapshot.error_type is SnapshotError.HTTP_5XX
    assert snapshot.error_message == "HTTP 503"


# --- Treść -----------------------------------------------------------------------------------


def test_visible_text_skips_scripts_styles_and_comments() -> None:
    assert visible_text(PAGE) == "Urząd demo Strona testowa Akapit pierwszy drugi"


def test_visible_text_separates_blocks_but_not_inline() -> None:
    assert visible_text("<div>a</div><div>b</div><p>c<b>d</b></p>") == "a b cd"


def test_content_of_html_page(make_server) -> None:
    snapshot = check_content(make_server(None) + "/", timeout=5)
    assert snapshot.ok
    data = snapshot.data
    assert set(data) == set(contract("snapshot_data_examples.json")["content"])
    assert data["text"] == "Urząd demo Strona testowa Akapit pierwszy drugi"
    assert data["length"] == len(PAGE.encode("utf-8"))
    assert data["truncated"] is False
    assert snapshot.hash == snapshot_hash("content", data)


def test_content_of_plain_text(make_server) -> None:
    snapshot = check_content(make_server(None) + "/plain", timeout=5)
    assert snapshot.data["text"] == "tekst zwykły"


def test_content_is_truncated(make_server, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(content_module, "MAX_TEXT_CHARS", 10)
    snapshot = check_content(make_server(None) + "/", timeout=5)
    assert snapshot.data["text"] == "Urząd demo"
    assert snapshot.data["truncated"] is True


def test_content_of_error_page_is_a_failed_snapshot(make_server) -> None:
    snapshot = check_content(make_server(None) + "/missing", timeout=5)
    assert not snapshot.ok
    assert snapshot.error_type is SnapshotError.HTTP_4XX


def test_content_connection_refused(closed_port: int) -> None:
    snapshot = check_content(f"http://127.0.0.1:{closed_port}/", timeout=5)
    assert snapshot.error_type is SnapshotError.CONNECTION_REFUSED


# --- Wybór kontroli z zadania ----------------------------------------------------------------


def _job(kind: str, url: str) -> dict:
    return {"target_id": "t", "kind": kind, "url": url, "host": "127.0.0.1"}


def test_run_periodic_check_dispatches_by_kind(make_server) -> None:
    base = make_server(None)
    assert run_periodic_check(_job("content", base + "/"), timeout=5).kind is SnapshotKind.CONTENT
    assert run_periodic_check(_job("headers", base + "/"), timeout=5).kind is SnapshotKind.HEADERS


def test_ssl_for_http_target_is_not_applicable() -> None:
    snapshot = run_periodic_check(_job("ssl", "http://localhost/"))
    assert snapshot.error_type is SnapshotError.NOT_APPLICABLE


def test_ssl_uses_port_from_url(pki: Pki, make_server, monkeypatch: pytest.MonkeyPatch) -> None:
    url = make_server(pki.valid)
    snapshot = run_periodic_check(_job("ssl", url), timeout=5)
    assert snapshot.ok and snapshot.data["subject"] == "CN=localhost, C=PL"


def test_kind_of_other_worker_is_not_applicable() -> None:
    snapshot = run_periodic_check(_job("dns", "https://localhost/"))
    assert snapshot.kind is SnapshotKind.DNS
    assert snapshot.error_type is SnapshotError.NOT_APPLICABLE


def test_unknown_kind_is_a_job_error() -> None:
    with pytest.raises(ValueError):
        run_periodic_check(_job("ping", "https://localhost/"))


def test_exception_in_check_becomes_failed_snapshot(monkeypatch: pytest.MonkeyPatch) -> None:
    def broken(job: dict, timeout: float, ca_file: str | None) -> Snapshot:
        raise RuntimeError("coś poszło nie tak")

    monkeypatch.setitem(checks.CHECKS, SnapshotKind.CONTENT, broken)
    snapshot = run_periodic_check(_job("content", "https://localhost/"))
    assert not snapshot.ok
    assert snapshot.error_type is SnapshotError.OTHER
    assert snapshot.error_message == "coś poszło nie tak"
