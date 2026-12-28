import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api/http";
import type { CheckResult } from "../api/types";
import { EMPTY_FORM } from "../lib/targetForm";
import { CheckStrip } from "./CheckStrip";
import { TargetForm } from "./TargetForm";

function renderForm(onSubmit = vi.fn().mockResolvedValue(undefined)) {
  render(
    <TargetForm initial={EMPTY_FORM} submitLabel="Dodaj cel" onSubmit={onSubmit} onCancel={vi.fn()} />,
  );
  return onSubmit;
}

describe("TargetForm", () => {
  it("nie wysyła błędnych danych i pokazuje błędy przy polach", async () => {
    const onSubmit = renderForm();
    await userEvent.click(screen.getByRole("button", { name: "Dodaj cel" }));
    expect(onSubmit).not.toHaveBeenCalled();
    expect(screen.getByText("Podaj nazwę")).toBeInTheDocument();
    expect(screen.getByLabelText("Nazwa")).toHaveAttribute("aria-invalid", "true");
  });

  it("wysyła poprawny cel", async () => {
    const onSubmit = renderForm();
    await userEvent.type(screen.getByLabelText("Nazwa"), "Portal");
    await userEvent.type(screen.getByLabelText("Adres"), "https://example.com");
    await userEvent.click(screen.getByRole("button", { name: "Dodaj cel" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ name: "Portal", url: "https://example.com", protocol: "https" }),
    );
  });

  it("podpowiada format adresu dla portu TCP", async () => {
    renderForm();
    await userEvent.selectOptions(screen.getByLabelText("Sposób sprawdzania"), "tcp");
    expect(screen.getByLabelText("Adres")).toHaveAttribute("placeholder", "example.com:443");
  });

  it("pozwala dodać cel sprawdzany pingiem", async () => {
    const onSubmit = vi.fn().mockResolvedValue(undefined);
    renderForm(onSubmit);
    expect(screen.getByRole("option", { name: "Ping (ICMP)" })).toBeEnabled();
    await userEvent.type(screen.getByLabelText("Nazwa"), "Router");
    await userEvent.selectOptions(screen.getByLabelText("Sposób sprawdzania"), "icmp");
    expect(screen.getByLabelText("Adres")).toHaveAttribute("placeholder", "example.com");
    await userEvent.type(screen.getByLabelText("Adres"), "192.168.1.32");
    await userEvent.click(screen.getByRole("button", { name: "Dodaj cel" }));
    expect(onSubmit).toHaveBeenCalledWith(
      expect.objectContaining({ url: "192.168.1.32", protocol: "icmp" }),
    );
  });

  it("pokazuje błędy serwera przy polach i ogólnie", async () => {
    const onSubmit = vi.fn().mockRejectedValue(
      new ApiError(422, "Sprawdź poprawność pól", [
        { field: "check_interval_seconds", message: "za mało" },
        { field: null, message: "cel jest błędny" },
      ]),
    );
    renderForm(onSubmit);
    await userEvent.type(screen.getByLabelText("Nazwa"), "Portal");
    await userEvent.type(screen.getByLabelText("Adres"), "https://example.com");
    await userEvent.click(screen.getByRole("button", { name: "Dodaj cel" }));
    expect(await screen.findByText("za mało")).toBeInTheDocument();
    expect(screen.getByRole("alert")).toHaveTextContent("cel jest błędny");
  });

  it("pokazuje awarię zapisu", async () => {
    renderForm(vi.fn().mockRejectedValue(new Error("Failed to fetch")));
    await userEvent.type(screen.getByLabelText("Nazwa"), "Portal");
    await userEvent.type(screen.getByLabelText("Adres"), "https://example.com");
    await userEvent.click(screen.getByRole("button", { name: "Dodaj cel" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Failed to fetch");
  });
});

describe("CheckStrip", () => {
  const result = (index: number, ok: boolean, ms: number | null): CheckResult => ({
    id: String(index),
    target_id: "a",
    checked_at: new Date(Date.UTC(2026, 10, 5, 12, 0, index)).toISOString(),
    ok,
    status_code: ok ? 200 : 500,
    response_time_ms: ms,
    error_type: ok ? null : "http_5xx",
    error_message: null,
  });

  it("opisuje pasek dla czytników ekranu", () => {
    render(
      <CheckStrip results={[result(2, false, null), result(1, true, 100)]} slots={5} label="Portal" />,
    );
    expect(
      screen.getByRole("img", { name: "Portal: 2 ostatnich sprawdzeń, nieudane: 1" }),
    ).toBeInTheDocument();
  });

  it("uzupełnia puste miejsca i rysuje od najstarszego", () => {
    const { container } = render(
      <CheckStrip results={[result(2, false, null), result(1, true, 100)]} slots={4} label="Portal" />,
    );
    const bars = [...container.querySelectorAll(".strip-bar")];
    expect(bars).toHaveLength(4);
    expect(bars[0]).toHaveClass("is-empty");
    expect(bars[2]).not.toHaveClass("is-failed");
    expect(bars[3]).toHaveClass("is-failed");
  });

  it("radzi sobie bez wyników", () => {
    render(<CheckStrip results={[]} slots={3} label="Portal" />);
    expect(screen.getByRole("img", { name: "Portal: brak sprawdzeń" })).toBeInTheDocument();
  });
});
