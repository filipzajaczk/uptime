"""Sprawdzanie dostępności celu (HTTP/HTTPS, port TCP, ping) z klasyfikacją typu błędu.

Podstawa funkcji F2 (HTTP, TCP i ping). Użycie z linii poleceń:

    python -m checker.availability https://example.com
    python -m checker.availability --tcp example.com:443
    python -m checker.availability --icmp example.com
"""

from __future__ import annotations

import argparse
import json
import socket
import ssl
import sys
import time
from collections.abc import Iterator
from dataclasses import asdict, dataclass
from enum import Enum
from functools import lru_cache

import certifi
import httpx

DEFAULT_TIMEOUT = 10.0
USER_AGENT = "uptime-checker/0.1"


@lru_cache(maxsize=4)
def _context_with_ca(cafile: str) -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=certifi.where())
    context.load_verify_locations(cafile)
    return context


def tls_verify(cafile: str | None = None) -> bool | ssl.SSLContext:
    """Weryfikacja TLS dla httpx: domyślne zaufane CA (certifi), a z `cafile` także to CA.

    Dodatkowe CA to CA symulatora na VM2 (WORKER_CA_FILE), żeby jego cele HTTPS nie dawały
    błędu `tls`. Kontekst powstaje raz na plik i jest współdzielony przez wątki workera.
    """
    return _context_with_ca(cafile) if cafile else True


class ErrorType(str, Enum):
    TIMEOUT = "timeout"
    DNS = "dns"
    TLS = "tls"
    CONNECTION_REFUSED = "connection_refused"
    HTTP_4XX = "http_4xx"
    HTTP_5XX = "http_5xx"
    OTHER = "other"


@dataclass(frozen=True)
class CheckResult:
    target: str
    ok: bool
    status_code: int | None = None
    response_time_ms: float | None = None
    error_type: ErrorType | None = None
    error_message: str | None = None

    def to_dict(self) -> dict:
        data = asdict(self)
        if self.error_type is not None:
            data["error_type"] = self.error_type.value
        return data


def _exception_chain(exc: BaseException) -> Iterator[BaseException]:
    """Zwraca wyjątek i wszystkie jego przyczyny (__cause__ / __context__).

    httpx opakowuje błędy niższych warstw (httpcore, socket, ssl), więc właściwą
    przyczynę trzeba odczytać z łańcucha.
    """
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        yield current
        current = current.__cause__ or current.__context__


def classify_exception(exc: BaseException) -> ErrorType:
    """Przypisuje wyjątek z warstwy sieciowej do jednego z typów błędów."""
    chain = list(_exception_chain(exc))
    # Timeout sprawdzamy najpierw: przekroczenie czasu w trakcie handshake'u TLS
    # to nadal timeout, a nie błąd TLS.
    if any(isinstance(e, (httpx.TimeoutException, TimeoutError)) for e in chain):
        return ErrorType.TIMEOUT
    for e in chain:
        if isinstance(e, socket.gaierror):
            return ErrorType.DNS
        if isinstance(e, (ssl.SSLError, ssl.CertificateError)):
            return ErrorType.TLS
        if isinstance(e, ConnectionRefusedError):
            return ErrorType.CONNECTION_REFUSED
    return ErrorType.OTHER


def classify_status(status_code: int) -> ErrorType | None:
    if 500 <= status_code <= 599:
        return ErrorType.HTTP_5XX
    if 400 <= status_code <= 499:
        return ErrorType.HTTP_4XX
    return None


def _elapsed_ms(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def check_http(
    url: str, timeout: float = DEFAULT_TIMEOUT, verify: bool | ssl.SSLContext = True
) -> CheckResult:
    """Wysyła GET na podany URL i zwraca kod odpowiedzi, czas i ewentualny typ błędu.

    Przekierowania są śledzone, a kod i czas dotyczą odpowiedzi końcowej.
    Adres bez schematu traktujemy jako HTTPS.
    """
    if "://" not in url:
        url = f"https://{url}"
    start = time.perf_counter()
    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={"User-Agent": USER_AGENT},
            verify=verify,
        ) as client:
            response = client.get(url)
    # Sprawdzenie pojedynczego celu nie może przerwać pracy workera,
    # więc każdy błąd zamieniamy na wynik.
    except Exception as exc:
        return CheckResult(
            target=url,
            ok=False,
            response_time_ms=_elapsed_ms(start),
            error_type=classify_exception(exc),
            error_message=str(exc) or type(exc).__name__,
        )
    error_type = classify_status(response.status_code)
    return CheckResult(
        target=url,
        ok=error_type is None,
        status_code=response.status_code,
        response_time_ms=_elapsed_ms(start),
        error_type=error_type,
        error_message=response.reason_phrase if error_type else None,
    )


def check_tcp(host: str, port: int, timeout: float = DEFAULT_TIMEOUT) -> CheckResult:
    """Sprawdza, czy na podanym porcie TCP da się zestawić połączenie."""
    target = f"{host}:{port}"
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout=timeout):
            pass
    except OSError as exc:
        return CheckResult(
            target=target,
            ok=False,
            response_time_ms=_elapsed_ms(start),
            error_type=classify_exception(exc),
            error_message=str(exc) or type(exc).__name__,
        )
    return CheckResult(target=target, ok=True, response_time_ms=_elapsed_ms(start))


PING_COUNT = 3
PING_PAYLOAD = b"uptime-checker-ping"
ICMP_ECHO_REQUEST = {socket.AF_INET: 8, socket.AF_INET6: 128}
ICMP_ECHO_REPLY = {socket.AF_INET: 0, socket.AF_INET6: 129}


def icmp_checksum(data: bytes) -> int:
    """Suma kontrolna internetu (RFC 1071) nagłówka ICMP z danymi."""
    if len(data) % 2:
        data += b"\x00"
    total = sum(int.from_bytes(data[i : i + 2], "big") for i in range(0, len(data), 2))
    while total >> 16:
        total = (total & 0xFFFF) + (total >> 16)
    return ~total & 0xFFFF


def build_echo_request(family: int, sequence: int) -> bytes:
    """Pakiet ICMP Echo Request. Identyfikator ustawia jądro, bo to gniazdo datagramowe."""
    header = bytes([ICMP_ECHO_REQUEST[family], 0, 0, 0, 0, 0]) + sequence.to_bytes(2, "big")
    if family == socket.AF_INET6:
        # Dla ICMPv6 sumę liczy jądro (obejmuje pseudonagłówek IPv6).
        return header + PING_PAYLOAD
    checksum = icmp_checksum(header + PING_PAYLOAD).to_bytes(2, "big")
    return header[:2] + checksum + header[4:] + PING_PAYLOAD


def parse_echo_reply(family: int, packet: bytes) -> int | None:
    """Numer sekwencji z odpowiedzi Echo Reply albo None dla innego pakietu.

    Gniazdo datagramowe ICMP na Linuksie oddaje sam nagłówek ICMP bez nagłówka IP.
    """
    if len(packet) < 8 or packet[0] != ICMP_ECHO_REPLY[family]:
        return None
    return int.from_bytes(packet[6:8], "big")


def _ping_socket(family: int) -> socket.socket:
    protocol = socket.IPPROTO_ICMP if family == socket.AF_INET else socket.IPPROTO_ICMPV6
    return socket.socket(family, socket.SOCK_DGRAM, protocol)


def check_icmp(host: str, timeout: float = DEFAULT_TIMEOUT, count: int = PING_COUNT) -> CheckResult:
    """Wysyła `count` pakietów ping. Cel działa, gdy odpowie na którykolwiek z nich.

    Używamy nieuprzywilejowanego gniazda ICMP (SOCK_DGRAM): w kontenerze Dockera pozwala
    na to domyślne net.ipv4.ping_group_range, więc worker nie potrzebuje roota ani NET_RAW.
    Czas odpowiedzi to średnia z odebranych odpowiedzi.
    """
    start = time.perf_counter()
    try:
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_DGRAM)
    except OSError as exc:
        return CheckResult(
            target=host,
            ok=False,
            response_time_ms=_elapsed_ms(start),
            error_type=classify_exception(exc),
            error_message=str(exc) or type(exc).__name__,
        )
    # IPv4 ma pierwszeństwo, tak jak przy połączeniach TCP.
    family, _, _, _, address = min(infos, key=lambda info: info[0] != socket.AF_INET)
    deadline = time.monotonic() + timeout
    rtts: list[float] = []
    try:
        with _ping_socket(family) as sock:
            per_packet = timeout / count
            for sequence in range(1, count + 1):
                sent = time.perf_counter()
                sock.sendto(build_echo_request(family, sequence), (address[0], 0, *address[2:]))
                wait_until = min(deadline, time.monotonic() + per_packet)
                while (remaining := wait_until - time.monotonic()) > 0:
                    sock.settimeout(remaining)
                    try:
                        packet = sock.recv(1024)
                    except TimeoutError:
                        break
                    if parse_echo_reply(family, packet) == sequence:
                        rtts.append((time.perf_counter() - sent) * 1000)
                        break
                if time.monotonic() >= deadline:
                    break
    except PermissionError as exc:
        return CheckResult(
            target=host,
            ok=False,
            response_time_ms=_elapsed_ms(start),
            error_type=ErrorType.OTHER,
            error_message=f"brak uprawnień do ping (net.ipv4.ping_group_range): {exc}",
        )
    except OSError as exc:
        # Np. sieć nieosiągalna przy wysyłce albo system bez gniazd ICMP (Windows).
        return CheckResult(
            target=host,
            ok=False,
            response_time_ms=_elapsed_ms(start),
            error_type=classify_exception(exc),
            error_message=str(exc) or type(exc).__name__,
        )
    if not rtts:
        return CheckResult(
            target=host,
            ok=False,
            response_time_ms=_elapsed_ms(start),
            error_type=ErrorType.TIMEOUT,
            error_message=f"brak odpowiedzi na ping ({count} pakiety)",
        )
    return CheckResult(target=host, ok=True, response_time_ms=round(sum(rtts) / len(rtts), 1))


def _parse_host_port(value: str) -> tuple[str, int]:
    host, sep, port = value.rpartition(":")
    if not sep or not host or not port.isdigit():
        raise argparse.ArgumentTypeError("oczekiwano formatu host:port")
    return host.strip("[]"), int(port)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sprawdza dostępność celu.")
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("url", nargs="?", help="adres URL do sprawdzenia (HTTP/HTTPS)")
    target.add_argument("--tcp", type=_parse_host_port, metavar="HOST:PORT", help="sprawdź port TCP")
    target.add_argument("--icmp", metavar="HOST", help="sprawdź ping (ICMP Echo)")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="limit czasu w sekundach")
    args = parser.parse_args(argv)

    if args.tcp:
        result = check_tcp(*args.tcp, timeout=args.timeout)
    elif args.icmp:
        result = check_icmp(args.icmp, timeout=args.timeout)
    else:
        result = check_http(args.url, timeout=args.timeout)
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
