// Obliczenia do wykresu czasu odpowiedzi i osi czasu awarii. Bez Reacta, żeby dało się je testować.
import type { CheckResult, Incident } from "../api/types";

const HOUR_MS = 3_600_000;
const DAY_MS = 24 * HOUR_MS;

export interface TimeRange {
  key: string;
  label: string;
  hours: number;
  /** Szerokość przedziału wykresu w minutach. */
  bucketMinutes: number;
}

export const RANGE_24H: TimeRange = { key: "24h", label: "24 godziny", hours: 24, bucketMinutes: 15 };
export const RANGE_7D: TimeRange = { key: "7d", label: "7 dni", hours: 168, bucketMinutes: 60 };
export const RANGE_30D: TimeRange = { key: "30d", label: "30 dni", hours: 720, bucketMinutes: 240 };

export interface Bucket {
  start: number;
  end: number;
  /** Liczba sprawdzeń w przedziale. */
  count: number;
  failed: number;
  /** Czasy odpowiedzi udanych sprawdzeń (ms). Null, gdy żadne nie podało czasu. */
  median: number | null;
  min: number | null;
  max: number | null;
}

function medianOf(sorted: number[]): number {
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/**
 * Dzieli okres [start, end) na równe przedziały i liczy w każdym medianę oraz zakres czasu
 * odpowiedzi udanych sprawdzeń i liczbę nieudanych. Wynik powtórzony w danych (to samo id)
 * liczy się raz.
 */
export function bucketResults(
  results: CheckResult[],
  start: number,
  end: number,
  bucketMs: number,
): Bucket[] {
  const size = Math.max(1, Math.ceil((end - start) / bucketMs));
  const times: number[][] = Array.from({ length: size }, () => []);
  const counts = new Array<number>(size).fill(0);
  const failed = new Array<number>(size).fill(0);
  const seen = new Set<string>();

  for (const result of results) {
    const at = new Date(result.checked_at).getTime();
    if (at < start || at >= end || seen.has(result.id)) {
      continue;
    }
    seen.add(result.id);
    const index = Math.floor((at - start) / bucketMs);
    counts[index] += 1;
    if (!result.ok) {
      failed[index] += 1;
    } else if (result.response_time_ms !== null) {
      times[index].push(result.response_time_ms);
    }
  }

  return times.map((values, index) => {
    values.sort((a, b) => a - b);
    const has = values.length > 0;
    return {
      start: start + index * bucketMs,
      end: Math.min(end, start + (index + 1) * bucketMs),
      count: counts[index],
      failed: failed[index],
      median: has ? medianOf(values) : null,
      min: has ? values[0] : null,
      max: has ? values[values.length - 1] : null,
    };
  });
}

/** Górna granica osi: „okrągła” liczba nie mniejsza od wartości (1, 2 lub 5 razy potęga 10). */
export function niceMax(value: number): number {
  if (!(value > 0)) {
    return 100;
  }
  const power = 10 ** Math.floor(Math.log10(value));
  const scaled = value / power;
  const step = scaled <= 1 ? 1 : scaled <= 2 ? 2 : scaled <= 5 ? 5 : 10;
  return step * power;
}

export interface Tick {
  at: number;
  label: string;
}

const HOUR_LABEL = new Intl.DateTimeFormat("pl-PL", { hour: "2-digit", minute: "2-digit" });
const DAY_LABEL = new Intl.DateTimeFormat("pl-PL", { day: "numeric", month: "short" });

/**
 * Znaczniki osi czasu na pełnych godzinach lub północach czasu lokalnego.
 * Do dwóch dób co kilka godzin, dłużej co dzień lub co kilka dni; najwyżej `maxTicks` znaczników.
 */
export function timeTicks(start: number, end: number, maxTicks = 7): Tick[] {
  const span = end - start;
  const ticks: Tick[] = [];
  if (span <= 2 * DAY_MS) {
    const stepHours = [1, 2, 3, 6, 12].find((hours) => span / (hours * HOUR_MS) <= maxTicks + 0.5) ?? 12;
    const first = new Date(start);
    first.setMinutes(0, 0, 0);
    first.setHours(Math.ceil(first.getHours() / stepHours) * stepHours);
    for (let at = first.getTime(); at <= end; at += stepHours * HOUR_MS) {
      if (at >= start) {
        ticks.push({ at, label: HOUR_LABEL.format(at) });
      }
    }
    return ticks;
  }
  const stepDays = [1, 2, 5, 7, 14].find((days) => span / (days * DAY_MS) <= maxTicks + 0.5) ?? 14;
  const day = new Date(start);
  day.setHours(0, 0, 0, 0);
  // setDate zamiast dodawania 24 h, żeby zmiana czasu nie przesunęła znaczników z północy.
  for (; day.getTime() <= end; day.setDate(day.getDate() + stepDays)) {
    if (day.getTime() >= start) {
      ticks.push({ at: day.getTime(), label: DAY_LABEL.format(day) });
    }
  }
  return ticks;
}

export interface Span {
  incident: Incident;
  /** Położenie i szerokość na osi, ułamek 0–1 okresu. */
  offset: number;
  width: number;
  /** Awaria zaczęła się przed początkiem okresu. */
  clipped: boolean;
}

export interface Lane {
  targetId: string;
  targetName: string;
  spans: Span[];
  /** Łączny czas awarii w okresie, w sekundach. */
  downtimeSeconds: number;
}

/**
 * Układa awarie na osi czasu, po jednym torze na cel. Bierze awarie, które choć częściowo
 * mieszczą się w okresie; trwająca sięga do `end`. Tory: najdłuższy łączny czas awarii pierwszy.
 */
export function incidentLanes(incidents: Incident[], start: number, end: number): Lane[] {
  const lanes = new Map<string, Lane>();
  for (const incident of incidents) {
    const from = new Date(incident.started_at).getTime();
    const to = incident.resolved_at === null ? end : new Date(incident.resolved_at).getTime();
    if (to < start || from > end) {
      continue;
    }
    const visibleFrom = Math.max(from, start);
    const visibleTo = Math.min(Math.max(to, visibleFrom), end);
    const lane = lanes.get(incident.target_id) ?? {
      targetId: incident.target_id,
      targetName: incident.target_name,
      spans: [],
      downtimeSeconds: 0,
    };
    lane.spans.push({
      incident,
      offset: (visibleFrom - start) / (end - start),
      width: (visibleTo - visibleFrom) / (end - start),
      clipped: from < start,
    });
    lane.downtimeSeconds += (visibleTo - visibleFrom) / 1000;
    lanes.set(incident.target_id, lane);
  }
  return [...lanes.values()].sort(
    (a, b) => b.downtimeSeconds - a.downtimeSeconds || a.targetName.localeCompare(b.targetName, "pl"),
  );
}
