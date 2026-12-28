import ipaddress
from datetime import datetime
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

# Dolna granica 15 s wynika z założeń: nie obciążamy cudzych stron.
MIN_INTERVAL_S = 15
MAX_INTERVAL_S = 86400
# Domyślne widełki optymalizatora: od 15 s do 10 min.
DEFAULT_MIN_INTERVAL_S = 15
DEFAULT_MAX_INTERVAL_S = 600

ALL_CHECKS = {"ssl", "headers", "content", "dns", "whois", "screenshot"}


def is_ip_address(host: str) -> bool:
    try:
        ipaddress.ip_address(host.strip("[]"))
        return True
    except ValueError:
        return False


def extract_host(url: str, protocol: str) -> str:
    if protocol in ("http", "https"):
        parts = urlsplit(url)
        return parts.hostname or ""
    # tcp (host:port) lub icmp (host/ip)
    cleaned = url.split("/")[0].strip()
    if ":" in cleaned and not cleaned.startswith("["):
        return cleaned.split(":")[0]
    if cleaned.startswith("[") and "]" in cleaned:
        return cleaned[1 : cleaned.index("]")]
    return cleaned


def get_default_checks(protocol: str, url: str) -> list[str]:
    if protocol not in ("http", "https"):
        return []
    host = extract_host(url, protocol)
    has_domain = bool(host) and not is_ip_address(host)

    checks = []
    if protocol == "https":
        checks.append("ssl")
    checks.extend(["headers", "content"])
    if has_domain:
        checks.extend(["dns", "whois"])
    checks.append("screenshot")
    return checks


class TargetCreate(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    name: str = Field(
        ...,
        min_length=1,
        max_length=255,
        description="Nazwa celu / alias podmiotu",
    )
    url: str = Field(
        ...,
        min_length=1,
        max_length=2048,
        description="Adres URL (http/https) albo host lub IP (tcp/icmp)",
    )
    protocol: Literal["http", "https", "tcp", "icmp"] = Field(
        default="https", description="Protokół sprawdzenia"
    )
    check_interval_seconds: int = Field(
        default=60,
        ge=MIN_INTERVAL_S,
        le=MAX_INTERVAL_S,
        description="Interwał sprawdzania w sekundach",
    )
    min_interval_seconds: int | None = Field(
        default=None,
        ge=MIN_INTERVAL_S,
        le=MAX_INTERVAL_S,
        description="Najkrótszy interwał dla optymalizatora, domyślnie 15 s",
    )
    max_interval_seconds: int | None = Field(
        default=None,
        ge=MIN_INTERVAL_S,
        le=MAX_INTERVAL_S,
        description="Najdłuższy interwał dla optymalizatora, domyślnie 600 s",
    )
    weight: int = Field(
        default=5,
        ge=1,
        le=10,
        description="Waga ważności celu (1-10), używana przez optymalizator",
    )
    is_active: bool = Field(default=True, description="Czy monitorowanie jest aktywne")
    checks: list[str] | None = Field(
        default=None,
        description="Lista włączonych kontroli okresowych. None oznacza wartości domyślne dla protokołu.",
    )

    @model_validator(mode="after")
    def check_url(self) -> "TargetCreate":
        if self.protocol in ("http", "https"):
            parts = urlsplit(self.url)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise ValueError("dla http/https podaj pełny adres, np. https://example.com")
            if parts.scheme != self.protocol:
                # Worker łączy się według schematu adresu, a kontrole (np. ssl) według protokołu.
                raise ValueError(
                    f"adres musi zaczynać się od {self.protocol}://, zgodnie z protokołem celu"
                )
        elif any(c.isspace() for c in self.url):
            raise ValueError("adres hosta nie może zawierać spacji")
        elif self.protocol == "icmp" and (
            "://" in self.url or "/" in self.url or self.url.count(":") == 1
        ):
            # Ping nie ma schematu, ścieżki ani portu. Dwa i więcej dwukropków to adres IPv6.
            raise ValueError("dla ping podaj sam host lub adres IP, np. example.com")
        return self

    @model_validator(mode="after")
    def check_intervals(self) -> "TargetCreate":
        check = self.check_interval_seconds
        if self.min_interval_seconds is None:
            self.min_interval_seconds = min(DEFAULT_MIN_INTERVAL_S, check)
        if self.max_interval_seconds is None:
            self.max_interval_seconds = max(DEFAULT_MAX_INTERVAL_S, check)
        if not self.min_interval_seconds <= check <= self.max_interval_seconds:
            raise ValueError(
                "musi zachodzić min_interval_seconds <= interwał <= max_interval_seconds"
            )
        return self

    @model_validator(mode="after")
    def check_and_set_checks(self) -> "TargetCreate":
        if self.checks is None:
            self.checks = get_default_checks(self.protocol, self.url)
            return self

        # Weryfikacja unikalności i poprawności nazw
        invalid = set(self.checks) - ALL_CHECKS
        if invalid:
            raise ValueError(f"nieznany rodzaj w checks: {', '.join(sorted(invalid))}")

        host = extract_host(self.url, self.protocol)
        is_ip = is_ip_address(host)

        if "ssl" in self.checks and self.protocol != "https":
            raise ValueError("kontrola ssl jest dozwolona tylko dla protokołu https")

        if any(
            c in self.checks for c in ("headers", "content", "screenshot")
        ) and self.protocol not in ("http", "https"):
            raise ValueError(
                "kontrole headers, content i screenshot wymagają protokołu http lub https"
            )

        if any(c in self.checks for c in ("dns", "whois")) and is_ip:
            raise ValueError("kontrole dns i whois wymagają nazwy domeny, a nie adresu IP")

        # Zachowaj kolejność bez duplikatów
        self.checks = list(dict.fromkeys(self.checks))
        return self


class TargetUpdate(BaseModel):
    """Zmiana części pól. Limity sprawdza endpoint na całym celu po scaleniu z tymi zmianami."""

    name: str | None = None
    url: str | None = None
    protocol: str | None = None
    check_interval_seconds: int | None = None
    min_interval_seconds: int | None = None
    max_interval_seconds: int | None = None
    weight: int | None = None
    is_active: bool | None = None
    checks: list[str] | None = None


class TargetResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    url: str
    protocol: str
    check_interval_seconds: int
    min_interval_seconds: int
    max_interval_seconds: int
    weight: int
    is_active: bool
    checks: list[str] = Field(default_factory=list)
    next_check_at: datetime | None
    last_checked_at: datetime | None
    status: str
    status_changed_at: datetime | None
    created_at: datetime
    updated_at: datetime
