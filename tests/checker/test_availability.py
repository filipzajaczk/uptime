"""Testy sprawdzania dostępności.

Wszystkie testy działają lokalnie (127.0.0.1) i nie wysyłają ruchu do cudzych serwisów.
"""

from __future__ import annotations

import socket
import ssl
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest

from checker import availability
from checker.availability import (
    ErrorType,
    build_echo_request,
    check_http,
    check_icmp,
    check_tcp,
    classify_exception,
    classify_status,
    icmp_checksum,
    main,
    parse_echo_reply,
)


class _StatusHandler(BaseHTTPRequestHandler):
    """Odpowiada kodem podanym w ścieżce, np. GET /503 -> 503."""

    def do_GET(self) -> None:
        code = int(self.path.strip("/") or 200)
        self.send_response(code)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, format: str, *args) -> None:
        pass


@pytest.fixture
def http_server() -> Iterator[str]:
    server = ThreadingHTTPServer(("127.0.0.1", 0), _StatusHandler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    host, port = server.server_address[:2]
    yield f"{host}:{port}"
    server.shutdown()
    server.server_close()


@pytest.fixture
def silent_port() -> Iterator[int]:
    """Port, który przyjmuje połączenie TCP, ale nigdy nie odpowiada."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    sock.listen()
    yield sock.getsockname()[1]
    sock.close()


@pytest.fixture
def closed_port() -> int:
    """Port, na którym nikt nie nasłuchuje."""
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.fixture
def no_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    """Symuluje brak rozwiązania nazwy bez odpytywania prawdziwego DNS."""

    def fail(*args, **kwargs):
        raise socket.gaierror(socket.EAI_NONAME, "Name or service not known")

    monkeypatch.setattr(socket, "getaddrinfo", fail)


# --- HTTP ---


def test_http_ok_returns_status_and_time(http_server: str) -> None:
    result = check_http(f"http://{http_server}/200")
    assert result.ok
    assert result.status_code == 200
    assert result.response_time_ms is not None and result.response_time_ms >= 0
    assert result.error_type is None


@pytest.mark.parametrize("code", [500, 503])
def test_http_5xx(http_server: str, code: int) -> None:
    result = check_http(f"http://{http_server}/{code}")
    assert not result.ok
    assert result.status_code == code
    assert result.error_type is ErrorType.HTTP_5XX


def test_http_4xx(http_server: str) -> None:
    result = check_http(f"http://{http_server}/404")
    assert not result.ok
    assert result.error_type is ErrorType.HTTP_4XX


def test_http_timeout(silent_port: int) -> None:
    result = check_http(f"http://127.0.0.1:{silent_port}/", timeout=0.5)
    assert not result.ok
    assert result.status_code is None
    assert result.error_type is ErrorType.TIMEOUT


def test_http_connection_refused(closed_port: int) -> None:
    # Na Windows odmowa połączenia przychodzi dopiero po ok. 2 s ponowień,
    # dlatego limit czasu jest większy.
    result = check_http(f"http://127.0.0.1:{closed_port}/", timeout=5)
    assert result.error_type is ErrorType.CONNECTION_REFUSED


def test_http_dns_error(no_dns: None) -> None:
    result = check_http("https://nie-istnieje.invalid/")
    assert result.error_type is ErrorType.DNS


def test_https_to_plain_http_server_is_tls_error(http_server: str) -> None:
    # Serwer mówi zwykłym HTTP, więc handshake TLS się nie uda.
    result = check_http(f"https://{http_server}/")
    assert result.error_type is ErrorType.TLS


def test_url_without_scheme_defaults_to_https(no_dns: None) -> None:
    result = check_http("nie-istnieje.invalid")
    assert result.target == "https://nie-istnieje.invalid"


# --- TCP ---


def test_tcp_open_port(http_server: str) -> None:
    host, port = http_server.split(":")
    result = check_tcp(host, int(port))
    assert result.ok
    assert result.error_type is None


def test_tcp_connection_refused(closed_port: int) -> None:
    result = check_tcp("127.0.0.1", closed_port, timeout=5)
    assert not result.ok
    assert result.error_type is ErrorType.CONNECTION_REFUSED


def test_tcp_dns_error(no_dns: None) -> None:
    result = check_tcp("nie-istnieje.invalid", 443)
    assert result.error_type is ErrorType.DNS


# --- klasyfikacja ---


def _wrapped(cause: BaseException, outer: BaseException) -> BaseException:
    outer.__cause__ = cause
    return outer


@pytest.mark.parametrize(
    ("exc", "expected"),
    [
        (_wrapped(socket.gaierror(), httpx.ConnectError("x")), ErrorType.DNS),
        (_wrapped(ssl.SSLCertVerificationError(), httpx.ConnectError("x")), ErrorType.TLS),
        (_wrapped(ConnectionRefusedError(), httpx.ConnectError("x")), ErrorType.CONNECTION_REFUSED),
        (_wrapped(ssl.SSLError(), httpx.ConnectTimeout("x")), ErrorType.TIMEOUT),
        (TimeoutError(), ErrorType.TIMEOUT),
        (ValueError("x"), ErrorType.OTHER),
    ],
)
def test_classify_exception(exc: BaseException, expected: ErrorType) -> None:
    assert classify_exception(exc) is expected


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (200, None),
        (301, None),
        (404, ErrorType.HTTP_4XX),
        (500, ErrorType.HTTP_5XX),
        (599, ErrorType.HTTP_5XX),
    ],
)
def test_classify_status(code: int, expected: ErrorType | None) -> None:
    assert classify_status(code) is expected


# --- CLI ---


def test_cli_exit_code(http_server: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert main([f"http://{http_server}/200"]) == 0
    assert '"status_code": 200' in capsys.readouterr().out
    assert main([f"http://{http_server}/503"]) == 1


# --- Ping ---


class _FakePingSocket:
    """Atrapa gniazda ICMP: odpowiada na wybrane numery sekwencji, resztę gubi."""

    def __init__(self, answer: set[int], extra_first: bytes | None = None) -> None:
        self.answer = answer
        self.extra_first = extra_first
        self.sent: list[bytes] = []
        self._pending: list[bytes] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc) -> None:
        pass

    def sendto(self, packet: bytes, address) -> None:
        self.sent.append(packet)
        sequence = int.from_bytes(packet[6:8], "big")
        if self.extra_first is not None:
            self._pending.append(self.extra_first)
        if sequence in self.answer:
            self._pending.append(bytes([0, 0]) + packet[2:])

    def settimeout(self, value: float) -> None:
        pass

    def recv(self, size: int) -> bytes:
        if self._pending:
            return self._pending.pop(0)
        raise TimeoutError


def _use_fake_socket(monkeypatch: pytest.MonkeyPatch, fake: _FakePingSocket) -> None:
    monkeypatch.setattr(availability, "_ping_socket", lambda family: fake)


def test_echo_request_has_valid_checksum() -> None:
    packet = build_echo_request(socket.AF_INET, 7)
    assert packet[0] == 8 and packet[1] == 0
    assert int.from_bytes(packet[6:8], "big") == 7
    # Suma kontrolna poprawnego pakietu liczona razem z polem sumy daje 0.
    assert icmp_checksum(packet) == 0


def test_echo_request_ipv6_leaves_checksum_to_kernel() -> None:
    packet = build_echo_request(socket.AF_INET6, 1)
    assert packet[0] == 128 and packet[2:4] == b"\x00\x00"


def test_icmp_checksum_odd_length() -> None:
    assert icmp_checksum(b"\x01") == icmp_checksum(b"\x01\x00")


@pytest.mark.parametrize(
    ("family", "packet", "expected"),
    [
        (socket.AF_INET, bytes([0, 0, 0, 0, 0, 1, 0, 5]), 5),
        (socket.AF_INET6, bytes([129, 0, 0, 0, 0, 1, 0, 2]), 2),
        (socket.AF_INET, bytes([3, 1, 0, 0, 0, 0, 0, 0]), None),
        (socket.AF_INET, bytes([0, 0, 0]), None),
    ],
)
def test_parse_echo_reply(family: int, packet: bytes, expected: int | None) -> None:
    assert parse_echo_reply(family, packet) == expected


def test_icmp_ok_when_target_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakePingSocket(answer={1, 2, 3})
    _use_fake_socket(monkeypatch, fake)
    result = check_icmp("127.0.0.1", timeout=1)
    assert result.ok
    assert result.target == "127.0.0.1"
    assert result.status_code is None and result.error_type is None
    assert result.response_time_ms is not None and result.response_time_ms >= 0
    assert len(fake.sent) == 3


def test_icmp_one_answer_is_enough(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_fake_socket(monkeypatch, _FakePingSocket(answer={3}))
    assert check_icmp("127.0.0.1", timeout=1).ok


def test_icmp_ignores_other_packets(monkeypatch: pytest.MonkeyPatch) -> None:
    unreachable = bytes([3, 1, 0, 0, 0, 0, 0, 1])
    _use_fake_socket(monkeypatch, _FakePingSocket(answer={1}, extra_first=unreachable))
    assert check_icmp("127.0.0.1", timeout=1).ok


def test_icmp_timeout_without_answers(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_fake_socket(monkeypatch, _FakePingSocket(answer=set()))
    result = check_icmp("127.0.0.1", timeout=0.3)
    assert not result.ok
    assert result.error_type is ErrorType.TIMEOUT
    assert result.error_message == "brak odpowiedzi na ping (3 pakiety)"


def test_icmp_dns_error(no_dns: None) -> None:
    result = check_icmp("nie-istnieje.invalid", timeout=1)
    assert result.error_type is ErrorType.DNS


def test_icmp_without_permission_is_explained(monkeypatch: pytest.MonkeyPatch) -> None:
    def denied(family: int):
        raise PermissionError(1, "Operation not permitted")

    monkeypatch.setattr(availability, "_ping_socket", denied)
    result = check_icmp("127.0.0.1", timeout=1)
    assert result.error_type is ErrorType.OTHER
    assert "ping_group_range" in result.error_message


def test_icmp_unsupported_system_does_not_raise(monkeypatch: pytest.MonkeyPatch) -> None:
    def unsupported(family: int):
        raise OSError(10043, "protokół niedostępny")

    monkeypatch.setattr(availability, "_ping_socket", unsupported)
    result = check_icmp("127.0.0.1", timeout=1)
    assert not result.ok and result.error_type is ErrorType.OTHER


def _icmp_supported() -> bool:
    try:
        availability._ping_socket(socket.AF_INET).close()
    except OSError:
        return False
    return True


@pytest.mark.skipif(not _icmp_supported(), reason="system bez nieuprzywilejowanych gniazd ICMP")
def test_real_ping_to_localhost() -> None:
    result = check_icmp("127.0.0.1", timeout=3)
    assert result.ok, result.error_message


def test_cli_icmp(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    _use_fake_socket(monkeypatch, _FakePingSocket(answer={1}))
    assert main(["--icmp", "127.0.0.1", "--timeout", "1"]) == 0
    assert '"ok": true' in capsys.readouterr().out
