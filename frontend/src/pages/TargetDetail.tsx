import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useIncidents, useResultHistory, useResults, useTarget, useUptime } from "../api/hooks";
import { CheckStrip } from "../components/CheckStrip";
import { PeriodicChecks } from "../components/PeriodicChecks";
import { QueryState } from "../components/QueryState";
import { RangeSwitch } from "../components/RangeSwitch";
import { ResponseChart } from "../components/ResponseChart";
import { TargetPanel } from "../components/TargetPanel";
import { RANGE_24H, RANGE_7D } from "../lib/chart";
import {
  STATUS_LABEL,
  errorLabel,
  formatAgo,
  formatDateTime,
  formatDuration,
  formatPercent,
  formatResponseTime,
  hostOf,
} from "../lib/format";
import { IncidentList, UNAVAILABLE } from "./Incidents";

const HISTORY = 100;
const TABLE_ROWS = 25;
const CHART_RANGES = [RANGE_24H, RANGE_7D];

function ResponseSection({ id, name }: { id: string; name: string }) {
  const [range, setRange] = useState(RANGE_24H);
  const history = useResultHistory(id, range.hours);
  return (
    <section aria-labelledby="chart-title">
      <div className="section-head">
        <h2 id="chart-title">Czas odpowiedzi</h2>
        <RangeSwitch ranges={CHART_RANGES} value={range} onChange={setRange} label="Okres wykresu" />
      </div>
      <QueryState
        loading={history.isPending}
        error={history.isError ? history.error : null}
        onRetry={() => void history.refetch()}
      >
        {history.data && (
          <div className={history.isPlaceholderData ? "is-stale" : undefined}>
            <ResponseChart
              results={history.data.results}
              start={history.data.start}
              end={history.data.end}
              bucketMinutes={range.bucketMinutes}
              label={`Czas odpowiedzi celu ${name}, ${range.label}`}
            />
            {!history.data.complete && (
              <p className="note">
                Wyników w tym okresie jest więcej, niż panel pobiera naraz. Wykres pokazuje{" "}
                {history.data.results.length.toLocaleString("pl-PL")} najnowszych.
              </p>
            )}
          </div>
        )}
      </QueryState>
    </section>
  );
}

function UptimeRow({ id }: { id: string }) {
  const uptime = useUptime(id);
  const windows = [
    ["24 godziny", uptime.data?.uptime_24h ?? null],
    ["7 dni", uptime.data?.uptime_7d ?? null],
    ["30 dni", uptime.data?.uptime_30d ?? null],
  ] as const;
  return (
    <dl className="facts" aria-label="Dostępność">
      {windows.map(([label, value]) => (
        <div key={label}>
          <dt>Dostępność, {label}</dt>
          <dd>{formatPercent(value)}</dd>
        </div>
      ))}
    </dl>
  );
}

export function TargetDetail() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const target = useTarget(id);
  const results = useResults(id, HISTORY);
  const incidents = useIncidents({ targetId: id, limit: 20 });
  const [editing, setEditing] = useState(false);
  const item = target.data;

  return (
    <QueryState
      loading={target.isPending}
      error={target.isError ? target.error : null}
      onRetry={() => void target.refetch()}
    >
      {item && (
        <>
          <p className="crumb">
            <Link to="/cele">Cele</Link>
          </p>
          <div className="page-head">
            <div>
              <h1 className={`headline is-${item.status}`}>{item.name}</h1>
              <p className="note">
                {hostOf(item.url)}, sprawdzanie co {formatDuration(item.check_interval_seconds)}, waga{" "}
                {item.weight}
              </p>
            </div>
            <button type="button" className="button" onClick={() => setEditing(true)}>
              Edytuj cel
            </button>
          </div>

          <dl className="facts" aria-label="Stan celu">
            <div>
              <dt>Stan</dt>
              <dd className={`state is-${item.status}`}>
                {item.is_active ? STATUS_LABEL[item.status] : "Wstrzymany"}
              </dd>
            </div>
            <div>
              <dt>Ostatnie sprawdzenie</dt>
              <dd>{formatAgo(item.last_checked_at)}</dd>
            </div>
            <div>
              <dt>Stan zmienił się</dt>
              <dd>{formatAgo(item.status_changed_at)}</dd>
            </div>
          </dl>
          <UptimeRow id={id} />

          <ResponseSection id={id} name={item.name} />

          <PeriodicChecks target={item} />

          <section aria-labelledby="history-title">
            <h2 id="history-title">Ostatnie sprawdzenia</h2>
            <div className="strip-large">
              <CheckStrip results={results.data ?? []} slots={HISTORY} label={item.name} />
            </div>
            <QueryState
              loading={results.isPending}
              error={results.isError ? results.error : null}
              onRetry={() => void results.refetch()}
            >
              {results.data && results.data.length > 0 ? (
                <div className="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th scope="col">Czas</th>
                        <th scope="col">Wynik</th>
                        <th scope="col" className="is-number">
                          Kod HTTP
                        </th>
                        <th scope="col" className="is-number">
                          Czas odpowiedzi
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {results.data.slice(0, TABLE_ROWS).map((result) => (
                        <tr key={result.id}>
                          <td>{formatDateTime(result.checked_at)}</td>
                          <td>
                            <span className={`dot is-${result.ok ? "up" : "down"}`} aria-hidden="true" />
                            {result.ok ? "Udane" : errorLabel(result.error_type)}
                          </td>
                          <td className="is-number">{result.status_code ?? "brak"}</td>
                          <td className="is-number">{formatResponseTime(result.response_time_ms)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <p className="empty">Ten cel nie ma jeszcze żadnego wyniku.</p>
              )}
            </QueryState>
          </section>

          <section aria-labelledby="incidents-title">
            <h2 id="incidents-title">Awarie tego celu</h2>
            {incidents.data === null ? (
              <p className="notice">{UNAVAILABLE}</p>
            ) : incidents.data && incidents.data.length > 0 ? (
              <IncidentList incidents={incidents.data} showTarget={false} />
            ) : (
              <p className="note">Bez awarii.</p>
            )}
          </section>

          {editing && (
            <TargetPanel
              target={item}
              onClose={() => setEditing(false)}
              onDeleted={() => navigate("/cele")}
            />
          )}
        </>
      )}
    </QueryState>
  );
}
