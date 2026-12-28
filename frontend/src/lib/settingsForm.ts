import type { CheckKind, Settings, SettingsInput } from "../api/types";
import { CHECK_KINDS } from "../api/types";

// Zakresy z docs/api.md, „Ustawienia”. Interwały kontroli formularz podaje w minutach.
export const LIMITS = {
  budget: [1, 10_000],
  intervalMinutes: [5, 10_080],
  threshold: [0, 100],
  warningDays: [1, 90],
} as const;

export interface SettingsFormValues {
  budget: string;
  optimizerEnabled: boolean;
  intervals: Record<CheckKind, string>;
  threshold: string;
  warningDays: string;
}

export type SettingsFormErrors = Partial<
  Record<"budget" | "threshold" | "warningDays" | `interval-${CheckKind}`, string>
>;

export function formFromSettings(settings: Settings): SettingsFormValues {
  const intervals = {} as Record<CheckKind, string>;
  for (const kind of CHECK_KINDS) {
    intervals[kind] = String(Math.round(settings.check_intervals[kind] / 60));
  }
  return {
    budget: String(settings.check_budget_per_minute),
    optimizerEnabled: settings.optimizer_enabled,
    intervals,
    threshold: String(settings.screenshot_diff_threshold),
    warningDays: String(settings.cert_warning_days),
  };
}

function parse(text: string): number {
  return text.trim() === "" ? Number.NaN : Number(text.replace(",", "."));
}

function rangeError(
  text: string,
  [min, max]: readonly [number, number],
  integer: boolean,
): string | undefined {
  const value = parse(text);
  if (!Number.isFinite(value) || (integer && !Number.isInteger(value)) || value < min || value > max) {
    return `Podaj ${integer ? "liczbę całkowitą" : "liczbę"} od ${min.toLocaleString("pl-PL")} do ${max.toLocaleString("pl-PL")}`;
  }
  return undefined;
}

export function validateSettings(values: SettingsFormValues): SettingsFormErrors {
  const errors: SettingsFormErrors = {
    budget: rangeError(values.budget, LIMITS.budget, true),
    threshold: rangeError(values.threshold, LIMITS.threshold, false),
    warningDays: rangeError(values.warningDays, LIMITS.warningDays, true),
  };
  for (const kind of CHECK_KINDS) {
    errors[`interval-${kind}`] = rangeError(values.intervals[kind], LIMITS.intervalMinutes, true);
  }
  for (const key of Object.keys(errors) as (keyof SettingsFormErrors)[]) {
    if (errors[key] === undefined) delete errors[key];
  }
  return errors;
}

/** PATCH /settings tylko ze zmienionymi polami; `check_intervals` też tylko ze zmienionymi rodzajami. */
export function changedSettings(settings: Settings, values: SettingsFormValues): SettingsInput {
  const changes: SettingsInput = {};
  const budget = parse(values.budget);
  if (budget !== settings.check_budget_per_minute) changes.check_budget_per_minute = budget;
  if (values.optimizerEnabled !== settings.optimizer_enabled) {
    changes.optimizer_enabled = values.optimizerEnabled;
  }
  const threshold = parse(values.threshold);
  if (threshold !== settings.screenshot_diff_threshold) changes.screenshot_diff_threshold = threshold;
  const warningDays = parse(values.warningDays);
  if (warningDays !== settings.cert_warning_days) changes.cert_warning_days = warningDays;

  const intervals: Partial<Record<CheckKind, number>> = {};
  for (const kind of CHECK_KINDS) {
    const seconds = parse(values.intervals[kind]) * 60;
    // Interwał zapisany w sekundach, niebędący pełną minutą, zostaje, gdy pole się nie zmieniło.
    if (Math.round(settings.check_intervals[kind] / 60) * 60 !== seconds) {
      intervals[kind] = seconds;
    }
  }
  if (Object.keys(intervals).length > 0) changes.check_intervals = intervals;
  return changes;
}
