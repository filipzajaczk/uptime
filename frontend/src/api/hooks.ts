import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { httpApi } from "./http";
import type {
  Api,
  ChangesFilter,
  CheckResult,
  IncidentFilter,
  SettingsInput,
  SnapshotsQuery,
  TargetInput,
} from "./types";

const REFRESH_MS = 15_000;

async function loadApi(): Promise<Api> {
  if (import.meta.env.VITE_API_MOCK === "true") {
    return (await import("./mock")).mockApi;
  }
  return httpApi;
}

const api = await loadApi();

export function useTargets() {
  return useQuery({
    queryKey: ["targets"],
    queryFn: api.getTargets,
    refetchInterval: REFRESH_MS,
  });
}

export function useTarget(id: string) {
  return useQuery({
    queryKey: ["targets", id],
    queryFn: () => api.getTarget(id),
    refetchInterval: REFRESH_MS,
  });
}

export function useResults(id: string, limit: number) {
  return useQuery({
    queryKey: ["results", id, limit],
    queryFn: () => api.getResults(id, limit),
    refetchInterval: REFRESH_MS,
  });
}

// GET /targets/{id}/results zwraca najwyżej 1000 wyników, więc dłuższy okres pobieramy stronami.
const PAGE = 1000;
const MAX_PAGES = 45; // 7 dni przy sprawdzaniu co 15 s to 40 320 wyników

export interface ResultHistory {
  results: CheckResult[];
  /** Początek i koniec okresu (ms), ustalone w chwili pobrania. */
  start: number;
  end: number;
  /** False, gdy wyników było więcej niż limit pobierania i najstarszych brakuje. */
  complete: boolean;
}

async function loadHistory(id: string, hours: number): Promise<ResultHistory> {
  const end = Date.now();
  const start = end - hours * 3_600_000;
  const since = new Date(start).toISOString();
  const results: CheckResult[] = [];
  for (let page = 0; page < MAX_PAGES; page += 1) {
    const rows = await api.getResults(id, PAGE, { since, skip: page * PAGE });
    results.push(...rows);
    if (rows.length < PAGE) {
      return { results, start, end, complete: true };
    }
  }
  return { results, start, end, complete: false };
}

/** Wyniki celu z ostatnich `hours` godzin do wykresu. Dłuższy okres odświeżamy rzadziej. */
export function useResultHistory(id: string, hours: number) {
  return useQuery({
    queryKey: ["results", id, "history", hours],
    queryFn: () => loadHistory(id, hours),
    refetchInterval: hours <= 24 ? 60_000 : 5 * 60_000,
    placeholderData: (previous) => previous,
  });
}

export function useIncidents(filter: IncidentFilter = {}) {
  return useQuery({
    queryKey: ["incidents", filter],
    queryFn: () => api.getIncidents(filter),
    refetchInterval: REFRESH_MS,
  });
}

export function useUptime(id: string) {
  return useQuery({
    queryKey: ["uptime", id],
    queryFn: () => api.getUptime(id),
    refetchInterval: REFRESH_MS,
  });
}

// Kontrole okresowe działają co najmniej co 5 min, więc odświeżamy rzadziej niż stan celów.
const SNAPSHOT_REFRESH_MS = 60_000;

export function useSnapshots(id: string, query: SnapshotsQuery, enabled = true) {
  return useQuery({
    queryKey: ["snapshots", id, query],
    queryFn: () => api.getSnapshots(id, query),
    refetchInterval: SNAPSHOT_REFRESH_MS,
    enabled,
  });
}

export function useChanges(filter: ChangesFilter = {}) {
  return useQuery({
    queryKey: ["changes", filter],
    queryFn: () => api.getChanges(filter),
    refetchInterval: SNAPSHOT_REFRESH_MS,
  });
}

export function useCertificates() {
  return useQuery({
    queryKey: ["certificates"],
    queryFn: () => api.getCertificates(),
    refetchInterval: SNAPSHOT_REFRESH_MS,
  });
}

export function useSettings() {
  return useQuery({ queryKey: ["settings"], queryFn: api.getSettings });
}

export function useUpdateSettings() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (changes: SettingsInput) => api.updateSettings(changes),
    onSuccess: (settings) => {
      client.setQueryData(["settings"], settings);
      // Przy włączonym optymalizatorze backend sam przelicza interwały po zmianie budżetu.
      void client.invalidateQueries({ queryKey: ["targets"] });
      void client.invalidateQueries({ queryKey: ["optimizer"] });
    },
  });
}

export function useLastOptimizerRun() {
  return useQuery({ queryKey: ["optimizer", "last"], queryFn: api.getLastOptimizerRun });
}

export function useRunOptimizer() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (apply: boolean) => api.runOptimizer(apply),
    onSuccess: (run) => {
      if (run.applied) {
        void client.invalidateQueries({ queryKey: ["targets"] });
      }
      void client.invalidateQueries({ queryKey: ["optimizer"] });
    },
  });
}

function useRefreshTargets() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["targets"] });
}

export function useCreateTarget() {
  const refresh = useRefreshTargets();
  return useMutation({
    mutationFn: (input: TargetInput) => api.createTarget(input),
    onSuccess: refresh,
  });
}

export function useUpdateTarget() {
  const refresh = useRefreshTargets();
  return useMutation({
    mutationFn: ({ id, changes }: { id: string; changes: Partial<TargetInput> }) =>
      api.updateTarget(id, changes),
    onSuccess: refresh,
  });
}

export function useDeleteTarget() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.deleteTarget(id),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: ["targets"] });
      void client.invalidateQueries({ queryKey: ["incidents"] });
    },
  });
}
