import { useState, type FormEvent } from "react";
import type { CheckKind, Protocol, TargetInput } from "../api/types";
import { CHECK_KINDS } from "../api/types";
import { ApiError } from "../api/http";
import { KIND_HINT, KIND_LABEL, checkUnavailable } from "../lib/snapshots";
import {
  MAX_INTERVAL,
  MIN_INTERVAL,
  URL_HINT,
  checksAfterChange,
  customChecks,
  toInput,
  validate,
  type TargetFormErrors,
  type TargetFormValues,
} from "../lib/targetForm";

const PROTOCOLS: { value: Protocol; label: string }[] = [
  { value: "https", label: "HTTPS" },
  { value: "http", label: "HTTP" },
  { value: "tcp", label: "Port TCP" },
  { value: "icmp", label: "Ping (ICMP)" },
];

const FIELD_NAMES: Record<string, keyof TargetFormValues> = {
  name: "name",
  url: "url",
  protocol: "protocol",
  check_interval_seconds: "interval",
  min_interval_seconds: "minInterval",
  max_interval_seconds: "maxInterval",
  weight: "weight",
  checks: "checks",
};

interface Props {
  initial: TargetFormValues;
  submitLabel: string;
  onSubmit: (input: TargetInput) => Promise<void>;
  onCancel: () => void;
}

export function TargetForm({ initial, submitLabel, onSubmit, onCancel }: Props) {
  const [values, setValues] = useState(initial);
  const [errors, setErrors] = useState<TargetFormErrors>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // Ręcznie wybrane kontrole zostają przy zmianie adresu; domyślne idą za protokołem.
  const [checksTouched, setChecksTouched] = useState(() => customChecks(initial));

  function update<K extends keyof TargetFormValues>(key: K, value: TargetFormValues[K]) {
    setValues((current) => {
      const next = { ...current, [key]: value };
      if (key === "protocol" || key === "url") {
        next.checks = checksAfterChange(current, next, checksTouched);
      }
      return next;
    });
    setErrors((current) => ({ ...current, [key]: undefined }));
  }

  function toggleCheck(kind: CheckKind, enabled: boolean) {
    setChecksTouched(true);
    setValues((current) => ({
      ...current,
      checks: enabled ? [...current.checks, kind] : current.checks.filter((item) => item !== kind),
    }));
    setErrors((current) => ({ ...current, checks: undefined }));
  }

  function showServerError(error: unknown) {
    if (!(error instanceof ApiError)) {
      setFormError(error instanceof Error ? error.message : "Nie udało się zapisać celu");
      return;
    }
    const fieldErrors: TargetFormErrors = {};
    const general: string[] = [];
    for (const issue of error.fields) {
      const field = issue.field ? FIELD_NAMES[issue.field] : undefined;
      if (field) {
        fieldErrors[field] = issue.message;
      } else {
        general.push(issue.message);
      }
    }
    setErrors(fieldErrors);
    setFormError(general.join(". ") || (error.fields.length > 0 ? null : error.message));
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    const found = validate(values);
    setErrors(found);
    setFormError(null);
    if (Object.keys(found).length > 0) {
      return;
    }
    setSaving(true);
    try {
      await onSubmit(toInput(values));
    } catch (error) {
      showServerError(error);
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="form" onSubmit={handleSubmit} noValidate>
      <Field id="name" label="Nazwa" error={errors.name}>
        <input
          id="name"
          value={values.name}
          onChange={(event) => update("name", event.target.value)}
          aria-invalid={Boolean(errors.name)}
          aria-describedby={errors.name ? "name-error" : undefined}
          autoFocus
        />
      </Field>

      <Field id="protocol" label="Sposób sprawdzania" error={errors.protocol}>
        <select
          id="protocol"
          value={values.protocol}
          onChange={(event) => update("protocol", event.target.value as Protocol)}
        >
          {PROTOCOLS.map((option) => (
            <option key={option.value} value={option.value}>
              {option.label}
            </option>
          ))}
        </select>
      </Field>

      <Field id="url" label="Adres" error={errors.url}>
        <input
          id="url"
          value={values.url}
          placeholder={URL_HINT[values.protocol]}
          inputMode="url"
          spellCheck={false}
          onChange={(event) => update("url", event.target.value)}
          aria-invalid={Boolean(errors.url)}
          aria-describedby={errors.url ? "url-error" : undefined}
        />
      </Field>

      <Field id="interval" label="Sprawdzaj co (sekundy)" error={errors.interval}>
        <input
          id="interval"
          type="number"
          min={MIN_INTERVAL}
          max={MAX_INTERVAL}
          value={values.interval}
          onChange={(event) => update("interval", event.target.value)}
          aria-invalid={Boolean(errors.interval)}
          aria-describedby={errors.interval ? "interval-error" : undefined}
        />
      </Field>

      <Field id="weight" label={`Waga celu: ${values.weight} z 10`} error={errors.weight}>
        <input
          id="weight"
          type="range"
          min={1}
          max={10}
          value={values.weight}
          onChange={(event) => update("weight", Number(event.target.value))}
        />
        <p className="hint">Waga decyduje o wielkości kafelka i o priorytecie w optymalizacji.</p>
      </Field>

      <fieldset className="fieldset">
        <legend>Widełki interwału dla optymalizacji</legend>
        <div className="field-row">
          <Field id="minInterval" label="Najkrótszy (s)" error={errors.minInterval}>
            <input
              id="minInterval"
              type="number"
              placeholder="15"
              value={values.minInterval}
              onChange={(event) => update("minInterval", event.target.value)}
              aria-invalid={Boolean(errors.minInterval)}
              aria-describedby={errors.minInterval ? "minInterval-error" : undefined}
            />
          </Field>
          <Field id="maxInterval" label="Najdłuższy (s)" error={errors.maxInterval}>
            <input
              id="maxInterval"
              type="number"
              placeholder="600"
              value={values.maxInterval}
              onChange={(event) => update("maxInterval", event.target.value)}
              aria-invalid={Boolean(errors.maxInterval)}
              aria-describedby={errors.maxInterval ? "maxInterval-error" : undefined}
            />
          </Field>
        </div>
      </fieldset>

      <fieldset className="fieldset" aria-describedby={errors.checks ? "checks-error" : undefined}>
        <legend>Kontrole okresowe</legend>
        <ul className="check-list">
          {CHECK_KINDS.map((kind) => {
            const reason = checkUnavailable(kind, values.protocol, values.url.trim());
            return (
              <li key={kind}>
                <label className={reason ? "check is-disabled" : "check"}>
                  <input
                    type="checkbox"
                    checked={!reason && values.checks.includes(kind)}
                    disabled={reason !== null}
                    onChange={(event) => toggleCheck(kind, event.target.checked)}
                  />
                  <span>
                    {KIND_LABEL[kind]}
                    <span className="hint"> – {reason ?? KIND_HINT[kind]}</span>
                  </span>
                </label>
              </li>
            );
          })}
        </ul>
        {errors.checks && (
          <p id="checks-error" className="field-error">
            {errors.checks}
          </p>
        )}
      </fieldset>

      <label className="check">
        <input
          type="checkbox"
          checked={values.isActive}
          onChange={(event) => update("isActive", event.target.checked)}
        />
        Monitoruj ten cel
      </label>

      {formError && (
        <p className="notice is-error" role="alert">
          {formError}
        </p>
      )}

      <div className="actions">
        <button type="submit" className="button is-primary" disabled={saving}>
          {saving ? "Zapisuję" : submitLabel}
        </button>
        <button type="button" className="button" onClick={onCancel}>
          Anuluj
        </button>
      </div>
    </form>
  );
}

interface FieldProps {
  id: string;
  label: string;
  error?: string;
  children: React.ReactNode;
}

function Field({ id, label, error, children }: FieldProps) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      {children}
      {error && (
        <p id={`${id}-error`} className="field-error">
          {error}
        </p>
      )}
    </div>
  );
}
