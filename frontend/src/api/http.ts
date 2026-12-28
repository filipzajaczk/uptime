import type {
  Api,
  Certificate,
  Change,
  ChangesFilter,
  CheckResult,
  Incident,
  IncidentFilter,
  OptimizerRun,
  Settings,
  SettingsInput,
  Snapshot,
  Target,
  TargetInput,
  Uptime,
} from "./types";

const BASE = "/api/v1";
// FastAPI zwraca ten tekst, gdy trasa nie istnieje. Inny 404 to brak rekordu.
const NO_ROUTE = "Not Found";

export interface FieldError {
  field: string | null;
  message: string;
}

export class ApiError extends Error {
  readonly status: number;
  readonly fields: FieldError[];

  constructor(status: number, message: string, fields: FieldError[] = []) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.fields = fields;
  }
}

interface ValidationIssue {
  loc?: (string | number)[];
  msg?: string;
}

function toFieldErrors(detail: ValidationIssue[]): FieldError[] {
  return detail.map((issue) => {
    const path = (issue.loc ?? []).filter((part) => part !== "body");
    return {
      field: path.length > 0 ? String(path[path.length - 1]) : null,
      message: (issue.msg ?? "Niepoprawna wartość").replace(/^Value error, /, ""),
    };
  });
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${BASE}${path}`, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });
  if (response.ok) {
    return (response.status === 204 ? undefined : await response.json()) as T;
  }
  const body = await response.json().catch(() => null);
  const detail = body?.detail;
  if (Array.isArray(detail)) {
    throw new ApiError(response.status, "Sprawdź poprawność pól", toFieldErrors(detail));
  }
  throw new ApiError(
    response.status,
    typeof detail === "string" ? detail : `Serwer zwrócił kod ${response.status}`,
  );
}

async function orMissingRoute<T>(call: Promise<T>): Promise<T | null> {
  try {
    return await call;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404 && error.message === NO_ROUTE) {
      return null;
    }
    throw error;
  }
}

function query(params: Record<string, string | number | boolean | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined) {
      search.set(key, String(value));
    }
  }
  const text = search.toString();
  return text ? `?${text}` : "";
}

/** Starszy backend nie podaje stanu celu, a panel ma działać także z nim. */
function withStatus(target: Target): Target {
  return { ...target, status: target.status ?? "unknown", status_changed_at: target.status_changed_at ?? null };
}

export const httpApi: Api = {
  getTargets: async () => (await request<Target[]>("/targets/?limit=1000")).map(withStatus),
  getTarget: async (id) => withStatus(await request<Target>(`/targets/${id}`)),
  createTarget: (input: TargetInput) =>
    request<Target>("/targets/", { method: "POST", body: JSON.stringify(input) }),
  updateTarget: (id, changes) =>
    request<Target>(`/targets/${id}`, { method: "PATCH", body: JSON.stringify(changes) }),
  deleteTarget: (id) => request<void>(`/targets/${id}`, { method: "DELETE" }),
  getResults: (id, limit, options = {}) =>
    request<CheckResult[]>(
      `/targets/${id}/results${query({ limit, since: options.since, skip: options.skip })}`,
    ),
  getIncidents: (filter: IncidentFilter) =>
    orMissingRoute(
      request<Incident[]>(
        `/incidents${query({
          target_id: filter.targetId,
          open: filter.open,
          limit: filter.limit,
        })}`,
      ),
    ),
  getUptime: (id) => orMissingRoute(request<Uptime>(`/targets/${id}/uptime`)),
  getSnapshots: (id, options) =>
    orMissingRoute(
      request<Snapshot[]>(
        `/targets/${id}/snapshots${query({
          kind: options.kind,
          changed: options.changed,
          limit: options.limit,
        })}`,
      ),
    ),
  getChanges: (filter: ChangesFilter) =>
    orMissingRoute(
      request<Change[]>(
        `/changes${query({ kind: filter.kind, target_id: filter.targetId, limit: filter.limit })}`,
      ),
    ),
  getCertificates: (limit) => orMissingRoute(request<Certificate[]>(`/certificates${query({ limit })}`)),
  getSettings: () => orMissingRoute(request<Settings>("/settings")),
  updateSettings: (changes: SettingsInput) =>
    request<Settings>("/settings", { method: "PATCH", body: JSON.stringify(changes) }),
  runOptimizer: (apply) =>
    request<OptimizerRun>("/optimizer/run", { method: "POST", body: JSON.stringify({ apply }) }),
  getLastOptimizerRun: async () => {
    try {
      return { run: await request<OptimizerRun>("/optimizer/last") };
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) {
        // Brak trasy to starszy backend, każdy inny 404 to „jeszcze nie uruchamiany”.
        return error.message === NO_ROUTE ? null : { run: null };
      }
      throw error;
    }
  },
};
