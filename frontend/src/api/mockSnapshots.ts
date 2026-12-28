// Przykładowe migawki kontroli okresowych do pracy bez backendu (`npm run dev`).
// Każdy cel ma historię dla włączonych rodzajów, a kilka celów ma zmiany do pokazania:
// odnowiony certyfikat, usunięty nagłówek CSP, zmienioną treść i wygląd strony, zmianę NS.
import type {
  Certificate,
  Change,
  CheckKind,
  ContentData,
  DnsData,
  HeadersData,
  OptimizerRun,
  ScreenshotData,
  SecurityHeader,
  Settings,
  Snapshot,
  SnapshotErrorType,
  SslData,
  Target,
  WhoisData,
} from "./types";

const HOUR = 3_600_000;

interface Plan {
  /** Odstęp między migawkami i ich liczba. */
  every: number;
  count: number;
}

const PLAN: Record<CheckKind, Plan> = {
  ssl: { every: 6 * HOUR, count: 16 },
  headers: { every: HOUR, count: 24 },
  content: { every: HOUR / 2, count: 24 },
  dns: { every: HOUR, count: 24 },
  whois: { every: 12 * HOUR, count: 8 },
  screenshot: { every: HOUR, count: 12 },
};

function hostOf(target: Target): string {
  return target.url.replace(/^https?:\/\//, "").split(/[/:]/)[0];
}

function registered(host: string): string {
  return host.split(".").slice(-2).join(".");
}

function day(offsetDays: number, from: number): string {
  return new Date(from + offsetDays * 24 * HOUR).toISOString().replace(/\.\d{3}Z$/, "Z");
}

// Dane rodzaju w chwili `at` (ms) dla celu. Zmiany zależą od wieku migawki, więc po każdym
// odświeżeniu wyglądają tak samo.

function sslData(target: Target, ageHours: number, now: number): SslData {
  const host = hostOf(target);
  const renewed = target.id === "t-urzad" && ageHours < 70;
  const expiresInDays: Record<string, number> = {
    "t-pacjent": 9,
    "t-bank": 61,
    "t-wodociagi": 23,
    "t-urzad": renewed ? 88 : -2,
    "t-bip": 4,
    "t-szkola": 47,
    "t-biblioteka": 132,
    "t-nowy": 75,
  };
  const days = expiresInDays[target.id] ?? 30;
  const selfSigned = target.id === "t-bip";
  return {
    issuer: selfSigned ? `CN=${host}` : "CN=R11, O=Let's Encrypt, C=US",
    subject: `CN=${host}`,
    serial: renewed ? "05f1c2d3e4a5b6978899aabbccddeeff" : `04${target.id.length}a1b2c3d4e5f6071829`,
    not_before: day(days - 90, now),
    not_after: day(days, now),
    san: [host, `www.${registered(host)}`],
    trusted: !selfSigned && days > 0,
    verify_error: selfSigned
      ? "self-signed certificate"
      : days <= 0
        ? "certificate has expired"
        : null,
  };
}

function headersData(target: Target, ageHours: number): HeadersData {
  const cspRemoved = target.id === "t-szkola" && ageHours < 5;
  const plainHttp = target.protocol === "http";
  const headers: Record<SecurityHeader, string | null> = {
    "strict-transport-security": plainHttp ? null : "max-age=31536000; includeSubDomains",
    "content-security-policy":
      cspRemoved || plainHttp || target.id === "t-bip" ? null : "default-src 'self'",
    "x-frame-options": target.id === "t-wodociagi" ? null : "SAMEORIGIN",
    "x-content-type-options": "nosniff",
    "referrer-policy": plainHttp ? null : "strict-origin-when-cross-origin",
    server: cspRemoved ? "nginx/1.18.0" : "nginx",
  };
  const missing = (Object.keys(headers) as SecurityHeader[]).filter((name) => headers[name] === null);
  return { status_code: 200, headers, missing };
}

const PAGE_TEXT: Record<string, string> = {
  "t-gmina":
    "Strona gminy. Aktualności. Sesja rady gminy 20 listopada. Harmonogram odbioru odpadów. Kontakt: urząd gminy, ul. Główna 1.",
  "t-bip":
    "Biuletyn Informacji Publicznej Starostwa Powiatowego. Ogłoszenia. Zamówienia publiczne. Oświadczenia majątkowe.",
};

function contentData(target: Target, ageHours: number): ContentData {
  let text =
    PAGE_TEXT[target.id] ??
    `${target.name}. Strona główna. Aktualności. Dostępność. Kontakt i godziny pracy.`;
  if (target.id === "t-gmina" && ageHours < 2) {
    text =
      "Strona gminy. Ta strona została przejęta. Wszystkie dane zostały zaszyfrowane. Kontakt: urząd gminy, ul. Główna 1.";
  } else if (target.id === "t-bip" && ageHours < 9) {
    text = `${text} Nowe ogłoszenie: przetarg na dostawę sprzętu komputerowego.`;
  }
  return { status_code: 200, length: text.length * 9, text, truncated: false };
}

function dnsData(target: Target, ageHours: number): DnsData {
  const domain = hostOf(target);
  const base = registered(domain);
  const movedNs = target.id === "t-bip" && ageHours < 8;
  const last = (target.id.length * 37) % 200;
  return {
    domain,
    records: {
      A: [`198.51.100.${last}`],
      AAAA: target.id === "t-bank" ? ["2001:db8::17"] : [],
      CNAME: [],
      MX: [`10 mail.${base}`],
      NS: movedNs ? ["ns1.hosting-tani.example", "ns2.hosting-tani.example"] : [`ns1.${base}`, `ns2.${base}`],
      TXT: ["v=spf1 mx -all"],
    },
  };
}

function whoisData(target: Target, ageHours: number, now: number): WhoisData {
  const domain = registered(hostOf(target));
  const movedNs = target.id === "t-bip" && ageHours < 8;
  return {
    domain,
    registrar: "NASK",
    creation_date: day(-3650 - target.id.length * 40, now).slice(0, 10) + "T00:00:00Z",
    expiration_date: day(200 + target.id.length * 11, now).slice(0, 10) + "T00:00:00Z",
    name_servers: movedNs
      ? ["ns1.hosting-tani.example", "ns2.hosting-tani.example"]
      : [`ns1.${domain}`, `ns2.${domain}`],
  };
}

// Zrzuty to rysunki SVG strony: pasek nagłówka, tytuł, bloki treści.

function svgUrl(svg: string): string {
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}

function pageSvg(title: string, accent: string, defaced: boolean): string {
  const blocks = defaced
    ? `<rect x="0" y="0" width="1280" height="800" fill="#111"/>
       <text x="640" y="360" fill="#e33" font-size="64" font-family="sans-serif" text-anchor="middle">STRONA PRZEJĘTA</text>
       <text x="640" y="440" fill="#ccc" font-size="28" font-family="sans-serif" text-anchor="middle">Wszystkie dane zostały zaszyfrowane</text>`
    : `<rect x="0" y="0" width="1280" height="800" fill="#f5f7f8"/>
       <rect x="0" y="0" width="1280" height="96" fill="${accent}"/>
       <text x="48" y="62" fill="#fff" font-size="34" font-family="sans-serif">${title}</text>
       <rect x="48" y="150" width="760" height="40" fill="#cfd8dc"/>
       <rect x="48" y="220" width="760" height="18" fill="#dde3e6"/>
       <rect x="48" y="252" width="700" height="18" fill="#dde3e6"/>
       <rect x="48" y="284" width="730" height="18" fill="#dde3e6"/>
       <rect x="860" y="150" width="372" height="260" fill="#e3e9ec"/>
       <rect x="48" y="460" width="352" height="220" fill="#e3e9ec"/>
       <rect x="440" y="460" width="352" height="220" fill="#e3e9ec"/>
       <rect x="832" y="460" width="400" height="220" fill="#e3e9ec"/>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 800" width="1280" height="800">${blocks}</svg>`;
}

function diffSvg(defaced: boolean): string {
  const marks = defaced
    ? `<rect x="0" y="0" width="1280" height="800" fill="#ff00aa" opacity="0.55"/>`
    : `<rect x="860" y="150" width="372" height="40" fill="#ff00aa"/>`;
  return `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1280 800" width="1280" height="800"><rect width="1280" height="800" fill="#222"/>${marks}</svg>`;
}

const ACCENTS = ["#1d5c87", "#2e7d5b", "#8a3b2f", "#5a4a8a", "#376b7a", "#7a5a1d"];

function screenshotData(target: Target, ageHours: number, first: boolean): ScreenshotData {
  const defaced = target.id === "t-gmina" && ageHours < 2;
  const accent = ACCENTS[target.id.length % ACCENTS.length];
  const changedNow = target.id === "t-gmina" && ageHours >= 1 && ageHours < 2;
  const diff = first ? null : changedNow ? 61.8 : Math.round((0.1 + (ageHours % 3) * 0.2) * 10) / 10;
  return {
    width: 1280,
    height: 800,
    diff_percent: diff,
    image_url: svgUrl(pageSvg(target.name, accent, defaced)),
    diff_url: first ? null : svgUrl(diffSvg(changedNow)),
  };
}

// Pola wchodzące do hasha (docs/api.md, „Hash i wykrywanie zmian”) i opis zmian jak w backendzie.

function hashed(kind: CheckKind, data: Snapshot["data"]): string {
  const value = data as unknown as Record<string, unknown>;
  const fields: Record<CheckKind, string[]> = {
    ssl: ["issuer", "subject", "serial", "not_after", "san"],
    headers: ["headers"],
    content: ["text"],
    dns: ["records"],
    whois: ["registrar", "creation_date", "expiration_date", "name_servers"],
    screenshot: ["image_url"],
  };
  return JSON.stringify(fields[kind].map((field) => value[field]));
}

function formatValue(value: unknown): string {
  if (value === null || value === undefined) return "null";
  if (Array.isArray(value)) return value.length > 0 ? value.join(", ") : "[]";
  return String(value);
}

function fieldChanges(before: Record<string, unknown>, after: Record<string, unknown>): string[] {
  const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])];
  return keys
    .filter((key) => JSON.stringify(before[key]) !== JSON.stringify(after[key]))
    .map((key) => `${key}: ${formatValue(before[key])} → ${formatValue(after[key])}`);
}

function describeChange(kind: CheckKind, before: Snapshot["data"], after: Snapshot["data"]): string[] {
  if (!before || !after) return [];
  switch (kind) {
    case "content": {
      const old = (before as ContentData).text;
      const now = (after as ContentData).text;
      return ["--- before", "+++ after", "@@ -1 +1 @@", `-${old}`, `+${now}`];
    }
    case "headers":
      return fieldChanges((before as HeadersData).headers, (after as HeadersData).headers);
    case "dns":
      return fieldChanges((before as DnsData).records, (after as DnsData).records);
    case "screenshot":
      return [`różnica obrazu: ${(after as ScreenshotData).diff_percent?.toLocaleString("pl-PL")} %`];
    case "ssl": {
      const { verify_error: _a, trusted: _b, not_before: _c, ...old } = before as SslData;
      const { verify_error: _d, trusted: _e, not_before: _f, ...now } = after as SslData;
      return fieldChanges(old, now);
    }
    case "whois": {
      const { domain: _a, ...old } = before as WhoisData;
      const { domain: _b, ...now } = after as WhoisData;
      return fieldChanges(old, now);
    }
  }
}

/** Nieudane kontrole, żeby panel miał co pokazać: [cel, rodzaj, numer migawki od najnowszej]. */
const FAILURES: [string, CheckKind, number, SnapshotErrorType, string][] = [
  ["t-pacjent", "headers", 0, "http_5xx", "Service Unavailable"],
  ["t-pacjent", "content", 0, "http_5xx", "Service Unavailable"],
  ["t-pacjent", "screenshot", 0, "http_5xx", "Service Unavailable"],
  ["t-bip", "dns", 14, "timeout", "brak odpowiedzi serwera DNS w limicie czasu"],
  ["t-szkola", "whois", 3, "rate_limited", "serwer WHOIS ogranicza liczbę zapytań"],
];

function dataFor(target: Target, kind: CheckKind, ageHours: number, now: number, first: boolean) {
  switch (kind) {
    case "ssl":
      return sslData(target, ageHours, now);
    case "headers":
      return headersData(target, ageHours);
    case "content":
      return contentData(target, ageHours);
    case "dns":
      return dnsData(target, ageHours);
    case "whois":
      return whoisData(target, ageHours, now);
    case "screenshot":
      return screenshotData(target, ageHours, first);
  }
}

/** Historia jednego rodzaju dla celu, najnowsze pierwsze. */
function history(target: Target, kind: CheckKind, now: number): Snapshot[] {
  const plan = PLAN[kind];
  // Migawki wyrównane do siatki odstępów, żeby odświeżenie nie zmieniało identyfikatorów.
  const newest = Math.floor((now - 5 * 60_000) / plan.every) * plan.every;
  const oldestFirst: Snapshot[] = [];
  let previous: Snapshot | null = null;
  for (let index = plan.count - 1; index >= 0; index -= 1) {
    const at = newest - index * plan.every;
    const ageHours = (now - at) / HOUR;
    const failure = FAILURES.find(
      ([id, failedKind, position]) => id === target.id && failedKind === kind && position === index,
    );
    const data = failure ? null : dataFor(target, kind, ageHours, now, previous === null);
    const hash = data ? hashed(kind, data) : null;
    const changed =
      kind === "screenshot"
        ? data !== null && previous !== null && ((data as ScreenshotData).diff_percent ?? 0) >= 5
        : hash !== null && previous !== null && previous.hash !== hash;
    const snapshot = {
      id: `${target.id}-${kind}-${at}`,
      target_id: target.id,
      kind,
      captured_at: new Date(at).toISOString(),
      ok: data !== null,
      error_type: failure ? failure[3] : null,
      error_message: failure ? failure[4] : null,
      hash,
      data,
      changed,
      changes: changed ? describeChange(kind, previous?.data ?? null, data) : [],
    } as Snapshot;
    oldestFirst.push(snapshot);
    if (snapshot.ok) {
      previous = snapshot;
    }
  }
  return oldestFirst.reverse();
}

export function mockSnapshots(target: Target, now = Date.now()): Snapshot[] {
  if (target.last_checked_at === null) {
    return [];
  }
  return target.checks
    .flatMap((kind) => history(target, kind, now))
    .sort((a, b) => b.captured_at.localeCompare(a.captured_at));
}

export function mockChanges(targets: Target[], now = Date.now()): Change[] {
  return targets
    .flatMap((target) =>
      mockSnapshots(target, now)
        .filter((snapshot) => snapshot.changed)
        .map((snapshot) => ({ ...snapshot, target_name: target.name }) as Change),
    )
    .sort((a, b) => b.captured_at.localeCompare(a.captured_at));
}

export function mockCertificates(targets: Target[], now = Date.now()): Certificate[] {
  const certificates: Certificate[] = [];
  for (const target of targets.filter((item) => item.is_active && item.checks.includes("ssl"))) {
    const latest = mockSnapshots(target, now).find(
      (snapshot) => snapshot.kind === "ssl" && snapshot.ok,
    );
    if (!latest || latest.kind !== "ssl" || !latest.data) continue;
    const notAfter = new Date(latest.data.not_after).getTime();
    certificates.push({
      target_id: target.id,
      target_name: target.name,
      snapshot_id: latest.id,
      captured_at: latest.captured_at,
      issuer: latest.data.issuer,
      subject: latest.data.subject,
      not_after: latest.data.not_after,
      days_left: Math.floor((notAfter - now) / (24 * HOUR)),
      trusted: latest.data.trusted,
    });
  }
  return certificates.sort((a, b) => a.not_after.localeCompare(b.not_after));
}

export function defaultSettings(): Settings {
  return {
    check_budget_per_minute: 20,
    optimizer_enabled: false,
    check_intervals: {
      ssl: 21_600,
      headers: 3600,
      content: 1800,
      dns: 3600,
      whois: 43_200,
      screenshot: 3600,
    },
    screenshot_diff_threshold: 5,
    cert_warning_days: 14,
    updated_at: new Date(Date.now() - 2 * 24 * HOUR).toISOString(),
  };
}

/**
 * Przybliżenie optymalizatora z backendu: minimum sumy waga × interwał przy budżecie
 * Σ 60 / interwał ≤ budżet. Z warunku Lagrange'a interwał = √(c / waga), stałą c dobieramy
 * bisekcją, a wynik przycinamy do widełek celu. Prawdziwy solver jest w backendzie.
 */
export function mockOptimize(targets: Target[], budget: number, apply: boolean): OptimizerRun {
  const active = targets.filter((target) => target.is_active);
  const intervalsFor = (c: number) =>
    active.map((target) =>
      Math.min(
        target.max_interval_seconds,
        Math.max(target.min_interval_seconds, Math.ceil(Math.sqrt(c / target.weight))),
      ),
    );
  const used = (intervals: number[]) => intervals.reduce((sum, interval) => sum + 60 / interval, 0);

  const longest = active.map((target) => target.max_interval_seconds);
  if (used(longest) > budget + 1e-9) {
    throw new Error(
      `Budżet za mały: nawet najdłuższe interwały wymagają ${Math.ceil(used(longest))} sprawdzeń na minutę`,
    );
  }
  let low = 0;
  let high = 1e12;
  for (let step = 0; step < 200; step += 1) {
    const middle = (low + high) / 2;
    if (used(intervalsFor(middle)) > budget) low = middle;
    else high = middle;
  }
  const intervals = intervalsFor(high);
  return {
    run_at: new Date().toISOString(),
    method: "heuristic",
    applied: apply,
    budget_per_minute: budget,
    budget_used: Math.round(used(intervals) * 100) / 100,
    objective: active.reduce((sum, target, index) => sum + target.weight * intervals[index], 0),
    assignments: active.map((target, index) => ({
      target_id: target.id,
      target_name: target.name,
      weight: target.weight,
      interval_seconds: intervals[index],
      previous_interval_seconds: target.check_interval_seconds,
    })),
  };
}
