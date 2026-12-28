"""Kontrola certyfikatu TLS celu (F3, rodzaj `ssl`).

Certyfikat czytamy także wtedy, gdy jest wygasły albo niezaufany: najpierw próbujemy
połączenia z weryfikacją, a gdy ta się nie uda, łączymy się drugi raz bez niej, tylko po to,
żeby odczytać daty i wystawcę. Wynik weryfikacji trafia do `trusted` i `verify_error`.

Z linii poleceń: python -m checker.checks ssl https://example.com
"""

from __future__ import annotations

import socket
import ssl

from cryptography import x509
from cryptography.x509.oid import ExtensionOID

from checker.availability import DEFAULT_TIMEOUT, classify_exception
from checker.snapshots import Snapshot, SnapshotError, SnapshotKind, failed


def _iso_z(value) -> str:
    return value.isoformat().replace("+00:00", "Z")


def format_name(name: x509.Name) -> str:
    """Nazwa w kolejności od najbardziej szczegółowej, np. „CN=R11, O=Let's Encrypt, C=US”."""
    return ", ".join(rdn.rfc4514_string() for rdn in reversed(name.rdns))


def subject_alt_names(cert: x509.Certificate) -> list[str]:
    try:
        ext = cert.extensions.get_extension_for_oid(ExtensionOID.SUBJECT_ALTERNATIVE_NAME).value
    except x509.ExtensionNotFound:
        return []
    names = ext.get_values_for_type(x509.DNSName)
    names += [str(ip) for ip in ext.get_values_for_type(x509.IPAddress)]
    return sorted(set(names))


def certificate_data(der: bytes, trusted: bool, verify_error: str | None) -> dict:
    """Pole `data` migawki `ssl` z certyfikatu w formacie DER (docs/api.md)."""
    cert = x509.load_der_x509_certificate(der)
    return {
        "issuer": format_name(cert.issuer),
        "subject": format_name(cert.subject),
        "serial": format(cert.serial_number, "x"),
        "not_before": _iso_z(cert.not_valid_before_utc),
        "not_after": _iso_z(cert.not_valid_after_utc),
        "san": subject_alt_names(cert),
        "trusted": trusted,
        "verify_error": verify_error,
    }


def _peer_certificate(
    host: str, port: int, context: ssl.SSLContext, timeout: float
) -> bytes:
    with (
        socket.create_connection((host, port), timeout=timeout) as sock,
        context.wrap_socket(sock, server_hostname=host) as tls,
    ):
        der = tls.getpeercert(binary_form=True)
    if not der:
        raise ssl.SSLError("serwer nie przesłał certyfikatu")
    return der


def _unverified_context() -> ssl.SSLContext:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE
    return context


def verified_context(cafile: str | None = None) -> ssl.SSLContext:
    """Systemowe zaufane CA, a gdy podano cafile, dodatkowo to CA (np. CA symulatora na VM2)."""
    context = ssl.create_default_context()
    if cafile:
        context.load_verify_locations(cafile)
    return context


def _failure(exc: BaseException) -> Snapshot:
    error = SnapshotError(classify_exception(exc).value)
    return failed(SnapshotKind.SSL, error, str(exc) or type(exc).__name__)


def check_certificate(
    host: str,
    port: int = 443,
    timeout: float = DEFAULT_TIMEOUT,
    cafile: str | None = None,
) -> Snapshot:
    """Pobiera certyfikat celu. ok=False tylko wtedy, gdy nie da się odczytać żadnego certyfikatu."""
    verify_error: str | None = None
    try:
        der = _peer_certificate(host, port, verified_context(cafile), timeout)
    except ssl.SSLCertVerificationError as exc:
        verify_error = exc.verify_message or str(exc)
    except (OSError, ssl.SSLError) as exc:
        # Błąd sieci (timeout, DNS, odmowa) nie zniknie bez weryfikacji, więc go zgłaszamy.
        # Inny błąd TLS sprawdzamy jeszcze bez weryfikacji, np. stary protokół serwera.
        if not isinstance(exc, ssl.SSLError):
            return _failure(exc)
        verify_error = str(exc) or type(exc).__name__
    else:
        return Snapshot(SnapshotKind.SSL, ok=True, data=certificate_data(der, True, None))

    try:
        der = _peer_certificate(host, port, _unverified_context(), timeout)
    except (OSError, ssl.SSLError) as exc:
        return _failure(exc)
    return Snapshot(SnapshotKind.SSL, ok=True, data=certificate_data(der, False, verify_error))

