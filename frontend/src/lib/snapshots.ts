import type { CheckKind, Protocol, Snapshot, SnapshotErrorType } from "../api/types";
import { CHECK_KINDS } from "../api/types";
import { ERROR_LABEL } from "./format";

export const KIND_LABEL: Record<CheckKind, string> = {
  ssl: "Certyfikat",
  headers: "Nagłówki",
  content: "Treść",
  dns: "DNS",
  whois: "WHOIS",
  screenshot: "Zrzut ekranu",
};

export const KIND_HINT: Record<CheckKind, string> = {
  ssl: "wystawca i daty certyfikatu TLS",
  headers: "nagłówki bezpieczeństwa HTTP",
  content: "widoczny tekst strony",
  dns: "rekordy A, AAAA, CNAME, MX, NS, TXT",
  whois: "rejestrator, daty i serwery NS domeny",
  screenshot: "zrzut ekranu i różnica z poprzednim",
};

const SNAPSHOT_ERROR_LABEL: Record<SnapshotErrorType, string> = {
  ...ERROR_LABEL,
  not_found: "Nie znaleziono",
  rate_limited: "Limit zapytań",
  not_applicable: "Nie dotyczy celu",
};

export function snapshotErrorLabel(error: SnapshotErrorType | null): string {
  return error ? SNAPSHOT_ERROR_LABEL[error] : "Nieznany błąd";
}

export type CertSeverity = "expired" | "warning" | "ok";

/** Wygasły, w oknie ostrzeżenia z ustawień (`cert_warning_days`) albo ważny dłużej. */
export function certSeverity(daysLeft: number, warningDays: number): CertSeverity {
  if (daysLeft < 0) return "expired";
  if (daysLeft <= warningDays) return "warning";
  return "ok";
}

/**
 * `days_left` z API to pełne doby do końca ważności zaokrąglone w dół, więc dla wygasłego
 * certyfikatu −1 znaczy „w ciągu ostatniej doby”, a −2 „dobę temu” (jak w alertach workera).
 */
export function formatDaysLeft(daysLeft: number): string {
  if (daysLeft < 0) {
    const elapsed = -daysLeft - 1;
    if (elapsed === 0) return "wygasł w ciągu ostatniej doby";
    return elapsed === 1 ? "wygasł 1 dzień temu" : `wygasł ${elapsed} dni temu`;
  }
  if (daysLeft === 0) return "wygasa dziś";
  return daysLeft === 1 ? "1 dzień" : `${daysLeft} dni`;
}

export type DiffLine = "added" | "removed" | "meta" | "same";

/** Rodzaj linii unified diff z `changes` migawki treści. */
export function diffLineKind(line: string): DiffLine {
  if (line.startsWith("+++") || line.startsWith("---") || line.startsWith("@@")) return "meta";
  if (line.startsWith("+")) return "added";
  if (line.startsWith("-")) return "removed";
  return "same";
}

/** Wartość z opisu zmiany backendu: `null` i `[]` znaczą brak wartości. */
function readable(value: string): string {
  return value === "null" || value === "[]" ? "brak" : value;
}

/** Linia „pole: stara → nowa” rozbita na części, gdy ma taki format. */
export function splitFieldChange(line: string): { field: string; before: string; after: string } | null {
  const match = /^([^:]+): (.*) → (.*)$/s.exec(line);
  return match ? { field: match[1], before: readable(match[2]), after: readable(match[3]) } : null;
}

/** Poprzedni udany zrzut (starszy) dla zrzutu `id` z listy posortowanej od najnowszych. */
export function previousScreenshot(screenshots: Snapshot[], id: string): Snapshot | null {
  const index = screenshots.findIndex((item) => item.id === id);
  if (index < 0) return null;
  return screenshots.slice(index + 1).find((item) => item.ok) ?? null;
}

/** Nazwa hosta z adresu celu, jak `extract_host` w backendzie. */
export function hostOfUrl(url: string, protocol: Protocol): string {
  if (protocol === "http" || protocol === "https") {
    try {
      return new URL(url).hostname.replace(/^\[|\]$/g, "");
    } catch {
      return "";
    }
  }
  const cleaned = url.split("/")[0].trim();
  if (cleaned.startsWith("[") && cleaned.includes("]")) {
    return cleaned.slice(1, cleaned.indexOf("]"));
  }
  return cleaned.includes(":") && cleaned.split(":").length === 2 ? cleaned.split(":")[0] : cleaned;
}

export function isIpAddress(host: string): boolean {
  return /^\d{1,3}(\.\d{1,3}){3}$/.test(host) || host.includes(":");
}

/**
 * Dlaczego rodzaj nie pasuje do celu, albo null, gdy pasuje. Te same reguły co walidacja
 * `checks` w backendzie (docs/api.md, pole checks).
 */
export function checkUnavailable(kind: CheckKind, protocol: Protocol, url: string): string | null {
  const web = protocol === "http" || protocol === "https";
  if (kind === "ssl" && protocol !== "https") {
    return "tylko dla HTTPS";
  }
  if ((kind === "headers" || kind === "content" || kind === "screenshot") && !web) {
    return "tylko dla HTTP i HTTPS";
  }
  if (kind === "dns" || kind === "whois") {
    const host = hostOfUrl(url, protocol);
    if (host !== "" && isIpAddress(host)) {
      return "wymaga nazwy domeny, nie adresu IP";
    }
  }
  return null;
}

export function allowedChecks(protocol: Protocol, url: string): CheckKind[] {
  return CHECK_KINDS.filter((kind) => checkUnavailable(kind, protocol, url) === null);
}

/** Kontrole domyślne dla nowego celu, jak `get_default_checks` w backendzie. */
export function defaultChecks(protocol: Protocol, url: string): CheckKind[] {
  if (protocol !== "http" && protocol !== "https") return [];
  return allowedChecks(protocol, url);
}
