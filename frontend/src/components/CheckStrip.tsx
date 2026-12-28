import type { CheckResult } from "../api/types";
import { formatDateTime, formatResponseTime } from "../lib/format";

interface Props {
  results: CheckResult[];
  slots: number;
  label: string;
}

const MIN_HEIGHT = 18;

/** Ostatnie sprawdzenia, od najstarszego. Wysokość słupka to czas odpowiedzi, porażka ma pełną. */
export function CheckStrip({ results, slots, label }: Props) {
  const ordered = [...results].slice(0, slots).reverse();
  const slowest = Math.max(1, ...ordered.map((result) => result.response_time_ms ?? 0));
  const empty = Math.max(0, slots - ordered.length);
  const failed = ordered.filter((result) => !result.ok).length;
  const summary =
    ordered.length === 0
      ? `${label}: brak sprawdzeń`
      : `${label}: ${ordered.length} ostatnich sprawdzeń, nieudane: ${failed}`;

  return (
    <div className="strip" role="img" aria-label={summary}>
      {Array.from({ length: empty }, (_, index) => (
        <span key={`empty-${index}`} className="strip-bar is-empty" />
      ))}
      {ordered.map((result) => {
        const height = result.ok
          ? MIN_HEIGHT + ((result.response_time_ms ?? 0) / slowest) * (100 - MIN_HEIGHT)
          : 100;
        return (
          <span
            key={result.id}
            className={result.ok ? "strip-bar" : "strip-bar is-failed"}
            style={{ height: `${height}%` }}
            title={`${formatDateTime(result.checked_at)}, ${
              result.ok ? formatResponseTime(result.response_time_ms) : "nieudane"
            }`}
          />
        );
      })}
    </div>
  );
}
