import { describe, expect, it } from "vitest";
import type { Settings, Snapshot } from "../api/types";
import { changeSummary } from "../components/Watch";
import { changedSettings, formFromSettings, validateSettings } from "./settingsForm";
import {
  certSeverity,
  checkUnavailable,
  defaultChecks,
  diffLineKind,
  formatDaysLeft,
  hostOfUrl,
  previousScreenshot,
  splitFieldChange,
} from "./snapshots";

describe("certyfikaty", () => {
  it.each([
    [-1, "expired"],
    [0, "warning"],
    [14, "warning"],
    [15, "ok"],
  ] as const)("%d dni przy oknie 14 dni to %s", (days, expected) => {
    expect(certSeverity(days, 14)).toBe(expected);
  });

  it.each([
    [-4, "wygasł 3 dni temu"],
    [-2, "wygasł 1 dzień temu"],
    [-1, "wygasł w ciągu ostatniej doby"],
    [0, "wygasa dziś"],
    [1, "1 dzień"],
    [25, "25 dni"],
  ])("%d dni", (days, expected) => {
    expect(formatDaysLeft(days)).toBe(expected);
  });
});

describe("opis zmian", () => {
  it("rozpoznaje linie unified diff", () => {
    expect(["--- before", "+++ after", "@@ -1 +1 @@", "-stara", "+nowa", " bez zmian"].map(diffLineKind)).toEqual([
      "meta",
      "meta",
      "meta",
      "removed",
      "added",
      "same",
    ]);
  });

  it("rozbija „pole: stara → nowa” i pokazuje null jako brak", () => {
    expect(splitFieldChange("NS: a.example, b.example → c.example")).toEqual({
      field: "NS",
      before: "a.example, b.example",
      after: "c.example",
    });
    expect(splitFieldChange("content-security-policy: default-src 'self' → null")).toMatchObject({
      after: "brak",
    });
    expect(splitFieldChange("różnica obrazu: 12,4 %")).toBeNull();
  });

  it("streszcza zmianę do listy", () => {
    expect(changeSummary({ kind: "content", changes: ["--- before", "+++ after", "-a", "+b", "+c"] })).toBe(
      "linie dodane: 2, usunięte: 1",
    );
    expect(changeSummary({ kind: "dns", changes: ["NS: a → b", "MX: 10 a → 10 b"] })).toBe(
      "NS: a → b (i 1 więcej)",
    );
    expect(changeSummary({ kind: "screenshot", changes: ["różnica obrazu: 61,8 %"] })).toBe(
      "różnica obrazu: 61,8 %",
    );
  });
});

describe("previousScreenshot", () => {
  const shot = (id: string, ok = true) => ({ id, ok, kind: "screenshot" }) as Snapshot;

  it("zwraca najbliższy starszy udany zrzut", () => {
    const list = [shot("c"), shot("b", false), shot("a")];
    expect(previousScreenshot(list, "c")?.id).toBe("a");
    expect(previousScreenshot(list, "a")).toBeNull();
    expect(previousScreenshot(list, "x")).toBeNull();
  });
});

describe("kontrole pasujące do celu (jak walidacja checks w backendzie)", () => {
  it("wyciąga host z adresu", () => {
    expect(hostOfUrl("https://www.example.com:8443/a", "https")).toBe("www.example.com");
    expect(hostOfUrl("https://[2001:db8::1]/", "https")).toBe("2001:db8::1");
    expect(hostOfUrl("example.com:443", "tcp")).toBe("example.com");
    expect(hostOfUrl("[2001:db8::1]:22", "tcp")).toBe("2001:db8::1");
    expect(hostOfUrl("2001:db8::1", "icmp")).toBe("2001:db8::1");
  });

  it("ssl tylko dla HTTPS, strona tylko dla HTTP(S), DNS i WHOIS tylko dla domen", () => {
    expect(checkUnavailable("ssl", "http", "http://example.com")).toBe("tylko dla HTTPS");
    expect(checkUnavailable("content", "tcp", "example.com:80")).toBe("tylko dla HTTP i HTTPS");
    expect(checkUnavailable("dns", "https", "https://192.168.1.32")).toMatch(/nazwy domeny/);
    expect(checkUnavailable("whois", "tcp", "example.com:22")).toBeNull();
    expect(checkUnavailable("ssl", "https", "https://example.com")).toBeNull();
  });

  it("domyślne kontrole jak get_default_checks", () => {
    expect(defaultChecks("https", "https://example.com")).toEqual([
      "ssl",
      "headers",
      "content",
      "dns",
      "whois",
      "screenshot",
    ]);
    expect(defaultChecks("http", "http://10.0.0.1")).toEqual(["headers", "content", "screenshot"]);
    expect(defaultChecks("tcp", "example.com:22")).toEqual([]);
    expect(defaultChecks("icmp", "example.com")).toEqual([]);
  });
});

describe("formularz ustawień", () => {
  const settings: Settings = {
    check_budget_per_minute: 60,
    optimizer_enabled: false,
    check_intervals: { ssl: 21_600, headers: 3600, content: 1800, dns: 3600, whois: 43_200, screenshot: 3600 },
    screenshot_diff_threshold: 5,
    cert_warning_days: 14,
    updated_at: "2026-11-05T12:00:00Z",
  };

  it("pokazuje interwały w minutach i bez zmian nic nie wysyła", () => {
    const values = formFromSettings(settings);
    expect(values.intervals.ssl).toBe("360");
    expect(changedSettings(settings, values)).toEqual({});
  });

  it("wysyła tylko zmienione pola, interwały w sekundach", () => {
    const values = formFromSettings(settings);
    const changed = changedSettings(settings, {
      ...values,
      budget: "8",
      optimizerEnabled: true,
      threshold: "2,5",
      intervals: { ...values.intervals, dns: "15" },
    });
    expect(changed).toEqual({
      check_budget_per_minute: 8,
      optimizer_enabled: true,
      screenshot_diff_threshold: 2.5,
      check_intervals: { dns: 900 },
    });
  });

  it("sprawdza zakresy z umowy API", () => {
    const values = formFromSettings(settings);
    expect(validateSettings(values)).toEqual({});
    const errors = validateSettings({
      ...values,
      budget: "0",
      warningDays: "91",
      threshold: "",
      intervals: { ...values.intervals, ssl: "4", whois: "10081" },
    });
    expect(Object.keys(errors).sort()).toEqual([
      "budget",
      "interval-ssl",
      "interval-whois",
      "threshold",
      "warningDays",
    ]);
  });
});
