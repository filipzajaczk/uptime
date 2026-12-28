import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, httpApi } from "./http";

function respondWith(status: number, body?: unknown) {
  const fetchMock = vi.fn().mockImplementation(async () =>
    new Response(body === undefined ? null : JSON.stringify(body), { status }),
  );
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

afterEach(() => vi.unstubAllGlobals());

describe("httpApi", () => {
  it("pobiera cele z adresu z umowy", async () => {
    const fetchMock = respondWith(200, []);
    await httpApi.getTargets();
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/targets/?limit=1000");
  });

  it("wysyła JSON przy zapisie", async () => {
    const fetchMock = respondWith(200, {});
    await httpApi.updateTarget("a", { weight: 3 });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe("/api/v1/targets/a");
    expect(init).toMatchObject({ method: "PATCH", body: '{"weight":3}' });
    expect(init.headers).toEqual({ "Content-Type": "application/json" });
  });

  it("obsługuje 204 bez treści", async () => {
    respondWith(204);
    await expect(httpApi.deleteTarget("a")).resolves.toBeUndefined();
  });

  it("pobiera wyniki z okresem i przesunięciem", async () => {
    const fetchMock = respondWith(200, []);
    await httpApi.getResults("a", 100);
    await httpApi.getResults("a", 1000, { since: "2026-11-10T12:00:00.000Z", skip: 2000 });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/targets/a/results?limit=100");
    expect(fetchMock.mock.calls[1][0]).toBe(
      "/api/v1/targets/a/results?limit=1000&since=2026-11-10T12%3A00%3A00.000Z&skip=2000",
    );
  });

  it("buduje filtr awarii", async () => {
    const fetchMock = respondWith(200, []);
    await httpApi.getIncidents({ targetId: "a", open: true, limit: 5 });
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/incidents?target_id=a&open=true&limit=5");
  });

  it("zamienia błąd 422 na pola formularza", async () => {
    respondWith(422, {
      detail: [
        { loc: ["body", "url"], msg: "Value error, zły adres" },
        { loc: ["body"], msg: "Value error, zły cel" },
      ],
    });
    const error = await httpApi.createTarget({} as never).catch((caught) => caught);
    expect(error).toBeInstanceOf(ApiError);
    expect(error.fields).toEqual([
      { field: "url", message: "zły adres" },
      { field: null, message: "zły cel" },
    ]);
  });

  it("podaje komunikat serwera", async () => {
    respondWith(404, { detail: "Cel nie istnieje" });
    await expect(httpApi.getTarget("a")).rejects.toThrow("Cel nie istnieje");
  });

  it("nie gubi błędu bez treści JSON", async () => {
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(new Response("<html>", { status: 502 })));
    await expect(httpApi.getTargets()).rejects.toThrow("Serwer zwrócił kod 502");
  });
});

describe("zgodność ze starszym backendem", () => {
  it("cel bez stanu ma stan nieznany", async () => {
    respondWith(200, [{ id: "a" }]);
    await expect(httpApi.getTargets()).resolves.toMatchObject([
      { id: "a", status: "unknown", status_changed_at: null },
    ]);
  });
});

describe("endpointy migawek, ustawień i optymalizatora", () => {
  it("buduje adresy migawek, zmian i certyfikatów", async () => {
    const fetchMock = respondWith(200, []);
    await httpApi.getSnapshots("a", { kind: "dns", changed: true, limit: 50 });
    await httpApi.getChanges({ targetId: "a", limit: 8 });
    await httpApi.getCertificates();
    expect(fetchMock.mock.calls.map((call) => call[0])).toEqual([
      "/api/v1/targets/a/snapshots?kind=dns&changed=true&limit=50",
      "/api/v1/changes?target_id=a&limit=8",
      "/api/v1/certificates",
    ]);
  });

  it("zapisuje ustawienia i uruchamia optymalizator", async () => {
    const fetchMock = respondWith(200, {});
    await httpApi.updateSettings({ check_intervals: { dns: 900 } });
    await httpApi.runOptimizer(false);
    expect(fetchMock.mock.calls[0][0]).toBe("/api/v1/settings");
    expect(fetchMock.mock.calls[0][1]).toMatchObject({
      method: "PATCH",
      body: '{"check_intervals":{"dns":900}}',
    });
    expect(fetchMock.mock.calls[1][0]).toBe("/api/v1/optimizer/run");
    expect(fetchMock.mock.calls[1][1]).toMatchObject({ method: "POST", body: '{"apply":false}' });
  });

  it("brak trasy daje null zamiast błędu", async () => {
    respondWith(404, { detail: "Not Found" });
    await expect(httpApi.getSnapshots("a", {})).resolves.toBeNull();
    await expect(httpApi.getChanges({})).resolves.toBeNull();
    await expect(httpApi.getCertificates()).resolves.toBeNull();
    await expect(httpApi.getSettings()).resolves.toBeNull();
    await expect(httpApi.getLastOptimizerRun()).resolves.toBeNull();
  });

  it("optymalizator, który jeszcze nie działał, to nie brak trasy", async () => {
    respondWith(404, { detail: "Optymalizator jeszcze nie był uruchomiony" });
    await expect(httpApi.getLastOptimizerRun()).resolves.toEqual({ run: null });
  });

  it("409 optymalizatora przekazuje komunikat backendu", async () => {
    respondWith(409, { detail: "Budżet za mały, potrzeba co najmniej 12 sprawdzeń na minutę" });
    await expect(httpApi.runOptimizer(true)).rejects.toThrow("Budżet za mały");
  });
});

describe("endpointy awarii i uptime", () => {
  it("brak trasy oznacza brak funkcji, a nie błąd", async () => {
    respondWith(404, { detail: "Not Found" });
    await expect(httpApi.getIncidents({})).resolves.toBeNull();
    await expect(httpApi.getUptime("a")).resolves.toBeNull();
  });

  it("nieistniejący cel pozostaje błędem", async () => {
    respondWith(404, { detail: "Cel nie istnieje" });
    await expect(httpApi.getUptime("a")).rejects.toThrow("Cel nie istnieje");
  });

  it("awaria serwera pozostaje błędem", async () => {
    respondWith(500, { detail: "Internal Server Error" });
    await expect(httpApi.getIncidents({})).rejects.toBeInstanceOf(ApiError);
  });
});
