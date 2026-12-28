import { describe, expect, it } from "vitest";
import type { CheckResult, Incident } from "../api/types";
import { bucketResults, incidentLanes, niceMax, timeTicks } from "./chart";

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;
const START = new Date(2026, 10, 10, 12, 0).getTime();

function result(minute: number, ms: number | null, ok = true): CheckResult {
  return {
    id: `r-${minute}-${ms}`,
    target_id: "a",
    checked_at: new Date(START + minute * MINUTE).toISOString(),
    ok,
    status_code: ok ? 200 : 503,
    response_time_ms: ms,
    error_type: ok ? null : "http_5xx",
    error_message: null,
  };
}

function incident(id: string, target: string, startMin: number, endMin: number | null): Incident {
  return {
    id,
    target_id: target,
    target_name: `Cel ${target}`,
    error_type: "timeout",
    cause: null,
    started_at: new Date(START + startMin * MINUTE).toISOString(),
    resolved_at: endMin === null ? null : new Date(START + endMin * MINUTE).toISOString(),
    downtime_seconds: endMin === null ? null : (endMin - startMin) * 60,
  };
}

describe("bucketResults", () => {
  it("liczy medianę, zakres i nieudane w przedziałach", () => {
    const buckets = bucketResults(
      [result(1, 100), result(2, 300), result(3, 200), result(4, 900, false), result(16, 50), result(17, 150)],
      START,
      START + 45 * MINUTE,
      15 * MINUTE,
    );
    expect(buckets).toHaveLength(3);
    expect(buckets[0]).toMatchObject({ count: 4, failed: 1, median: 200, min: 100, max: 300 });
    expect(buckets[1]).toMatchObject({ count: 2, failed: 0, median: 100, min: 50, max: 150 });
    expect(buckets[2]).toMatchObject({ count: 0, failed: 0, median: null, min: null, max: null });
    expect(buckets[1].start).toBe(START + 15 * MINUTE);
  });

  it("pomija wyniki spoza okresu i powtórzone", () => {
    const repeated = result(5, 100);
    const buckets = bucketResults(
      [repeated, repeated, result(-1, 100), result(30, 100)],
      START,
      START + 30 * MINUTE,
      15 * MINUTE,
    );
    expect(buckets.map((bucket) => bucket.count)).toEqual([1, 0]);
  });

  it("przedział z samymi nieudanymi nie ma czasu odpowiedzi", () => {
    const [bucket] = bucketResults([result(1, null, false)], START, START + 15 * MINUTE, 15 * MINUTE);
    expect(bucket).toMatchObject({ count: 1, failed: 1, median: null });
  });
});

describe("niceMax", () => {
  it.each([
    [0, 100],
    [87, 100],
    [120, 200],
    [201, 500],
    [640, 1000],
    [1000, 1000],
  ])("%d → %d", (value, expected) => {
    expect(niceMax(value)).toBe(expected);
  });
});

describe("timeTicks", () => {
  it("dobę dzieli na pełne godziny", () => {
    const ticks = timeTicks(START - 24 * HOUR + 7 * MINUTE, START + 7 * MINUTE);
    expect(ticks.length).toBeGreaterThanOrEqual(3);
    expect(ticks.length).toBeLessThanOrEqual(7);
    for (const tick of ticks) {
      expect(new Date(tick.at).getMinutes()).toBe(0);
      expect(tick.at).toBeGreaterThanOrEqual(START - 24 * HOUR + 7 * MINUTE);
    }
  });

  it("tydzień dzieli na północe", () => {
    const ticks = timeTicks(START - 7 * 24 * HOUR, START);
    expect(ticks).toHaveLength(7);
    for (const tick of ticks) {
      expect(new Date(tick.at).getHours()).toBe(0);
    }
  });

  it("nie przekracza limitu znaczników", () => {
    expect(timeTicks(START - 30 * 24 * HOUR, START, 6).length).toBeLessThanOrEqual(7);
  });
});

describe("incidentLanes", () => {
  const start = START;
  const end = START + 100 * MINUTE;

  it("układa awarie w torach celów, najdłuższy łączny czas pierwszy", () => {
    const lanes = incidentLanes(
      [incident("1", "a", 10, 20), incident("2", "b", 0, 50), incident("3", "a", 60, 70)],
      start,
      end,
    );
    expect(lanes.map((lane) => lane.targetId)).toEqual(["b", "a"]);
    expect(lanes[1].spans).toHaveLength(2);
    expect(lanes[1].downtimeSeconds).toBe(1200);
    expect(lanes[1].spans[0]).toMatchObject({ offset: 0.1, width: 0.1, clipped: false });
  });

  it("przycina awarię zaczętą przed okresem, a trwającą ciągnie do końca", () => {
    const [early] = incidentLanes([incident("1", "a", -30, 25)], start, end);
    expect(early.spans[0]).toMatchObject({ offset: 0, width: 0.25, clipped: true });
    const [open] = incidentLanes([incident("2", "a", 90, null)], start, end);
    expect(open.spans[0].offset).toBeCloseTo(0.9);
    expect(open.spans[0].width).toBeCloseTo(0.1);
  });

  it("pomija awarie zakończone przed okresem", () => {
    expect(incidentLanes([incident("1", "a", -30, -10)], start, end)).toEqual([]);
  });
});
