import type { ErrorType, Incident, TargetStatus } from "../api/types";

export const STATUS_LABEL: Record<TargetStatus, string> = {
  up: "Działa",
  down: "Nie odpowiada",
  unknown: "Czeka na wynik",
};

export const ERROR_LABEL: Record<ErrorType, string> = {
  timeout: "Przekroczony czas",
  dns: "Błąd DNS",
  tls: "Błąd certyfikatu",
  connection_refused: "Połączenie odrzucone",
  http_4xx: "Błąd HTTP 4xx",
  http_5xx: "Błąd HTTP 5xx",
  other: "Inny błąd",
};

export function errorLabel(error: ErrorType | null): string {
  return error ? ERROR_LABEL[error] : "Nieznany błąd";
}

export function formatDuration(totalSeconds: number): string {
  const seconds = Math.max(0, Math.round(totalSeconds));
  const days = Math.floor(seconds / 86_400);
  const hours = Math.floor((seconds % 86_400) / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  const rest = seconds % 60;
  if (days > 0) {
    return hours > 0 ? `${days} d ${hours} h` : `${days} d`;
  }
  if (hours > 0) {
    return minutes > 0 ? `${hours} h ${minutes} min` : `${hours} h`;
  }
  if (minutes > 0) {
    return rest > 0 ? `${minutes} min ${rest} s` : `${minutes} min`;
  }
  return `${rest} s`;
}

export function secondsSince(iso: string, now: number = Date.now()): number {
  return (now - new Date(iso).getTime()) / 1000;
}

export function formatAgo(iso: string | null, now: number = Date.now()): string {
  if (iso === null) {
    return "jeszcze nie";
  }
  const seconds = secondsSince(iso, now);
  if (seconds < 5) {
    return "przed chwilą";
  }
  return `${formatDuration(seconds)} temu`;
}

/** Czas trwania awarii; trwająca liczy się do teraz. */
export function incidentDuration(incident: Incident): string {
  if (incident.resolved_at === null) {
    return `trwa ${formatDuration(secondsSince(incident.started_at))}`;
  }
  return formatDuration(incident.downtime_seconds ?? 0);
}

const DATE_TIME =new Intl.DateTimeFormat("pl-PL", {
  day: "numeric",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

export function formatDateTime(iso: string): string {
  return DATE_TIME.format(new Date(iso));
}

const DATE = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "long", year: "numeric" });

/** Sama data, np. „30 listopada 2026”; null to „brak”. */
export function formatDate(iso: string | null): string {
  return iso ? DATE.format(new Date(iso)) : "brak";
}

const DAY = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "short" });
const TIME = new Intl.DateTimeFormat("pl-PL", { hour: "2-digit", minute: "2-digit" });

/** Przedział czasu, np. „11 lis, 14:00–14:15”. Czasy w ms od epoki. */
export function formatTimeSpan(start: number, end: number): string {
  return `${DAY.format(start)}, ${TIME.format(start)}–${TIME.format(end)}`;
}

export function formatPercent(value: number | null): string {
  return value === null ? "brak danych" : `${value.toLocaleString("pl-PL")} %`;
}

export function formatResponseTime(ms: number | null): string {
  return ms === null ? "brak" : `${Math.round(ms).toLocaleString("pl-PL")} ms`;
}

export function hostOf(url: string): string {
  return url.replace(/^https?:\/\//, "").replace(/\/$/, "");
}
