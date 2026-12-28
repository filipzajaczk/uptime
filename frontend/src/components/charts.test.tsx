import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import type { CheckResult, Incident } from "../api/types";
import { RANGE_24H, RANGE_7D } from "../lib/chart";
import { inPeriod } from "../pages/Incidents";
import { IncidentTimeline } from "./IncidentTimeline";
import { RangeSwitch } from "./RangeSwitch";
import { ResponseChart } from "./ResponseChart";

const MINUTE = 60_000;
const START = new Date(2026, 10, 10, 12, 0).getTime();
const END = START + 60 * MINUTE;

function result(minute: number, ms: number | null, ok = true): CheckResult {
  return {
    id: `r-${minute}`,
    target_id: "a",
    checked_at: new Date(START + minute * MINUTE).toISOString(),
    ok,
    status_code: ok ? 200 : 503,
    response_time_ms: ms,
    error_type: ok ? null : "http_5xx",
    error_message: null,
  };
}

function incident(id: string, startMin: number, endMin: number | null): Incident {
  return {
    id,
    target_id: "a",
    target_name: "Portal",
    error_type: "timeout",
    cause: "Brak odpowiedzi",
    started_at: new Date(START + startMin * MINUTE).toISOString(),
    resolved_at: endMin === null ? null : new Date(START + endMin * MINUTE).toISOString(),
    downtime_seconds: endMin === null ? null : (endMin - startMin) * 60,
  };
}

describe("ResponseChart", () => {
  const results = [result(2, 100), result(5, 300), result(20, 200), result(21, null, false), result(50, 400)];

  function renderChart(data = results) {
    return render(
      <ResponseChart results={data} start={START} end={END} bucketMinutes={15} label="Portal, 1 godzina" />,
    );
  }

  it("opisuje wykres tekstem i rysuje linię oraz nieudane sprawdzenia", () => {
    const { container } = renderChart();
    const chart = screen.getByRole("img");
    expect(chart).toHaveAccessibleName(/Portal, 1 godzina: mediana 200 ms, najdłuższy 400 ms, nieudane sprawdzenia: 1 z 5/);
    // Przedziały 1 i 2 sąsiadują (linia), czwarty jest osobno (punkt), trzeci jest pusty.
    expect(container.querySelectorAll(".chart-line")).toHaveLength(1);
    expect(container.querySelectorAll(".chart-dot")).toHaveLength(1);
    expect(container.querySelectorAll(".chart-failed")).toHaveLength(1);
    expect(screen.getByText("nieudane sprawdzenia: 1")).toBeInTheDocument();
  });

  it("pokazuje wartości przedziału po przejściu strzałkami", () => {
    renderChart();
    const chart = screen.getByRole("img");
    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    const tip = screen.getByRole("status");
    expect(within(tip).getByText("Mediana 400 ms")).toBeInTheDocument();
    expect(within(tip).getByText("Sprawdzenia: 1, nieudane: 0")).toBeInTheDocument();

    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(within(screen.getByRole("status")).getByText("Brak sprawdzeń")).toBeInTheDocument();

    fireEvent.keyDown(chart, { key: "ArrowLeft" });
    expect(within(screen.getByRole("status")).getByText("Sprawdzenia: 2, nieudane: 1")).toBeInTheDocument();

    fireEvent.keyDown(chart, { key: "Escape" });
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("zaznacza, że skoki ponad oś są ucięte", () => {
    renderChart([result(1, 100), result(2, 100), result(3, 100), result(4, 5000)]);
    expect(screen.getByText(/skoki powyżej 500 ms ucięte, najdłuższy 5[\s ]?000 ms/)).toBeInTheDocument();
  });

  it("bez wyników pokazuje informację zamiast pustego wykresu", () => {
    renderChart([]);
    expect(screen.getByText("Brak sprawdzeń w tym okresie.")).toBeInTheDocument();
    expect(screen.queryByRole("img")).not.toBeInTheDocument();
  });
});

describe("IncidentTimeline", () => {
  it("rysuje tor celu z odcinkami i opisem każdej awarii", () => {
    const { container } = render(
      <MemoryRouter>
        <IncidentTimeline incidents={[incident("1", 6, 12), incident("2", 54, null)]} start={START} end={END} />
      </MemoryRouter>,
    );
    expect(screen.getByRole("link", { name: "Portal" })).toHaveAttribute("href", "/cele/a");
    const spans = within(screen.getByRole("list", { name: "Awarie: Portal" })).getAllByRole("listitem");
    expect(spans).toHaveLength(2);
    expect(spans[0]).toHaveStyle({ left: "10.000%", width: "10.000%" });
    expect(spans[0]).toHaveTextContent("6 min");
    expect(spans[0]).toHaveTextContent("Przekroczony czas: Brak odpowiedzi");
    expect(spans[1]).toHaveClass("is-open");
    expect(spans[1]).toHaveTextContent(/trwa .* – teraz/);
    expect(container.querySelector(".timeline-name .note")).toHaveTextContent("12 min");
  });
});

describe("inPeriod", () => {
  it("zostawia awarie trwające i zakończone po początku okresu", () => {
    const rows = [incident("stara", -60, -30), incident("na-granicy", -30, 5), incident("trwa", -500, null)];
    expect(inPeriod(rows, START).map((row) => row.id)).toEqual(["na-granicy", "trwa"]);
  });
});

describe("RangeSwitch", () => {
  it("oznacza bieżący okres i zgłasza wybór", async () => {
    const onChange = vi.fn();
    render(<RangeSwitch ranges={[RANGE_24H, RANGE_7D]} value={RANGE_24H} onChange={onChange} label="Okres" />);
    expect(screen.getByRole("button", { name: "24 godziny" })).toHaveAttribute("aria-pressed", "true");
    await userEvent.click(screen.getByRole("button", { name: "7 dni" }));
    expect(onChange).toHaveBeenCalledWith(RANGE_7D);
  });
});
