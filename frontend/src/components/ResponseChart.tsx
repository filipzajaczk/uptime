import { useId, useLayoutEffect, useMemo, useState } from "react";
import type { KeyboardEvent, PointerEvent } from "react";
import type { CheckResult } from "../api/types";
import { bucketResults, niceMax, timeTicks } from "../lib/chart";
import type { Bucket } from "../lib/chart";
import { formatResponseTime, formatTimeSpan } from "../lib/format";

interface Props {
  results: CheckResult[];
  /** Okres wykresu w ms od epoki. */
  start: number;
  end: number;
  bucketMinutes: number;
  label: string;
}

const HEIGHT = 230;
const MARGIN = { top: 12, right: 10, bottom: 46, left: 52 };
// Pas nieudanych sprawdzeń pod wykresem, nad opisem osi czasu.
const RUG_OFFSET = 8;
const RUG_HEIGHT = 8;
const FALLBACK_WIDTH = 720;

/** Szerokość kontenera wykresu. Element przez stan, bo pusty wykres go nie renderuje. */
function useWidth() {
  const [element, setElement] = useState<HTMLDivElement | null>(null);
  const [width, setWidth] = useState(FALLBACK_WIDTH);
  useLayoutEffect(() => {
    if (!element || typeof ResizeObserver === "undefined") {
      return;
    }
    if (element.clientWidth > 0) {
      setWidth(element.clientWidth);
    }
    const observer = new ResizeObserver(([entry]) => {
      if (entry.contentRect.width > 0) {
        setWidth(entry.contentRect.width);
      }
    });
    observer.observe(element);
    return () => observer.disconnect();
  }, [element]);
  return [setElement, width] as const;
}

/** Ciągi sąsiednich przedziałów z danymi. Przerwa w danych przerywa linię. */
function runsOf(buckets: Bucket[]): number[][] {
  const runs: number[][] = [];
  let current: number[] = [];
  buckets.forEach((bucket, index) => {
    if (bucket.median === null) {
      if (current.length > 0) {
        runs.push(current);
        current = [];
      }
    } else {
      current.push(index);
    }
  });
  if (current.length > 0) {
    runs.push(current);
  }
  return runs;
}

function percentile(values: number[], share: number): number {
  const sorted = [...values].sort((a, b) => a - b);
  return sorted[Math.min(sorted.length - 1, Math.floor(share * sorted.length))];
}

/**
 * Czas odpowiedzi w czasie: linia to mediana w przedziale, pasmo to zakres od najkrótszego do
 * najdłuższego, znaczniki pod wykresem to przedziały z nieudanymi sprawdzeniami.
 */
export function ResponseChart({ results, start: since, end, bucketMinutes, label }: Props) {
  // Przedziały zaczynają się na pełnych kwadransach lub godzinach, nie w dowolnej minucie.
  const start = Math.floor(since / (bucketMinutes * 60_000)) * bucketMinutes * 60_000;
  const [ref, width] = useWidth();
  const [active, setActive] = useState<number | null>(null);
  const clipId = useId();
  const buckets = useMemo(
    () => bucketResults(results, start, end, bucketMinutes * 60_000),
    [results, start, end, bucketMinutes],
  );

  const total = buckets.reduce((sum, bucket) => sum + bucket.count, 0);
  if (total === 0) {
    return <p className="empty">Brak sprawdzeń w tym okresie.</p>;
  }

  const medians = buckets.flatMap((bucket) => (bucket.median === null ? [] : [bucket.median]));
  const maxima = buckets.flatMap((bucket) => (bucket.max === null ? [] : [bucket.max]));
  const failedTotal = buckets.reduce((sum, bucket) => sum + bucket.failed, 0);
  const slowest = maxima.length > 0 ? Math.max(...maxima) : null;
  // Skoki nie mogą spłaszczyć linii mediany: oś sięga najwyżej 2,5 raza ponad najwyższą medianę,
  // a wyższe wartości pasma są ucięte (pełne liczby są w podpowiedzi i w opisie pod wykresem).
  const yMax = niceMax(
    medians.length > 0 && slowest !== null ? Math.min(slowest, Math.max(...medians) * 2.5) : 100,
  );
  const clipped = slowest !== null && slowest > yMax;

  const plotWidth = Math.max(80, width - MARGIN.left - MARGIN.right);
  const plotHeight = HEIGHT - MARGIN.top - MARGIN.bottom;
  const bottom = MARGIN.top + plotHeight;
  const slot = plotWidth / buckets.length;
  const xOf = (index: number) => MARGIN.left + (index + 0.5) * slot;
  const xOfTime = (at: number) => MARGIN.left + ((at - start) / (end - start)) * plotWidth;
  const yOf = (value: number) => MARGIN.top + plotHeight * (1 - Math.min(value, yMax) / yMax);

  const runs = runsOf(buckets);
  const yTicks = [0, yMax / 2, yMax];
  const xTicks = timeTicks(start, end, width < 520 ? 4 : 7);
  const current = active === null ? null : buckets[active];

  function pick(event: PointerEvent<SVGSVGElement>) {
    const box = event.currentTarget.getBoundingClientRect();
    const x = event.clientX - box.left - MARGIN.left;
    setActive(Math.max(0, Math.min(buckets.length - 1, Math.floor(x / slot))));
  }

  function onKeyDown(event: KeyboardEvent<SVGSVGElement>) {
    if (event.key === "ArrowLeft" || event.key === "ArrowRight") {
      event.preventDefault();
      const step = event.key === "ArrowLeft" ? -1 : 1;
      setActive((index) =>
        Math.max(0, Math.min(buckets.length - 1, (index ?? buckets.length - (step > 0 ? 1 : 0)) + step)),
      );
    } else if (event.key === "Escape") {
      setActive(null);
    }
  }

  const summary =
    `${label}: mediana ${formatResponseTime(medians.length > 0 ? percentile(medians, 0.5) : null)}, ` +
    `najdłuższy ${formatResponseTime(slowest)}, nieudane sprawdzenia: ${failedTotal} z ${total}. ` +
    "Strzałki w lewo i w prawo pokazują kolejne przedziały.";

  return (
    <figure className="chart">
      <div className="chart-plot" ref={ref}>
        <svg
          width={width}
          height={HEIGHT}
          role="img"
          aria-label={summary}
          tabIndex={0}
          onPointerMove={pick}
          onPointerDown={pick}
          onPointerLeave={() => setActive(null)}
          onBlur={() => setActive(null)}
          onKeyDown={onKeyDown}
        >
          <defs>
            <clipPath id={clipId}>
              <rect x={MARGIN.left} y={MARGIN.top} width={plotWidth} height={plotHeight} />
            </clipPath>
          </defs>

          {yTicks.map((value) => (
            <g key={value}>
              <line className="chart-grid" x1={MARGIN.left} x2={MARGIN.left + plotWidth} y1={yOf(value)} y2={yOf(value)} />
              <text className="chart-label" x={MARGIN.left - 8} y={yOf(value)} dy="0.32em" textAnchor="end">
                {value === 0 ? "0" : formatResponseTime(value)}
              </text>
            </g>
          ))}
          {xTicks.map((tick) => (
            <g key={tick.at}>
              <line className="chart-tick" x1={xOfTime(tick.at)} x2={xOfTime(tick.at)} y1={bottom} y2={bottom + 4} />
              <text className="chart-label" x={xOfTime(tick.at)} y={HEIGHT - 6} textAnchor="middle">
                {tick.label}
              </text>
            </g>
          ))}

          <g clipPath={`url(#${clipId})`}>
            {runs.map((run) => {
              const upper = run.map((index) => `${xOf(index)},${yOf(buckets[index].max ?? 0)}`);
              const lower = [...run].reverse().map((index) => `${xOf(index)},${yOf(buckets[index].min ?? 0)}`);
              return <polygon key={`band-${run[0]}`} className="chart-band" points={[...upper, ...lower].join(" ")} />;
            })}
          </g>
          {runs.map((run) =>
            run.length === 1 ? (
              <circle key={`dot-${run[0]}`} className="chart-dot" cx={xOf(run[0])} cy={yOf(buckets[run[0]].median ?? 0)} r={2} />
            ) : (
              <polyline
                key={`line-${run[0]}`}
                className="chart-line"
                points={run.map((index) => `${xOf(index)},${yOf(buckets[index].median ?? 0)}`).join(" ")}
              />
            ),
          )}

          {buckets.map((bucket, index) =>
            bucket.failed > 0 ? (
              <rect
                key={bucket.start}
                className="chart-failed"
                x={MARGIN.left + index * slot}
                y={bottom + RUG_OFFSET}
                width={Math.max(2, slot - 1)}
                height={RUG_HEIGHT}
              />
            ) : null,
          )}

          {current && active !== null && (
            <g aria-hidden="true">
              <line className="chart-cursor" x1={xOf(active)} x2={xOf(active)} y1={MARGIN.top} y2={bottom + RUG_OFFSET + RUG_HEIGHT} />
              {current.median !== null && (
                <circle className="chart-cursor-dot" cx={xOf(active)} cy={yOf(current.median)} r={4} />
              )}
            </g>
          )}
        </svg>

        {current && active !== null && (
          <div
            className={`chart-tip ${xOf(active) > width / 2 ? "is-left" : ""}`}
            style={{ left: xOf(active) }}
            role="status"
          >
            <strong>{formatTimeSpan(current.start, current.end)}</strong>
            {current.count === 0 ? (
              <span>Brak sprawdzeń</span>
            ) : (
              <>
                {current.median !== null && (
                  <>
                    <span>Mediana {formatResponseTime(current.median)}</span>
                    <span>
                      Zakres {formatResponseTime(current.min)} – {formatResponseTime(current.max)}
                    </span>
                  </>
                )}
                <span className={current.failed > 0 ? "is-failed" : undefined}>
                  Sprawdzenia: {current.count}, nieudane: {current.failed}
                </span>
              </>
            )}
          </div>
        )}
      </div>

      <figcaption className="chart-legend">
        <span>
          <i className="key is-line" aria-hidden="true" />
          mediana czasu odpowiedzi
        </span>
        <span>
          <i className="key is-band" aria-hidden="true" />
          zakres w przedziale {bucketMinutes < 60 ? `${bucketMinutes} min` : `${bucketMinutes / 60} h`}
        </span>
        <span>
          <i className="key is-failed" aria-hidden="true" />
          nieudane sprawdzenia: {failedTotal}
        </span>
        {clipped && <span>skoki powyżej {formatResponseTime(yMax)} ucięte, najdłuższy {formatResponseTime(slowest)}</span>}
      </figcaption>
    </figure>
  );
}
