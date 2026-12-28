// Dane przykładowe do pracy bez backendu (`npm run dev`). W obrazie produkcyjnym ich nie ma.
import type {
  Api,
  CheckKind,
  CheckResult,
  Incident,
  Protocol,
  ResultsQuery,
  Target,
  TargetInput,
} from "./types";
import { CHECK_KINDS } from "./types";
import type { OptimizerRun, Settings } from "./types";
import {
  defaultSettings,
  mockCertificates,
  mockChanges,
  mockOptimize,
  mockSnapshots,
} from "./mockSnapshots";

const MINUTE = 60_000;

function iso(msAgo: number): string {
  return new Date(Date.now() - msAgo).toISOString();
}

/** Domyślne kontrole okresowe dla protokołu (docs/api.md, pole checks). */
function defaultChecks(protocol: Protocol, url: string): CheckKind[] {
  if (protocol === "tcp" || protocol === "icmp") return [];
  const host = url.replace(/^https?:\/\//, "").split(/[/:]/)[0];
  const isIp = /^[\d.]+$/.test(host) || host.includes("[");
  return CHECK_KINDS.filter(
    (kind) => !(kind === "ssl" && protocol !== "https") && !(isIp && (kind === "dns" || kind === "whois")),
  );
}

function target(
  id: string,
  name: string,
  url: string,
  weight: number,
  extra: Partial<Target> = {},
): Target {
  const protocol: Protocol = url.startsWith("https") ? "https" : url.startsWith("http") ? "http" : "tcp";
  return {
    id,
    name,
    url,
    protocol,
    check_interval_seconds: 60,
    min_interval_seconds: 15,
    max_interval_seconds: 600,
    weight,
    is_active: true,
    checks: defaultChecks(protocol, url),
    next_check_at: iso(-30_000),
    last_checked_at: iso(20_000),
    status: "up",
    status_changed_at: iso(26 * 60 * MINUTE),
    created_at: iso(9 * 24 * 60 * MINUTE),
    updated_at: iso(9 * 24 * 60 * MINUTE),
    ...extra,
  };
}

let targets: Target[] = [
  target("t-pacjent", "Portal pacjenta", "https://pacjent.szpital-wojewodzki.example", 10, {
    status: "down",
    status_changed_at: iso(7 * MINUTE),
  }),
  target("t-bank", "Bankowość elektroniczna", "https://online.bank-spoldzielczy.example", 9),
  target("t-wodociagi", "Wodociągi, panel SCADA", "https://scada.wodociagi.example", 8),
  target("t-urzad", "Urząd miasta, e-usługi", "https://eurzad.miasto.example", 7),
  target("t-poczta", "Serwer poczty", "mail.miasto.example:993", 6, {
    status: "down",
    status_changed_at: iso(42 * MINUTE),
  }),
  target("t-bip", "Biuletyn informacji publicznej", "https://bip.powiat.example", 5),
  target("t-szkola", "Dziennik szkolny", "https://dziennik.zsp.example", 4),
  target("t-dns", "DNS ogólny powiatu", "ns1.powiat.example:53", 4),
  target("t-gmina", "Strona gminy", "http://www.gmina.example", 3),
  target("t-brama", "Brama sieci powiatu", "gw.powiat.example", 3, { protocol: "icmp" }),
  target("t-biblioteka", "Katalog biblioteki", "https://katalog.mbp.example", 2),
  target("t-nowy", "Serwis wolontariatu", "https://wolontariat.miasto.example", 2, {
    status: "unknown",
    status_changed_at: null,
    last_checked_at: null,
  }),
  target("t-archiwum", "Archiwum zdigitalizowane", "https://archiwum.powiat.example", 1, {
    is_active: false,
    status: "unknown",
    status_changed_at: null,
    last_checked_at: null,
  }),
];

let incidents: Incident[] = [
  {
    id: "i-1",
    target_id: "t-pacjent",
    target_name: "Portal pacjenta",
    error_type: "http_5xx",
    cause: "Service Unavailable",
    started_at: iso(7 * MINUTE),
    resolved_at: null,
    downtime_seconds: null,
  },
  {
    id: "i-2",
    target_id: "t-poczta",
    target_name: "Serwer poczty",
    error_type: "connection_refused",
    cause: "Connection refused",
    started_at: iso(42 * MINUTE),
    resolved_at: null,
    downtime_seconds: null,
  },
  {
    id: "i-3",
    target_id: "t-bank",
    target_name: "Bankowość elektroniczna",
    error_type: "timeout",
    cause: "Brak odpowiedzi w 10 s",
    started_at: iso(26 * 60 * MINUTE),
    resolved_at: iso(26 * 60 * MINUTE - 185_000),
    downtime_seconds: 185,
  },
  {
    id: "i-4",
    target_id: "t-urzad",
    target_name: "Urząd miasta, e-usługi",
    error_type: "tls",
    cause: "Certyfikat wygasł",
    started_at: iso(3 * 24 * 60 * MINUTE),
    resolved_at: iso(3 * 24 * 60 * MINUTE - 5_460_000),
    downtime_seconds: 5460,
  },
  past("i-5", "t-pacjent", "Portal pacjenta", "http_5xx", "Bad Gateway", 19 * 60, 540),
  past("i-6", "t-pacjent", "Portal pacjenta", "timeout", "Brak odpowiedzi w 10 s", 4 * 24 * 60 + 200, 2700),
  past("i-7", "t-bank", "Bankowość elektroniczna", "http_5xx", "Service Unavailable", 5 * 24 * 60 + 90, 960),
  past("i-8", "t-bip", "Biuletyn informacji publicznej", "dns", "Nie znaleziono nazwy", 2 * 24 * 60 + 400, 7800),
  past("i-9", "t-szkola", "Dziennik szkolny", "http_5xx", "Internal Server Error", 9 * 60, 420),
  past("i-10", "t-gmina", "Strona gminy", "connection_refused", "Connection refused", 6 * 24 * 60, 21_600),
  past("i-11", "t-wodociagi", "Wodociągi, panel SCADA", "timeout", "Brak odpowiedzi w 10 s", 16 * 24 * 60, 3600),
];

/** Zakończona awaria sprzed `minutesAgo` minut, trwająca `seconds` sekund. */
function past(
  id: string,
  targetId: string,
  targetName: string,
  errorType: Incident["error_type"],
  cause: string,
  minutesAgo: number,
  seconds: number,
): Incident {
  return {
    id,
    target_id: targetId,
    target_name: targetName,
    error_type: errorType,
    cause,
    started_at: iso(minutesAgo * MINUTE),
    resolved_at: iso(minutesAgo * MINUTE - seconds * 1000),
    downtime_seconds: seconds,
  };
}

function seeded(text: string, index: number): number {
  let hash = index * 7919;
  for (const char of text) {
    hash = (hash * 31 + char.charCodeAt(0)) % 9973;
  }
  return hash / 9973;
}

/**
 * Wyniki celu co jego interwał, najnowsze pierwsze. Wartości zależą od chwili sprawdzenia, a nie
 * od kolejności, więc po odświeżeniu te same sprawdzenia mają te same wyniki. Sprawdzenia
 * w czasie awarii z listy powyżej są nieudane.
 */
function results(item: Target, limit: number, query: ResultsQuery = {}): CheckResult[] {
  if (item.last_checked_at === null) {
    return [];
  }
  const step = item.check_interval_seconds * 1000;
  const newest = Math.floor((Date.now() - 20_000) / step);
  const oldest = query.since ? Math.ceil(new Date(query.since).getTime() / step) : -Infinity;
  const skip = query.skip ?? 0;
  const count = Math.max(0, Math.min(limit, newest - oldest + 1 - skip));
  const outages = incidents
    .filter((incident) => incident.target_id === item.id)
    .map((incident) => ({
      from: new Date(incident.started_at).getTime(),
      to: incident.resolved_at ? new Date(incident.resolved_at).getTime() : Infinity,
      incident,
    }));
  const base = 80 + seeded(item.id, 1) * 160;

  return Array.from({ length: count }, (_, index) => {
    const slot = newest - skip - index;
    const at = slot * step;
    const outage = outages.find((candidate) => at >= candidate.from && at <= candidate.to);
    const failed = outage !== undefined || seeded(item.id, slot) > 0.997;
    // Wolniej w godzinach pracy, do tego szum i rzadkie skoki.
    const hour = new Date(at).getHours() + new Date(at).getMinutes() / 60;
    const load = Math.max(0, Math.sin(((hour - 7) / 12) * Math.PI));
    const noise = seeded(item.name, slot);
    const spike = seeded(item.url, slot) > 0.996 ? 300 + noise * 900 : 0;
    return {
      id: `${item.id}-${slot}`,
      target_id: item.id,
      checked_at: new Date(at).toISOString(),
      ok: !failed,
      status_code: item.protocol === "tcp" || item.protocol === "icmp" ? null : failed ? 503 : 200,
      response_time_ms: failed && slot % 3 === 0 ? null : base * (1 + load * 0.8) + noise * 90 + spike,
      error_type: failed ? (outage?.incident.error_type ?? "http_5xx") : null,
      error_message: failed ? (outage?.incident.cause ?? "Service Unavailable") : null,
    };
  });
}

function uptimeOf(id: string, base: number): number {
  return Math.round((base - seeded(id, 3) * 2) * 100) / 100;
}

function find(id: string): Target {
  const item = targets.find((candidate) => candidate.id === id);
  if (!item) {
    throw new Error("Cel nie istnieje");
  }
  return item;
}

let settings: Settings = defaultSettings();
// Ostatnie zastosowane uruchomienie; null pokazuje stan „jeszcze nie uruchamiany”.
let lastRun: OptimizerRun | null = null;

function delay<T>(value: T): Promise<T> {
  return new Promise((resolve) => setTimeout(() => resolve(value), 120));
}

export const mockApi: Api = {
  getTargets: () => delay([...targets]),
  getTarget: (id) => delay(find(id)),
  createTarget: (input: TargetInput) => {
    const now = new Date().toISOString();
    const created: Target = {
      ...target(`t-${Date.now()}`, input.name, input.url, input.weight),
      ...input,
      min_interval_seconds: input.min_interval_seconds ?? 15,
      max_interval_seconds: input.max_interval_seconds ?? 600,
      checks: input.checks ?? defaultChecks(input.protocol, input.url),
      status: "unknown",
      status_changed_at: null,
      last_checked_at: null,
      next_check_at: now,
      created_at: now,
      updated_at: now,
    };
    targets = [...targets, created];
    return delay(created);
  },
  updateTarget: (id, changes) => {
    const merged = { ...find(id), ...changes };
    const updated: Target = {
      ...merged,
      min_interval_seconds: changes.min_interval_seconds ?? find(id).min_interval_seconds,
      max_interval_seconds: changes.max_interval_seconds ?? find(id).max_interval_seconds,
      // Jak w backendzie: checks: null przywraca domyślne dla nowego protokołu i adresu.
      checks:
        changes.checks ??
        (changes.checks === null ? defaultChecks(merged.protocol, merged.url) : find(id).checks),
      updated_at: new Date().toISOString(),
    };
    targets = targets.map((item) => (item.id === id ? updated : item));
    return delay(updated);
  },
  deleteTarget: (id) => {
    targets = targets.filter((item) => item.id !== id);
    incidents = incidents.filter((item) => item.target_id !== id);
    return delay(undefined);
  },
  getResults: (id, limit, query) => delay(results(find(id), limit, query)),
  getIncidents: (filter) => {
    const rows = incidents.filter(
      (item) =>
        (filter.targetId === undefined || item.target_id === filter.targetId) &&
        (filter.open !== true || item.resolved_at === null),
    );
    return delay(rows.slice(0, filter.limit ?? 100));
  },
  getUptime: (id) =>
    delay({
      target_id: id,
      uptime_24h: uptimeOf(id, 100),
      uptime_7d: uptimeOf(id, 99.9),
      uptime_30d: null,
    }),
  getSnapshots: (id, query) => {
    const rows = mockSnapshots(find(id)).filter(
      (item) =>
        (query.kind === undefined || item.kind === query.kind) &&
        (query.changed === undefined || item.changed === query.changed),
    );
    return delay(rows.slice(0, query.limit ?? 100));
  },
  getChanges: (filter) => {
    const rows = mockChanges(targets).filter(
      (item) =>
        (filter.kind === undefined || item.kind === filter.kind) &&
        (filter.targetId === undefined || item.target_id === filter.targetId),
    );
    return delay(rows.slice(0, filter.limit ?? 100));
  },
  getCertificates: (limit = 100) => delay(mockCertificates(targets).slice(0, limit)),
  getSettings: () => delay(structuredClone(settings)),
  updateSettings: (changes) => {
    const { check_intervals: intervals, ...rest } = changes;
    settings = {
      ...settings,
      ...rest,
      check_intervals: { ...settings.check_intervals, ...intervals },
      updated_at: new Date().toISOString(),
    };
    return delay(structuredClone(settings));
  },
  runOptimizer: async (apply) => {
    const run = mockOptimize(targets, settings.check_budget_per_minute, apply);
    if (apply) {
      targets = targets.map((item) => {
        const assignment = run.assignments.find((row) => row.target_id === item.id);
        return assignment ? { ...item, check_interval_seconds: assignment.interval_seconds } : item;
      });
      lastRun = run;
    }
    return delay(run);
  },
  getLastOptimizerRun: () => delay({ run: lastRun }),
};
