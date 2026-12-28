import type { CheckKind, Protocol, Target, TargetInput } from "../api/types";
import { allowedChecks, defaultChecks } from "./snapshots";

export const MIN_INTERVAL = 15;
export const MAX_INTERVAL = 86_400;
const DEFAULT_MIN = 15;
const DEFAULT_MAX = 600;

export interface TargetFormValues {
  name: string;
  url: string;
  protocol: Protocol;
  interval: string;
  minInterval: string;
  maxInterval: string;
  weight: number;
  isActive: boolean;
  /** Włączone kontrole okresowe (docs/api.md, pole checks). */
  checks: CheckKind[];
}

export type TargetFormErrors = Partial<Record<keyof TargetFormValues, string>>;

export const EMPTY_FORM: TargetFormValues = {
  name: "",
  url: "",
  protocol: "https",
  interval: "60",
  minInterval: "",
  maxInterval: "",
  weight: 5,
  isActive: true,
  checks: defaultChecks("https", ""),
};

export function formFromTarget(target: Target): TargetFormValues {
  return {
    name: target.name,
    url: target.url,
    protocol: target.protocol,
    interval: String(target.check_interval_seconds),
    minInterval: String(target.min_interval_seconds),
    maxInterval: String(target.max_interval_seconds),
    weight: target.weight,
    isActive: target.is_active,
    checks: target.checks,
  };
}

function sameKinds(a: CheckKind[], b: CheckKind[]): boolean {
  return a.length === b.length && a.every((kind) => b.includes(kind));
}

/** Czy lista kontroli różni się od domyślnej dla protokołu i adresu (wybrana ręcznie). */
export function customChecks(values: TargetFormValues): boolean {
  return !sameKinds(values.checks, defaultChecks(values.protocol, values.url.trim()));
}

/**
 * Kontrole po zmianie protokołu lub adresu: domyślne, gdy użytkownik ich nie zmieniał,
 * a inaczej jego wybór bez rodzajów, które przestały pasować do celu.
 */
export function checksAfterChange(
  previous: TargetFormValues,
  next: Pick<TargetFormValues, "protocol" | "url">,
  touched: boolean,
): CheckKind[] {
  const url = next.url.trim();
  if (!touched) {
    return defaultChecks(next.protocol, url);
  }
  const allowed = allowedChecks(next.protocol, url);
  return previous.checks.filter((kind) => allowed.includes(kind));
}

export const URL_HINT: Record<Protocol, string> = {
  https: "https://example.com",
  http: "http://example.com",
  tcp: "example.com:443",
  icmp: "example.com",
};

function urlError(url: string, protocol: Protocol): string | undefined {
  if (url === "") {
    return "Podaj adres";
  }
  if (url.length > 2048) {
    return "Adres może mieć najwyżej 2048 znaków";
  }
  if (protocol === "http" || protocol === "https") {
    try {
      const parsed = new URL(url);
      if (parsed.protocol === `${protocol}:` && parsed.hostname) {
        return undefined;
      }
      if ((parsed.protocol === "http:" || parsed.protocol === "https:") && parsed.hostname) {
        // Backend odrzuca adres, którego schemat nie zgadza się z protokołem (422).
        return `Adres musi zaczynać się od ${protocol}://, zgodnie z wybranym sposobem sprawdzania`;
      }
    } catch {
      // Niżej zwracamy wspólny komunikat.
    }
    return `Podaj pełny adres, np. ${URL_HINT[protocol]}`;
  }
  if (/\s/.test(url)) {
    return "Adres nie może zawierać spacji";
  }
  if (protocol === "tcp" && !/^.+:\d{1,5}$/.test(url)) {
    return `Podaj host i port, np. ${URL_HINT.tcp}`;
  }
  // Ping nie ma schematu, ścieżki ani portu; dwa i więcej dwukropków to adres IPv6.
  if (protocol === "icmp" && (url.includes("/") || url.split(":").length === 2)) {
    return `Podaj sam host lub adres IP, np. ${URL_HINT.icmp}`;
  }
  return undefined;
}

function intervalError(text: string, required: boolean): string | undefined {
  if (text === "") {
    return required ? "Podaj liczbę sekund" : undefined;
  }
  const value = Number(text);
  if (!Number.isInteger(value) || value < MIN_INTERVAL || value > MAX_INTERVAL) {
    return `Podaj liczbę sekund od ${MIN_INTERVAL} do ${MAX_INTERVAL}`;
  }
  return undefined;
}

export function validate(values: TargetFormValues): TargetFormErrors {
  const errors: TargetFormErrors = {};
  const name = values.name.trim();
  if (name === "") {
    errors.name = "Podaj nazwę";
  } else if (name.length > 255) {
    errors.name = "Nazwa może mieć najwyżej 255 znaków";
  }
  errors.url = urlError(values.url.trim(), values.protocol);
  errors.interval = intervalError(values.interval, true);
  errors.minInterval = intervalError(values.minInterval, false);
  errors.maxInterval = intervalError(values.maxInterval, false);

  if (!errors.interval && !errors.minInterval && !errors.maxInterval) {
    const interval = Number(values.interval);
    const min = values.minInterval === "" ? Math.min(DEFAULT_MIN, interval) : Number(values.minInterval);
    const max = values.maxInterval === "" ? Math.max(DEFAULT_MAX, interval) : Number(values.maxInterval);
    if (min > interval) {
      errors.minInterval = "Nie może być większe od interwału";
    }
    if (max < interval) {
      errors.maxInterval = "Nie może być mniejsze od interwału";
    }
  }
  for (const key of Object.keys(errors) as (keyof TargetFormValues)[]) {
    if (errors[key] === undefined) {
      delete errors[key];
    }
  }
  return errors;
}

function optionalNumber(text: string): number | null {
  return text === "" ? null : Number(text);
}

export function toInput(values: TargetFormValues): TargetInput {
  return {
    name: values.name.trim(),
    url: values.url.trim(),
    protocol: values.protocol,
    check_interval_seconds: Number(values.interval),
    min_interval_seconds: optionalNumber(values.minInterval),
    max_interval_seconds: optionalNumber(values.maxInterval),
    weight: values.weight,
    is_active: values.isActive,
    // Tylko rodzaje pasujące do celu, w kolejności z umowy API.
    checks: allowedChecks(values.protocol, values.url.trim()).filter((kind) =>
      values.checks.includes(kind),
    ),
  };
}

/**
 * PATCH wysyła tylko zmienione pola. Przy zmianie protokołu lub adresu dochodzi pełna lista
 * `checks`, bo backend zostawia starą, a niepasująca do nowego celu daje 422
 * (docs/api.md, pole checks).
 */
export function changedFields(target: Target, input: TargetInput): Partial<TargetInput> {
  const changes: Partial<TargetInput> = {};
  for (const key of Object.keys(input) as (keyof TargetInput)[]) {
    if (key === "checks") {
      if (!sameKinds(input.checks ?? [], target.checks)) {
        changes.checks = input.checks;
      }
    } else if (input[key] !== target[key]) {
      Object.assign(changes, { [key]: input[key] });
    }
  }
  if ("protocol" in changes || "url" in changes) {
    changes.checks = input.checks;
  }
  return changes;
}
