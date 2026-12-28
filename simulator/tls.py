"""Certyfikaty TLS symulatora: własne CA i trzy certyfikaty serwera na osobnych portach.

CA tworzy się raz i leży w katalogu SIMULATOR_CA_DIR (na VM2 wolumen), więc restart go nie
zmienia. Certyfikaty serwera powstają przy każdym starcie i przy każdej zmianie przez
/admin/certs, więc ich daty liczą się od teraz. Klucze certyfikatów serwera są tylko
w pamięci procesu i na chwilę w katalogu tymczasowym (w kontenerze tmpfs).

Rozszerzenia spełniają tryb ścisły weryfikacji (VERIFY_X509_STRICT, domyślny od Pythona 3.13).
"""

from __future__ import annotations

import ipaddress
import os
import ssl
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

CA_CERT_FILE = "ca.pem"
CA_KEY_FILE = "ca.key"
CA_VALID_DAYS = 3650
# Nazwa certyfikatu: (port HTTPS w kontenerze, domyślna ważność w dniach od teraz).
# expiring ma mniej dni niż domyślne cert_warning_days (14), expired wygasł wczoraj.
PROFILES: dict[str, tuple[int, int]] = {
    "valid": (8443, 365),
    "expiring": (8444, 7),
    "expired": (8445, -1),
}
MAX_DAYS = 3650
# Cele są pod adresem IP, więc bez SNI: każdy certyfikat ma własny port i te same nazwy.
SAN_IPS = ("192.168.1.32", "127.0.0.1")
SAN_DNS = ("localhost",)


def _name(common_name: str) -> x509.Name:
    return x509.Name(
        [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "PL"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Uptime"),
            x509.NameAttribute(NameOID.COMMON_NAME, common_name),
        ]
    )


def _write_private(path: Path, data: bytes) -> None:
    """Zapis atomowy z prawami 0600: plik nie istnieje nawet przez chwilę z szerszymi prawami."""
    tmp = path.with_name(path.name + ".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as file:
        file.write(data)
    os.replace(tmp, path)


@dataclass(frozen=True)
class Ca:
    cert: x509.Certificate
    key: ec.EllipticCurvePrivateKey

    @property
    def cert_pem(self) -> bytes:
        return self.cert.public_bytes(serialization.Encoding.PEM)


def load_or_create_ca(ca_dir: str | os.PathLike) -> Ca:
    """Wczytuje CA z katalogu albo, gdy go nie ma, tworzy nowe i zapisuje."""
    directory = Path(ca_dir)
    cert_path, key_path = directory / CA_CERT_FILE, directory / CA_KEY_FILE
    if cert_path.exists() and key_path.exists():
        cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
        key = serialization.load_pem_private_key(key_path.read_bytes(), password=None)
        if not isinstance(key, ec.EllipticCurvePrivateKey):
            raise ValueError(f"{key_path}: oczekiwano klucza EC")
        return Ca(cert, key)

    directory.mkdir(parents=True, exist_ok=True)
    key = ec.generate_private_key(ec.SECP256R1())
    now = datetime.now(UTC)
    name = _name("Uptime Simulator CA")
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(hours=1))
        .not_valid_after(now + timedelta(days=CA_VALID_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    # Najpierw klucz: CA bez klucza przy następnym starcie i tak powstanie od nowa.
    _write_private(key_path, key_pem)
    tmp = cert_path.with_name(cert_path.name + ".tmp")
    tmp.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    os.replace(tmp, cert_path)
    return Ca(cert, key)


def issue(ca: Ca, name: str, days: int, now: datetime | None = None) -> tuple[x509.Certificate, bytes]:
    """Nowy certyfikat serwera (nowy klucz i numer seryjny), ważny do teraz + days."""
    now = now or datetime.now(UTC)
    key = ec.generate_private_key(ec.SECP256R1())
    not_after = now + timedelta(days=days)
    # Wygasły certyfikat musi mieć not_before przed not_after.
    not_before = now - timedelta(hours=1) if days > 0 else not_after - timedelta(days=30)
    san = [x509.IPAddress(ipaddress.ip_address(ip)) for ip in SAN_IPS]
    san += [x509.DNSName(dns) for dns in SAN_DNS]
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(f"uptime-simulator {name}"))
        .issuer_name(ca.cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(not_before)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectAlternativeName(san), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.key.public_key()), critical=False
        )
        .sign(ca.key, hashes.SHA256())
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    return cert, key_pem


class TlsEndpoint:
    """Jeden port HTTPS: kontekst TLS serwera i jego bieżący certyfikat.

    reissue() ładuje nowy certyfikat do tego samego SSLContext, więc serwer nie wymaga
    restartu: nowe połączenia dostają nowy certyfikat, otwarte zostają przy starym.
    """

    def __init__(self, ca: Ca, name: str, port: int, days: int) -> None:
        self.ca = ca
        self.name = name
        self.port = port
        self.context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        self.context.set_alpn_protocols(["http/1.1"])
        self.reissue(days)

    def reissue(self, days: int | None = None) -> None:
        """Nowy certyfikat z nowym numerem seryjnym. Bez days: ta sama ważność co ostatnio."""
        if days is not None:
            self.days = days
        cert, key_pem = issue(self.ca, self.name, self.days)
        chain = cert.public_bytes(serialization.Encoding.PEM) + self.ca.cert_pem
        # load_cert_chain czyta tylko pliki. Katalog tymczasowy znika zaraz po wczytaniu.
        with tempfile.TemporaryDirectory(prefix="sim-tls-") as tmp:
            cert_path, key_path = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
            cert_path.write_bytes(chain)
            _write_private(key_path, key_pem)
            self.context.load_cert_chain(cert_path, key_path)
        self.cert = cert

    def describe(self) -> dict:
        return {
            "port": self.port,
            "days": self.days,
            "serial": format(self.cert.serial_number, "x"),
            "not_before": self.cert.not_valid_before_utc.isoformat().replace("+00:00", "Z"),
            "not_after": self.cert.not_valid_after_utc.isoformat().replace("+00:00", "Z"),
        }


def create_endpoints(ca: Ca, ports: dict[str, int] | None = None) -> dict[str, TlsEndpoint]:
    """Endpointy wg PROFILES. ports nadpisuje porty (np. 0 w testach)."""
    ports = ports or {}
    return {
        name: TlsEndpoint(ca, name, ports.get(name, port), days)
        for name, (port, days) in PROFILES.items()
    }


def enable_tls(app, ca_dir: str | os.PathLike, ports: dict[str, int] | None = None) -> Ca:
    """Dołącza do aplikacji symulatora CA i endpointy TLS (app.state.ca_pem, app.state.certs)."""
    ca = load_or_create_ca(ca_dir)
    app.state.ca_pem = ca.cert_pem
    app.state.certs = create_endpoints(ca, ports)
    return ca
