import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { useLastOptimizerRun, useRunOptimizer, useSettings, useUpdateSettings } from "../api/hooks";
import { ApiError } from "../api/http";
import type { CheckKind, OptimizerRun, Settings as SettingsData } from "../api/types";
import { CHECK_KINDS } from "../api/types";
import { QueryState } from "../components/QueryState";
import { formatDateTime, formatDuration } from "../lib/format";
import { KIND_LABEL } from "../lib/snapshots";
import {
  LIMITS,
  changedSettings,
  formFromSettings,
  validateSettings,
  type SettingsFormErrors,
  type SettingsFormValues,
} from "../lib/settingsForm";

export const SETTINGS_UNAVAILABLE =
  "Ustawienia pojawią się po wdrożeniu nowej wersji API (wersja końcowa).";

const SERVER_FIELDS: Record<string, keyof SettingsFormErrors> = {
  check_budget_per_minute: "budget",
  screenshot_diff_threshold: "threshold",
  cert_warning_days: "warningDays",
  ...Object.fromEntries(CHECK_KINDS.map((kind) => [kind, `interval-${kind}` as const])),
};

function Field({
  id,
  label,
  error,
  hint,
  children,
}: {
  id: string;
  label: string;
  error?: string;
  hint?: string;
  children: ReactNode;
}) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children}
      {hint && <p className="hint">{hint}</p>}
      {error && (
        <p id={`${id}-error`} className="field-error">
          {error}
        </p>
      )}
    </div>
  );
}

function SettingsForm({ settings }: { settings: SettingsData }) {
  const save = useUpdateSettings();
  const [values, setValues] = useState<SettingsFormValues>(() => formFromSettings(settings));
  const [errors, setErrors] = useState<SettingsFormErrors>({});
  const [message, setMessage] = useState<{ error: boolean; text: string } | null>(null);
  const changes = changedSettings(settings, values);
  const dirty = Object.keys(changes).length > 0;

  function set<K extends keyof SettingsFormValues>(key: K, value: SettingsFormValues[K]) {
    setValues((current) => ({ ...current, [key]: value }));
    setMessage(null);
  }

  function setIntervalMinutes(kind: CheckKind, value: string) {
    setValues((current) => ({ ...current, intervals: { ...current.intervals, [kind]: value } }));
    setErrors((current) => ({ ...current, [`interval-${kind}`]: undefined }));
    setMessage(null);
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    const found = validateSettings(values);
    setErrors(found);
    if (Object.keys(found).length > 0 || !dirty) {
      return;
    }
    try {
      const saved = await save.mutateAsync(changes);
      setValues(formFromSettings(saved));
      setMessage({ error: false, text: `Zapisano ${new Date().toLocaleTimeString("pl-PL")}.` });
    } catch (error) {
      if (error instanceof ApiError && error.fields.length > 0) {
        const mapped: SettingsFormErrors = {};
        const general: string[] = [];
        for (const issue of error.fields) {
          const field = issue.field ? SERVER_FIELDS[issue.field] : undefined;
          if (field) mapped[field] = issue.message;
          else general.push(issue.message);
        }
        setErrors(mapped);
        setMessage(general.length > 0 ? { error: true, text: general.join(". ") } : null);
      } else {
        setMessage({ error: true, text: error instanceof Error ? error.message : "Nie udało się zapisać" });
      }
    }
  }

  const invalid = (key: keyof SettingsFormErrors) => ({
    "aria-invalid": Boolean(errors[key]),
    "aria-describedby": errors[key] ? `${key}-error` : undefined,
  });

  return (
    <form className="form settings-form" onSubmit={submit} noValidate>
      <fieldset className="fieldset">
        <legend>Sprawdzenia dostępności</legend>
        <Field
          id="budget"
          label="Budżet sprawdzeń na minutę"
          error={errors.budget}
          hint="Ile sprawdzeń dostępności na minutę mogą razem wykonać wszystkie cele. Z tego budżetu optymalizator dobiera interwały."
        >
          <input
            id="budget"
            type="number"
            min={LIMITS.budget[0]}
            max={LIMITS.budget[1]}
            value={values.budget}
            onChange={(event) => {
              set("budget", event.target.value);
              setErrors((current) => ({ ...current, budget: undefined }));
            }}
            {...invalid("budget")}
          />
        </Field>
        <label className="check">
          <input
            type="checkbox"
            checked={values.optimizerEnabled}
            onChange={(event) => set("optimizerEnabled", event.target.checked)}
          />
          <span>
            Optymalizator dobiera interwały sam
            <span className="hint">
              {" "}
              – po dodaniu, zmianie i usunięciu celu oraz po zmianie budżetu. Ręcznie ustawione interwały
              celów zostaną wtedy nadpisane.
            </span>
          </span>
        </label>
      </fieldset>

      <fieldset className="fieldset">
        <legend>Interwały kontroli okresowych (minuty)</legend>
        <div className="interval-grid">
          {CHECK_KINDS.map((kind) => (
            <Field
              key={kind}
              id={`interval-${kind}`}
              label={KIND_LABEL[kind]}
              error={errors[`interval-${kind}`]}
            >
              <input
                id={`interval-${kind}`}
                type="number"
                min={LIMITS.intervalMinutes[0]}
                max={LIMITS.intervalMinutes[1]}
                value={values.intervals[kind]}
                onChange={(event) => setIntervalMinutes(kind, event.target.value)}
                {...invalid(`interval-${kind}`)}
              />
            </Field>
          ))}
        </div>
        <p className="hint">Od 5 minut do 7 dni (10 080 minut).</p>
      </fieldset>

      <fieldset className="fieldset">
        <legend>Progi zmian i alertów</legend>
        <div className="field-row">
          <Field
            id="threshold"
            label="Próg zmiany zrzutu (%)"
            error={errors.threshold}
            hint="Zrzut różniący się o tyle procent pikseli to zmiana."
          >
            <input
              id="threshold"
              type="number"
              step="0.1"
              min={LIMITS.threshold[0]}
              max={LIMITS.threshold[1]}
              value={values.threshold}
              onChange={(event) => {
                set("threshold", event.target.value);
                setErrors((current) => ({ ...current, threshold: undefined }));
              }}
              {...invalid("threshold")}
            />
          </Field>
          <Field
            id="warningDays"
            label="Ostrzeżenie o certyfikacie (dni)"
            error={errors.warningDays}
            hint="Alert, gdy do końca ważności zostało tyle dni."
          >
            <input
              id="warningDays"
              type="number"
              min={LIMITS.warningDays[0]}
              max={LIMITS.warningDays[1]}
              value={values.warningDays}
              onChange={(event) => {
                set("warningDays", event.target.value);
                setErrors((current) => ({ ...current, warningDays: undefined }));
              }}
              {...invalid("warningDays")}
            />
          </Field>
        </div>
      </fieldset>

      {message && (
        <p className={message.error ? "notice is-error" : "note"} role={message.error ? "alert" : "status"}>
          {message.text}
        </p>
      )}
      <div className="actions">
        <button type="submit" className="button is-primary" disabled={!dirty || save.isPending}>
          {save.isPending ? "Zapisuję" : "Zapisz ustawienia"}
        </button>
        {dirty && (
          <button
            type="button"
            className="button"
            onClick={() => {
              setValues(formFromSettings(settings));
              setErrors({});
            }}
          >
            Przywróć zapisane
          </button>
        )}
      </div>
      <p className="note">Ostatnia zmiana ustawień: {formatDateTime(settings.updated_at)}.</p>
    </form>
  );
}

function RunResult({ run }: { run: OptimizerRun }) {
  const changed = run.assignments.filter((row) => row.interval_seconds !== row.previous_interval_seconds).length;
  return (
    <div className="optimizer-result">
      <dl className="facts">
        <div>
          <dt>Budżet</dt>
          <dd>
            {run.budget_used.toLocaleString("pl-PL")} z {run.budget_per_minute.toLocaleString("pl-PL")} na minutę
          </dd>
        </div>
        <div>
          <dt>Funkcja celu (waga × interwał)</dt>
          <dd>{run.objective.toLocaleString("pl-PL")}</dd>
        </div>
        <div>
          <dt>Metoda</dt>
          <dd>{run.method === "solver" ? "Solver" : "Heurystyka (solver nie zdążył)"}</dd>
        </div>
        <div>
          <dt>Zmienione interwały</dt>
          <dd>
            {changed} z {run.assignments.length}
          </dd>
        </div>
      </dl>
      <div className="table-wrap">
        <table>
          <thead>
            <tr>
              <th scope="col">Cel</th>
              <th scope="col" className="is-number">
                Waga
              </th>
              <th scope="col" className="is-number">
                Było
              </th>
              <th scope="col" className="is-number">
                {run.applied ? "Jest" : "Będzie"}
              </th>
              <th scope="col" className="is-number hide-narrow">
                Sprawdzeń na minutę
              </th>
            </tr>
          </thead>
          <tbody>
            {[...run.assignments]
              .sort((a, b) => b.weight - a.weight || a.target_name.localeCompare(b.target_name, "pl"))
              .map((row) => {
                const delta = row.interval_seconds - row.previous_interval_seconds;
                return (
                  <tr key={row.target_id}>
                    <th scope="row">{row.target_name}</th>
                    <td className="is-number">{row.weight}</td>
                    <td className="is-number">{formatDuration(row.previous_interval_seconds)}</td>
                    <td className={`is-number${delta < 0 ? " is-faster" : delta > 0 ? " is-slower" : ""}`}>
                      {formatDuration(row.interval_seconds)}
                    </td>
                    <td className="is-number hide-narrow">
                      {(60 / row.interval_seconds).toLocaleString("pl-PL", { maximumFractionDigits: 2 })}
                    </td>
                  </tr>
                );
              })}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function Optimizer() {
  const last = useLastOptimizerRun();
  const run = useRunOptimizer();
  const [preview, setPreview] = useState<OptimizerRun | null>(null);
  const [error, setError] = useState<string | null>(null);
  const settingsVersion = useSettings().data?.updated_at;

  // Podgląd liczony przy starym budżecie jest nieaktualny po zapisaniu ustawień.
  useEffect(() => {
    setPreview(null);
  }, [settingsVersion]);

  async function start(apply: boolean) {
    setError(null);
    try {
      const result = await run.mutateAsync(apply);
      setPreview(apply ? null : result);
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "Optymalizator nie zwrócił wyniku");
    }
  }

  const shown = preview ?? last.data?.run ?? null;

  return (
    <section aria-labelledby="optimizer-title">
      <h2 id="optimizer-title">Optymalizator interwałów</h2>
      <p className="note">
        Dobiera interwał sprawdzeń każdego aktywnego celu w jego widełkach tak, żeby ważniejsze cele były
        sprawdzane częściej, a suma sprawdzeń mieściła się w budżecie.
      </p>
      <QueryState loading={last.isPending} error={last.isError ? last.error : null} onRetry={() => void last.refetch()}>
        {last.data === null ? (
          <p className="notice">{SETTINGS_UNAVAILABLE}</p>
        ) : (
          <>
            <div className="actions">
              <button type="button" className="button" disabled={run.isPending} onClick={() => void start(false)}>
                {run.isPending && run.variables === false ? "Liczę" : "Policz podgląd"}
              </button>
              {preview && (
                <button
                  type="button"
                  className="button is-primary"
                  disabled={run.isPending}
                  onClick={() => void start(true)}
                >
                  {run.isPending && run.variables === true ? "Zapisuję" : "Zastosuj interwały"}
                </button>
              )}
            </div>
            {error && (
              <p className="notice is-error" role="alert">
                {error}
              </p>
            )}
            {shown ? (
              <>
                <p className="note" role="status">
                  {shown.applied
                    ? `Zastosowane ${formatDateTime(shown.run_at)}.`
                    : `Podgląd z ${formatDateTime(shown.run_at)}, interwały celów jeszcze bez zmian. „Zastosuj” policzy je ponownie i zapisze.`}
                </p>
                <RunResult run={shown} />
              </>
            ) : (
              <p className="note">Optymalizator jeszcze nie działał. Policz podgląd, żeby zobaczyć propozycję.</p>
            )}
          </>
        )}
      </QueryState>
    </section>
  );
}

export function Settings() {
  const settings = useSettings();
  return (
    <>
      <div className="page-head">
        <h1 className="headline">Ustawienia</h1>
      </div>
      <QueryState
        loading={settings.isPending}
        error={settings.isError ? settings.error : null}
        onRetry={() => void settings.refetch()}
      >
        {settings.data === null ? (
          <p className="notice">{SETTINGS_UNAVAILABLE}</p>
        ) : (
          settings.data && <SettingsForm settings={settings.data} />
        )}
      </QueryState>
      <Optimizer />
    </>
  );
}
