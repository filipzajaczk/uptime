import { useState } from "react";
import { Link } from "react-router-dom";
import { useIncidents, useTargets } from "../api/hooks";
import type { Incident } from "../api/types";
import { IncidentTimeline } from "../components/IncidentTimeline";
import { QueryState } from "../components/QueryState";
import { RangeSwitch } from "../components/RangeSwitch";
import { RANGE_24H, RANGE_30D, RANGE_7D } from "../lib/chart";
import { errorLabel, formatDateTime, formatDuration, incidentDuration } from "../lib/format";

export const UNAVAILABLE =
  "Lista awarii pojawi się po wdrożeniu nowej wersji API. Alerty na Slacku działają bez niej.";

const RANGES = [RANGE_24H, RANGE_7D, RANGE_30D];
// Najwięcej, ile zwraca GET /incidents. Okres wybieramy po stronie panelu, bo `since` w API
// pomija awarie, które zaczęły się wcześniej, a trwały jeszcze w wybranym okresie.
const LIMIT = 1000;

/** Awarie, które choć częściowo mieszczą się w okresie od `start` do teraz. */
export function inPeriod(incidents: Incident[], start: number): Incident[] {
  return incidents.filter(
    (incident) => incident.resolved_at === null || new Date(incident.resolved_at).getTime() >= start,
  );
}

export function IncidentList({
  incidents,
  showTarget = true,
}: {
  incidents: Incident[];
  showTarget?: boolean;
}) {
  return (
    <ol className="incidents">
      {incidents.map((incident) => (
        <li key={incident.id} className={incident.resolved_at ? "incident" : "incident is-open"}>
          <span className="incident-duration">{incidentDuration(incident)}</span>
          <div className="incident-main">
            {showTarget && (
              <Link to={`/cele/${incident.target_id}`} className="incident-name">
                {incident.target_name}
              </Link>
            )}
            <span>
              {errorLabel(incident.error_type)}
              {incident.cause ? `: ${incident.cause}` : ""}
            </span>
          </div>
          <time dateTime={incident.started_at} className="note">
            {formatDateTime(incident.started_at)}
          </time>
        </li>
      ))}
    </ol>
  );
}

export function Incidents() {
  const [onlyOpen, setOnlyOpen] = useState(false);
  const [targetId, setTargetId] = useState("");
  const [range, setRange] = useState(RANGE_7D);
  const targets = useTargets();
  const incidents = useIncidents({
    targetId: targetId || undefined,
    open: onlyOpen ? true : undefined,
    limit: LIMIT,
  });

  const end = Date.now();
  const start = end - range.hours * 3_600_000;
  const visible = incidents.data ? inPeriod(incidents.data, start) : [];
  const downtime = visible.reduce((sum, incident) => {
    const from = Math.max(start, new Date(incident.started_at).getTime());
    const to = incident.resolved_at ? new Date(incident.resolved_at).getTime() : end;
    return sum + Math.max(0, to - from) / 1000;
  }, 0);

  return (
    <>
      <div className="page-head">
        <h1 className="headline">Awarie</h1>
      </div>
      <div className="filters">
        <div className="field">
          <label htmlFor="incident-target">Cel</label>
          <select id="incident-target" value={targetId} onChange={(event) => setTargetId(event.target.value)}>
            <option value="">Wszystkie cele</option>
            {(targets.data ?? []).map((target) => (
              <option key={target.id} value={target.id}>
                {target.name}
              </option>
            ))}
          </select>
        </div>
        <RangeSwitch ranges={RANGES} value={range} onChange={setRange} label="Okres" />
        <label className="check">
          <input
            type="checkbox"
            checked={onlyOpen}
            onChange={(event) => setOnlyOpen(event.target.checked)}
          />
          Tylko trwające
        </label>
      </div>
      <QueryState
        loading={incidents.isPending}
        error={incidents.isError ? incidents.error : null}
        onRetry={() => void incidents.refetch()}
      >
        {incidents.data === null ? (
          <p className="notice">{UNAVAILABLE}</p>
        ) : visible.length > 0 ? (
          <>
            <section aria-labelledby="timeline-title">
              <h2 id="timeline-title">Oś czasu</h2>
              <p className="note">
                Awarie: {visible.length}, łączny czas w okresie: {formatDuration(downtime)}.
                {incidents.data?.length === LIMIT ? ` Pokazano ${LIMIT} najnowszych awarii.` : ""}
              </p>
              <IncidentTimeline incidents={visible} start={start} end={end} />
            </section>
            <section aria-labelledby="list-title">
              <h2 id="list-title">Lista</h2>
              <IncidentList incidents={visible} />
            </section>
          </>
        ) : (
          <p className="empty">
            {onlyOpen
              ? "Żadna awaria teraz nie trwa."
              : incidents.data && incidents.data.length > 0
                ? "W tym okresie nie było awarii."
                : "System nie zanotował jeszcze żadnej awarii."}
          </p>
        )}
      </QueryState>
    </>
  );
}
