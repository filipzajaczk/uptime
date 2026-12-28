import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Certificate, Settings as SettingsData, Snapshot, Target } from "../api/types";
import { EMPTY_FORM, formFromTarget } from "../lib/targetForm";
import { Settings } from "../pages/Settings";
import { PeriodicChecks } from "./PeriodicChecks";
import { ChangeLines, ScreenshotGallery } from "./SnapshotViews";
import { TargetForm } from "./TargetForm";
import { CertificateWatch } from "./Watch";

const SETTINGS: SettingsData = {
  check_budget_per_minute: 60,
  optimizer_enabled: false,
  check_intervals: { ssl: 21_600, headers: 3600, content: 1800, dns: 3600, whois: 43_200, screenshot: 3600 },
  screenshot_diff_threshold: 5,
  cert_warning_days: 14,
  updated_at: "2026-11-05T12:00:00Z",
};

type Handler = (url: string, init?: RequestInit) => [number, unknown];

/** Atrapa fetch: odpowiedź według adresu, wszystkie wywołania w `calls`. */
function serve(handler: Handler) {
  const fetchMock = vi.fn().mockImplementation(async (url: string, init?: RequestInit) => {
    const [status, body] = handler(url, init);
    return new Response(JSON.stringify(body), { status });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

function wrap(children: ReactNode, path = "/") {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>{children}</MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => vi.unstubAllGlobals());

function snapshot(fields: Partial<Snapshot>): Snapshot {
  return {
    id: "s",
    target_id: "a",
    kind: "dns",
    captured_at: "2026-11-14T10:00:00Z",
    ok: true,
    error_type: null,
    error_message: null,
    hash: "h",
    data: null,
    changed: false,
    changes: [],
    ...fields,
  } as Snapshot;
}

describe("TargetForm: kontrole okresowe", () => {
  it("blokuje kontrole niepasujące do protokołu i wysyła wybrane", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    render(<TargetForm initial={EMPTY_FORM} submitLabel="Dodaj cel" onSubmit={onSubmit} onCancel={vi.fn()} />);
    await userEvent.type(screen.getByLabelText("Nazwa"), "Portal");
    await userEvent.type(screen.getByLabelText("Adres"), "http://example.com");
    await userEvent.selectOptions(screen.getByLabelText("Sposób sprawdzania"), "http");
    const ssl = screen.getByRole("checkbox", { name: /Certyfikat/ });
    expect(ssl).toBeDisabled();
    expect(ssl).not.toBeChecked();
    await userEvent.click(screen.getByRole("checkbox", { name: /Zrzut ekranu/ }));
    await userEvent.click(screen.getByRole("button", { name: "Dodaj cel" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ protocol: "http", checks: ["headers", "content", "dns", "whois"] }),
    );
  });

  it("zachowuje ręczny wybór przy zmianie adresu, bez rodzajów, które przestały pasować", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    const target: Target = {
      ...({} as Target),
      name: "Cel",
      url: "https://example.com",
      protocol: "https",
      check_interval_seconds: 60,
      min_interval_seconds: 15,
      max_interval_seconds: 600,
      weight: 5,
      is_active: true,
      checks: ["ssl", "dns"],
    };
    render(
      <TargetForm initial={formFromTarget(target)} submitLabel="Zapisz" onSubmit={onSubmit} onCancel={vi.fn()} />,
    );
    const url = screen.getByLabelText("Adres");
    await userEvent.clear(url);
    await userEvent.type(url, "https://10.0.0.1");
    expect(screen.getByRole("checkbox", { name: /DNS/ })).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Zapisz" }));
    expect(onSubmit).toHaveBeenCalledWith(expect.objectContaining({ checks: ["ssl"] }));
  });
});

describe("ChangeLines", () => {
  it("koloruje diff treści", () => {
    const { container } = render(
      <ChangeLines snapshot={{ kind: "content", changes: ["--- before", "+++ after", "-stara", "+nowa"] }} />,
    );
    expect(container.querySelector(".is-removed")).toHaveTextContent("-stara");
    expect(container.querySelector(".is-added")).toHaveTextContent("+nowa");
  });

  it("pokazuje pola przed i po", () => {
    render(<ChangeLines snapshot={{ kind: "dns", changes: ["NS: a.example → b.example"] }} />);
    const row = screen.getByRole("row", { name: /NS/ });
    expect(within(row).getByText("a.example")).toHaveClass("is-before");
    expect(within(row).getByText("b.example")).toHaveClass("is-after");
  });
});

describe("ScreenshotGallery", () => {
  const shot = (id: string, at: string, diff: number | null, changed = false) =>
    snapshot({
      id,
      kind: "screenshot",
      captured_at: at,
      changed,
      data: {
        width: 1280,
        height: 800,
        diff_percent: diff,
        image_url: `/api/v1/screenshots/${id}.webp`,
        diff_url: diff === null ? null : `/api/v1/screenshots/${id}/diff.webp`,
      },
    });

  it("porównuje wybrany zrzut z poprzednim: obok siebie i obraz różnicy", async () => {
    wrap(
      <ScreenshotGallery
        screenshots={[shot("c", "2026-11-14T11:00:00Z", 61.8, true), shot("b", "2026-11-14T10:00:00Z", 0.2)]}
        threshold={5}
      />,
    );
    expect(screen.getByText(/różnica 61,8 %/)).toBeInTheDocument();
    expect(screen.getByAltText(/przed zmianą/)).toHaveAttribute("src", "/api/v1/screenshots/b.webp");
    expect(screen.getByAltText(/po zmianie/)).toHaveAttribute("src", "/api/v1/screenshots/c.webp");
    await userEvent.click(screen.getByRole("button", { name: "Obraz różnicy" }));
    expect(screen.getByAltText(/Obraz różnicy/)).toHaveAttribute("src", "/api/v1/screenshots/c/diff.webp");
  });

  it("pierwszy zrzut nie ma porównania", async () => {
    wrap(<ScreenshotGallery screenshots={[shot("a", "2026-11-14T10:00:00Z", null)]} threshold={5} />);
    expect(screen.getByText(/pierwszy zrzut celu/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Obraz różnicy" })).not.toBeInTheDocument();
  });
});

describe("widoki na API", () => {
  it("brak API kontroli okresowych daje informację zamiast błędu", async () => {
    serve(() => [404, { detail: "Not Found" }]);
    wrap(<CertificateWatch />);
    expect(await screen.findByText(/po wdrożeniu API kontroli okresowych/)).toBeInTheDocument();
  });

  it("certyfikat w oknie ostrzeżenia jest wyróżniony", async () => {
    const certificate: Certificate = {
      target_id: "a",
      target_name: "Portal",
      snapshot_id: "s",
      captured_at: "2026-11-14T06:00:00Z",
      issuer: "CN=R11",
      subject: "CN=portal.example",
      not_after: "2026-11-23T00:00:00Z",
      days_left: 9,
      trusted: true,
    };
    serve((url) => (url.endsWith("/settings") ? [200, SETTINGS] : [200, [certificate]]));
    wrap(<CertificateWatch />);
    const link = await screen.findByRole("link", { name: "Portal" });
    expect(link).toHaveAttribute("href", "/cele/a?kontrola=ssl#kontrole");
    expect(link.closest("li")).toHaveClass("is-warning");
  });

  it("kontrole celu: zakładki włączonych rodzajów i rekordy DNS", async () => {
    const dns = snapshot({
      kind: "dns",
      data: {
        domain: "example.com",
        records: { A: ["192.0.2.1"], AAAA: [], CNAME: [], MX: [], NS: ["ns1.example.com"], TXT: [] },
      },
    });
    const fetchMock = serve((url) => (url.endsWith("/settings") ? [200, SETTINGS] : [200, [dns]]));
    const target = { id: "a", checks: ["ssl", "dns"] } as Target;
    wrap(<PeriodicChecks target={target} />, "/cele/a?kontrola=dns");
    expect(screen.getByRole("tab", { name: "DNS" })).toHaveAttribute("aria-selected", "true");
    expect(await screen.findByText("ns1.example.com")).toBeInTheDocument();
    expect(fetchMock.mock.calls.map((call) => call[0])).toContain(
      "/api/v1/targets/a/snapshots?kind=dns&limit=50",
    );
  });

  it("ustawienia wysyłają tylko zmienione pola", async () => {
    const fetchMock = serve((url, init) => {
      if (url === "/api/v1/settings" && init?.method === "PATCH") {
        return [200, { ...SETTINGS, check_budget_per_minute: 8, updated_at: "2026-11-14T12:00:00Z" }];
      }
      if (url === "/api/v1/settings") return [200, SETTINGS];
      return [404, { detail: "Optymalizator jeszcze nie był uruchomiony" }];
    });
    wrap(<Settings />);
    const budget = await screen.findByLabelText("Budżet sprawdzeń na minutę");
    await userEvent.clear(budget);
    await userEvent.type(budget, "8");
    await userEvent.click(screen.getByRole("button", { name: "Zapisz ustawienia" }));
    await waitFor(() => expect(screen.getByText(/^Zapisano/)).toBeInTheDocument());
    const patch = fetchMock.mock.calls.find((call) => call[1]?.method === "PATCH");
    expect(JSON.parse(patch![1].body)).toEqual({ check_budget_per_minute: 8 });
    expect(screen.getByText(/Optymalizator jeszcze nie działał/)).toBeInTheDocument();
  });

  it("pokazuje 409 optymalizatora", async () => {
    serve((url) => {
      if (url === "/api/v1/settings") return [200, SETTINGS];
      if (url === "/api/v1/optimizer/run") return [409, { detail: "Budżet za mały" }];
      return [404, { detail: "Optymalizator jeszcze nie był uruchomiony" }];
    });
    wrap(<Settings />);
    await userEvent.click(await screen.findByRole("button", { name: "Policz podgląd" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Budżet za mały");
  });
});
