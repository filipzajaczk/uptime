import { describe, expect, it } from "vitest";
import type { Target } from "./types";
import { mockCertificates, mockChanges, mockOptimize, mockSnapshots } from "./mockSnapshots";

const NOW = Date.UTC(2026, 10, 14, 12, 0);

function target(id: string, fields: Partial<Target> = {}): Target {
  return {
    id,
    name: id,
    url: "https://www.gmina.example",
    protocol: "https",
    check_interval_seconds: 60,
    min_interval_seconds: 15,
    max_interval_seconds: 600,
    weight: 5,
    is_active: true,
    checks: ["ssl", "headers", "content", "dns", "whois", "screenshot"],
    next_check_at: null,
    last_checked_at: "2026-11-14T11:59:00Z",
    status: "up",
    status_changed_at: null,
    created_at: "2026-11-01T00:00:00Z",
    updated_at: "2026-11-01T00:00:00Z",
    ...fields,
  };
}

describe("przykładowe migawki", () => {
  it("są posortowane od najnowszych i tylko dla włączonych rodzajów", () => {
    const rows = mockSnapshots(target("t-x", { checks: ["dns", "headers"] }), NOW);
    expect(new Set(rows.map((row) => row.kind))).toEqual(new Set(["dns", "headers"]));
    const times = rows.map((row) => row.captured_at);
    expect([...times].sort().reverse()).toEqual(times);
  });

  it("zmiana ma opis, a nieudana migawka nie ma danych", () => {
    const rows = mockSnapshots(target("t-gmina"), NOW);
    const content = rows.find((row) => row.kind === "content" && row.changed);
    expect(content?.changes.some((line) => line.startsWith("+") && line.includes("przejęta"))).toBe(true);
    const failed = mockSnapshots(target("t-pacjent"), NOW).find((row) => !row.ok);
    expect(failed).toMatchObject({ data: null, hash: null, changed: false });
  });

  it("cel bez sprawdzeń nie ma migawek", () => {
    expect(mockSnapshots(target("t-nowy", { last_checked_at: null }), NOW)).toEqual([]);
  });

  it("zmiany wszystkich celów mają nazwę celu", () => {
    const changes = mockChanges([target("t-gmina"), target("t-bip")], NOW);
    expect(changes.length).toBeGreaterThan(0);
    expect(changes.every((change) => change.changed && change.target_name)).toBe(true);
  });

  it("certyfikaty od najbliżej wygasającego, bez wstrzymanych celów", () => {
    const certificates = mockCertificates(
      [target("t-bank"), target("t-bip"), target("t-archiwum", { is_active: false })],
      NOW,
    );
    expect(certificates.map((item) => item.target_id)).toEqual(["t-bip", "t-bank"]);
    expect(certificates[0]).toMatchObject({ days_left: 4, trusted: false });
  });
});

describe("przykładowy optymalizator", () => {
  const targets = [target("a", { weight: 5 }), target("b", { weight: 1 })];

  it("mieści się w budżecie i w widełkach, ważniejszy cel częściej", () => {
    const run = mockOptimize(targets, 5, false);
    expect(run.budget_used).toBeLessThanOrEqual(5);
    const [a, b] = run.assignments;
    expect(a.interval_seconds).toBeLessThan(b.interval_seconds);
    for (const row of run.assignments) {
      expect(row.interval_seconds).toBeGreaterThanOrEqual(15);
      expect(row.interval_seconds).toBeLessThanOrEqual(600);
      expect(row.previous_interval_seconds).toBe(60);
    }
  });

  it("zgłasza za mały budżet", () => {
    expect(() => mockOptimize(targets, 0.1, true)).toThrow(/Budżet za mały/);
  });
});
