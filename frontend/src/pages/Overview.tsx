import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { useResults, useTargets } from "../api/hooks";
import type { Target } from "../api/types";
import { CheckStrip } from "../components/CheckStrip";
import { QueryState } from "../components/QueryState";
import { TargetPanel } from "../components/TargetPanel";
import { CertificateWatch, ChangeWatch } from "../components/Watch";
import { STATUS_LABEL, formatAgo, formatDuration, hostOf, secondsSince } from "../lib/format";
import { headline, sortForMap, tileSize } from "../lib/summary";

const STRIP_SLOTS = { small: 16, medium: 24, large: 36 };

function Tile({ target }: { target: Target }) {
  const size = tileSize(target.weight);
  const slots = STRIP_SLOTS[size];
  const results = useResults(target.id, slots);
  const since = target.status_changed_at;

  let detail: string;
  if (target.status === "down" && since) {
    detail = `od ${formatDuration(secondsSince(since))}`;
  } else if (target.status === "unknown") {
    detail = "pierwsze sprawdzenie w kolejce";
  } else {
    detail = `sprawdzono ${formatAgo(target.last_checked_at)}`;
  }

  return (
    <li className={`tile is-${size} is-${target.status}`}>
      <Link to={`/cele/${target.id}`}>
        <span className="tile-name">{target.name}</span>
        <span className="tile-host">{hostOf(target.url)}</span>
        <span className="tile-state">
          <strong>{STATUS_LABEL[target.status]}</strong> {detail}
        </span>
        <CheckStrip results={results.data ?? []} slots={slots} label={target.name} />
      </Link>
    </li>
  );
}

export function Overview() {
  const targets = useTargets();
  const [adding, setAdding] = useState(false);
  const ordered = useMemo(() => sortForMap(targets.data ?? []), [targets.data]);
  const hasOutage = ordered.some((target) => target.status === "down");
  const updatedAt = targets.dataUpdatedAt;

  return (
    <>
      <QueryState
        loading={targets.isPending}
        error={targets.isError ? targets.error : null}
        onRetry={() => void targets.refetch()}
      >
        <div className="page-head">
          <h1 className={hasOutage ? "headline is-alert" : "headline"} aria-live="polite">
            {headline(targets.data ?? [])}
          </h1>
          <p className="note">
            Odświeżono {updatedAt ? new Date(updatedAt).toLocaleTimeString("pl-PL") : "przed chwilą"}
            , co 15 s
          </p>
        </div>

        {ordered.length > 0 ? (
          <ul className="map" aria-label="Stan celów, awarie na początku">
            {ordered.map((target) => (
              <Tile key={target.id} target={target} />
            ))}
          </ul>
        ) : (
          <div className="empty">
            <p>Dodaj pierwszy cel, a system zacznie sprawdzać jego dostępność.</p>
            <button type="button" className="button is-primary" onClick={() => setAdding(true)}>
              Dodaj cel
            </button>
          </div>
        )}

        {ordered.length > 0 && (
          <div className="watch-grid">
            <CertificateWatch />
            <ChangeWatch />
          </div>
        )}
      </QueryState>
      {adding &&<TargetPanel onClose={() => setAdding(false)} />}
    </>
  );
}
