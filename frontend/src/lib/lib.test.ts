import { describe, expect, it } from "vitest";
import type { CheckKind, Target } from "../api/types";
import { formatAgo, formatDuration, formatPercent, hostOf } from "./format";
import { headline, sortForMap, tileSize } from "./summary";
import {
  EMPTY_FORM,
  changedFields,
  checksAfterChange,
  formFromTarget,
  toInput,
  validate,
} from "./targetForm";

function target(fields: Partial<Target> = {}): Target {
  return {
    id: "a",
    name: "Cel",
    url: "https://example.com",
    protocol: "https",
    check_interval_seconds: 60,
    min_interval_seconds: 15,
    max_interval_seconds: 600,
    weight: 5,
    is_active: true,
    checks: [],
    next_check_at: null,
    last_checked_at: null,
    status: "up",
    status_changed_at: null,
    created_at: "2026-11-05T12:00:00Z",
    updated_at: "2026-11-05T12:00:00Z",
    ...fields,
  };
}

describe("formatDuration", () => {
  it.each([
    [0, "0 s"],
    [59, "59 s"],
    [60, "1 min"],
    [185, "3 min 5 s"],
    [3600, "1 h"],
    [5460, "1 h 31 min"],
    [86_400, "1 d"],
    [90_000, "1 d 1 h"],
  ])("%d s", (seconds, expected) => {
    expect(formatDuration(seconds)).toBe(expected);
  });
});

describe("formatowanie", () => {
  it("opisuje czas względny", () => {
    const now = Date.parse("2026-11-05T12:01:00Z");
    expect(formatAgo(null, now)).toBe("jeszcze nie");
    expect(formatAgo("2026-11-05T12:00:58Z", now)).toBe("przed chwilą");
    expect(formatAgo("2026-11-05T12:00:00Z", now)).toBe("1 min temu");
  });

  it("pokazuje brak danych zamiast zera", () => {
    expect(formatPercent(null)).toBe("brak danych");
    expect(formatPercent(99.5)).toBe("99,5 %");
  });

  it("skraca adres do hosta", () => {
    expect(hostOf("https://example.com/")).toBe("example.com");
    expect(hostOf("example.com:22")).toBe("example.com:22");
  });
});

describe("mapa celów", () => {
  it("stawia awarie na początku, potem brak wyniku, w grupie od największej wagi", () => {
    const sorted = sortForMap([
      target({ id: "up-ciezki", weight: 10 }),
      target({ id: "down-lekki", weight: 1, status: "down" }),
      target({ id: "nowy", weight: 2, status: "unknown" }),
      target({ id: "down-ciezki", weight: 9, status: "down" }),
      target({ id: "wstrzymany", is_active: false, status: "down" }),
    ]);
    expect(sorted.map((item) => item.id)).toEqual([
      "down-ciezki",
      "down-lekki",
      "nowy",
      "up-ciezki",
    ]);
  });

  it("wielkość kafelka rośnie z wagą", () => {
    expect([1, 3, 4, 7, 8, 10].map(tileSize)).toEqual([
      "small",
      "small",
      "medium",
      "medium",
      "large",
      "large",
    ]);
  });

  it.each([
    [[], "Nie monitorujesz jeszcze żadnego celu"],
    [[target({ is_active: false })], "Nie monitorujesz jeszcze żadnego celu"],
    [[target(), target()], "Wszystkie cele odpowiadają"],
    [[target({ status: "unknown" })], "Czekam na pierwsze wyniki"],
    [[target(), target({ status: "unknown" })], "Sprawdzone cele odpowiadają"],
    [[target({ status: "down" })], "1 z 1 celu nie odpowiada"],
    [[target({ status: "down" }), target()], "1 z 2 celów nie odpowiada"],
  ])("nagłówek %#", (targets, expected) => {
    expect(headline(targets as Target[])).toBe(expected);
  });
});

describe("formularz celu", () => {
  const valid = { ...EMPTY_FORM, name: "Cel", url: "https://example.com" };

  it("przyjmuje poprawne dane", () => {
    expect(validate(valid)).toEqual({});
  });

  it.each([
    [{ name: "   " }, "name"],
    [{ url: "" }, "url"],
    [{ url: "example.com" }, "url"],
    [{ url: "http://" }, "url"],
    [{ protocol: "tcp", url: "example.com" }, "url"],
    [{ protocol: "tcp", url: "example.com :22" }, "url"],
    [{ protocol: "icmp", url: "https://example.com" }, "url"],
    [{ protocol: "icmp", url: "example.com:80" }, "url"],
    [{ protocol: "icmp", url: "example.com/strona" }, "url"],
    [{ interval: "10" }, "interval"],
    [{ interval: "86401" }, "interval"],
    [{ interval: "1.5" }, "interval"],
    [{ interval: "" }, "interval"],
    [{ minInterval: "120" }, "minInterval"],
    [{ maxInterval: "30" }, "maxInterval"],
    [{ minInterval: "5" }, "minInterval"],
  ])("odrzuca %j", (changes, field) => {
    expect(validate({ ...valid, ...(changes as object) })).toHaveProperty(field);
  });

  it.each(["example.com", "192.168.1.32", "2001:db8::1"])("przyjmuje adres pingu %s", (url) => {
    expect(validate({ ...valid, protocol: "icmp", url })).toEqual({});
  });

  it("nie wymaga widełek przy długim interwale", () => {
    expect(validate({ ...valid, interval: "3600" })).toEqual({});
  });

  it("wymaga schematu adresu zgodnego z protokołem", () => {
    expect(validate({ ...valid, protocol: "https", url: "http://example.com" }).url).toMatch(/https:\/\//);
    expect(validate({ ...valid, protocol: "http", url: "https://example.com" }).url).toMatch(/http:\/\//);
    expect(validate({ ...valid, protocol: "http", url: "http://example.com" }).url).toBeUndefined();
  });

  it("wysyła puste widełki jako null i przycina tekst", () => {
    const input = toInput({ ...valid, name: "  Cel  ", minInterval: "", maxInterval: "120" });
    expect(input).toMatchObject({
      name: "Cel",
      min_interval_seconds: null,
      max_interval_seconds: 120,
      check_interval_seconds: 60,
    });
  });

  it("wysyła w PATCH tylko zmienione pola", () => {
    const item = target();
    const unchanged = toInput(formFromTarget(item));
    expect(changedFields(item, unchanged)).toEqual({});
    expect(changedFields(item, { ...unchanged, weight: 9 })).toEqual({ weight: 9 });
  });

  it("przy zmianie protokołu lub adresu wysyła kontrole pasujące do nowego celu", () => {
    const item = target({ checks: ["ssl", "headers", "content", "dns", "whois", "screenshot"] });
    const values = formFromTarget(item);
    // Dla pingu z nazwą domeny backend dopuszcza tylko DNS i WHOIS.
    expect(changedFields(item, toInput({ ...values, protocol: "icmp", url: "example.com" }))).toEqual({
      protocol: "icmp",
      url: "example.com",
      checks: ["dns", "whois"],
    });
    expect(changedFields(item, toInput({ ...values, url: "https://192.168.1.32" }))).toEqual({
      url: "https://192.168.1.32",
      checks: ["ssl", "headers", "content", "screenshot"],
    });
  });

  it("wysyła kontrole tylko po zmianie listy, bez względu na kolejność", () => {
    const item = target({ checks: ["headers", "ssl"] });
    const values = formFromTarget(item);
    expect(changedFields(item, toInput({ ...values, checks: ["ssl", "headers"] }))).toEqual({});
    expect(changedFields(item, toInput({ ...values, checks: ["ssl"] }))).toEqual({ checks: ["ssl"] });
  });

  it("nowy cel HTTPS ma wszystkie kontrole, a do API idą tylko pasujące", () => {
    expect(EMPTY_FORM.checks).toEqual(["ssl", "headers", "content", "dns", "whois", "screenshot"]);
    expect(toInput({ ...valid, protocol: "tcp", url: "10.0.0.1:443" }).checks).toEqual([]);
    expect(toInput({ ...valid, protocol: "http", url: "http://example.com" }).checks).toEqual([
      "headers",
      "content",
      "dns",
      "whois",
      "screenshot",
    ]);
  });
});

describe("checksAfterChange", () => {
  const all = formFromTarget(target({ checks: ["ssl", "headers", "content", "dns", "whois", "screenshot"] }));

  it("bez ręcznego wyboru idzie za domyślnymi dla protokołu", () => {
    expect(checksAfterChange(all, { protocol: "http", url: "http://example.com" }, false)).toEqual([
      "headers",
      "content",
      "dns",
      "whois",
      "screenshot",
    ]);
    expect(checksAfterChange(all, { protocol: "tcp", url: "example.com:22" }, false)).toEqual([]);
  });

  it("ręczny wybór zostaje bez rodzajów, które przestały pasować", () => {
    const chosen = { ...all, checks: ["ssl", "dns"] as CheckKind[] };
    expect(checksAfterChange(chosen, { protocol: "https", url: "https://10.0.0.1" }, true)).toEqual([
      "ssl",
    ]);
    expect(checksAfterChange(chosen, { protocol: "tcp", url: "example.com:22" }, true)).toEqual(["dns"]);
  });
});
