// Typy zgodne z docs/api.md.

export type Protocol = "http" | "https" | "tcp" | "icmp";
export type TargetStatus = "unknown" | "up" | "down";
export type ErrorType =
  | "timeout"
  | "dns"
  | "tls"
  | "connection_refused"
  | "http_4xx"
  | "http_5xx"
  | "other";

/** Rodzaj kontroli okresowej (docs/api.md, „Kontrole okresowe i migawki”). */
export type CheckKind = "ssl" | "headers" | "content" | "dns" | "whois" | "screenshot";
export const CHECK_KINDS: readonly CheckKind[] = [
  "ssl",
  "headers",
  "content",
  "dns",
  "whois",
  "screenshot",
];

export interface Target {
  id: string;
  name: string;
  url: string;
  protocol: Protocol;
  check_interval_seconds: number;
  min_interval_seconds: number;
  max_interval_seconds: number;
  weight: number;
  is_active: boolean;
  checks: CheckKind[];
  next_check_at: string | null;
  last_checked_at: string | null;
  status: TargetStatus;
  status_changed_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface TargetInput {
  name: string;
  url: string;
  protocol: Protocol;
  check_interval_seconds: number;
  min_interval_seconds: number | null;
  max_interval_seconds: number | null;
  weight: number;
  is_active: boolean;
  /** Pominięte albo null: wartość domyślna dla protokołu. */
  checks?: CheckKind[] | null;
}

export interface CheckResult {
  id: string;
  target_id: string;
  checked_at: string;
  ok: boolean;
  status_code: number | null;
  response_time_ms: number | null;
  error_type: ErrorType | null;
  error_message: string | null;
}

export interface Incident {
  id: string;
  target_id: string;
  target_name: string;
  error_type: ErrorType | null;
  cause: string | null;
  started_at: string;
  resolved_at: string | null;
  downtime_seconds: number | null;
}

export interface Uptime {
  target_id: string;
  uptime_24h: number | null;
  uptime_7d: number | null;
  uptime_30d: number | null;
}

export type SnapshotErrorType =
  | ErrorType
  | "not_found"
  | "rate_limited"
  | "not_applicable";

export interface SslData {
  issuer: string;
  subject: string;
  serial: string;
  not_before: string;
  not_after: string;
  san: string[];
  trusted: boolean;
  verify_error: string | null;
}

export type SecurityHeader =
  | "strict-transport-security"
  | "content-security-policy"
  | "x-frame-options"
  | "x-content-type-options"
  | "referrer-policy"
  | "server";

export interface HeadersData {
  status_code: number;
  headers: Record<SecurityHeader, string | null>;
  missing: SecurityHeader[];
}

export interface ContentData {
  status_code: number;
  length: number;
  text: string;
  truncated: boolean;
}

export type DnsRecordType = "A" | "AAAA" | "CNAME" | "MX" | "NS" | "TXT";

export interface DnsData {
  domain: string;
  records: Record<DnsRecordType, string[]>;
}

export interface WhoisData {
  domain: string;
  registrar: string | null;
  creation_date: string | null;
  expiration_date: string | null;
  name_servers: string[];
}

export interface ScreenshotData {
  width: number;
  height: number;
  diff_percent: number | null;
  image_url: string;
  diff_url: string | null;
}

export interface SnapshotDataByKind {
  ssl: SslData;
  headers: HeadersData;
  content: ContentData;
  dns: DnsData;
  whois: WhoisData;
  screenshot: ScreenshotData;
}

interface SnapshotBase<K extends CheckKind> {
  id: string;
  target_id: string;
  kind: K;
  captured_at: string;
  ok: boolean;
  error_type: SnapshotErrorType | null;
  error_message: string | null;
  hash: string | null;
  /** Null, gdy kontrola się nie udała (ok: false). */
  data: SnapshotDataByKind[K] | null;
  changed: boolean;
  changes: string[];
}

/** Migawka z GET /targets/{id}/snapshots; kind rozróżnia format data. */
export type Snapshot = { [K in CheckKind]: SnapshotBase<K> }[CheckKind];

/** Element GET /changes: migawka z changed = true i nazwą celu. */
export type Change = Snapshot & { target_name: string };

export interface Certificate {
  target_id: string;
  target_name: string;
  snapshot_id: string;
  captured_at: string;
  issuer: string;
  subject: string;
  not_after: string;
  days_left: number;
  trusted: boolean;
}

export interface Settings {
  check_budget_per_minute: number;
  optimizer_enabled: boolean;
  check_intervals: Record<CheckKind, number>;
  screenshot_diff_threshold: number;
  cert_warning_days: number;
  updated_at: string;
}

export type SettingsInput = Partial<
  Omit<Settings, "updated_at" | "check_intervals"> & {
    check_intervals: Partial<Record<CheckKind, number>>;
  }
>;

export interface OptimizerAssignment {
  target_id: string;
  target_name: string;
  weight: number;
  interval_seconds: number;
  previous_interval_seconds: number;
}

export interface OptimizerRun {
  run_at: string;
  method: "solver" | "heuristic";
  applied: boolean;
  budget_per_minute: number;
  budget_used: number;
  objective: number;
  assignments: OptimizerAssignment[];
}

/** Dodatkowe parametry GET /targets/{id}/results. */
export interface ResultsQuery {
  /** Wyniki od tej chwili włącznie (czas ze strefą). */
  since?: string;
  skip?: number;
}

export interface IncidentFilter {
  targetId?: string;
  open?: boolean;
  limit?: number;
}

/** Parametry GET /targets/{id}/snapshots. */
export interface SnapshotsQuery {
  kind?: CheckKind;
  changed?: boolean;
  limit?: number;
}

/** Parametry GET /changes. */
export interface ChangesFilter {
  kind?: CheckKind;
  targetId?: string;
  limit?: number;
}

/** GET /optimizer/last: `run` jest null, gdy optymalizator jeszcze nie działał. */
export interface LastOptimizerRun {
  run: OptimizerRun | null;
}

/** Źródło danych panelu. Null oznacza, że backend nie ma jeszcze tego endpointu. */
export interface Api {
  getTargets(): Promise<Target[]>;
  getTarget(id: string): Promise<Target>;
  createTarget(input: TargetInput): Promise<Target>;
  updateTarget(id: string, changes: Partial<TargetInput>): Promise<Target>;
  deleteTarget(id: string): Promise<void>;
  getResults(id: string, limit: number, query?: ResultsQuery): Promise<CheckResult[]>;
  getIncidents(filter: IncidentFilter): Promise<Incident[] | null>;
  getUptime(id: string): Promise<Uptime | null>;
  getSnapshots(id: string, query: SnapshotsQuery): Promise<Snapshot[] | null>;
  getChanges(filter: ChangesFilter): Promise<Change[] | null>;
  getCertificates(limit?: number): Promise<Certificate[] | null>;
  getSettings(): Promise<Settings | null>;
  updateSettings(changes: SettingsInput): Promise<Settings>;
  runOptimizer(apply: boolean): Promise<OptimizerRun>;
  getLastOptimizerRun(): Promise<LastOptimizerRun | null>;
}
