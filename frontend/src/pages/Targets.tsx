import { useState } from "react";
import { Link } from "react-router-dom";
import { useTargets } from "../api/hooks";
import type { Target } from "../api/types";
import { QueryState } from "../components/QueryState";
import { TargetPanel } from "../components/TargetPanel";
import { STATUS_LABEL, formatDuration, hostOf } from "../lib/format";

type Panel = { mode: "new" } | { mode: "edit"; target: Target } | null;

export function Targets() {
  const targets = useTargets();
  const [panel, setPanel] = useState<Panel>(null);
  const rows = [...(targets.data ?? [])].sort(
    (a, b) => b.weight - a.weight || a.name.localeCompare(b.name, "pl"),
  );

  return (
    <>
      <div className="page-head">
        <h1 className="headline">Cele</h1>
        <button type="button" className="button is-primary" onClick={() => setPanel({ mode: "new" })}>
          Dodaj cel
        </button>
      </div>
      <QueryState
        loading={targets.isPending}
        error={targets.isError ? targets.error : null}
        onRetry={() => void targets.refetch()}
      >
        {rows.length > 0 ? (
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th scope="col">Nazwa</th>
                  <th scope="col" className="hide-narrow">Adres</th>
                  <th scope="col">Stan</th>
                  <th scope="col" className="is-number hide-narrow">
                    Waga
                  </th>
                  <th scope="col" className="is-number hide-narrow">
                    Sprawdzanie
                  </th>
                  <th scope="col">
                    <span className="sr-only">Działania</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {rows.map((target) => (
                  <tr key={target.id} className={target.is_active ? undefined : "is-muted"}>
                    <th scope="row">
                      <Link to={`/cele/${target.id}`}>{target.name}</Link>
                    </th>
                    <td className="hide-narrow">{hostOf(target.url)}</td>
                    <td>
                      <span className={`dot is-${target.status}`} aria-hidden="true" />
                      {target.is_active ? STATUS_LABEL[target.status] : "Wstrzymany"}
                    </td>
                    <td className="is-number hide-narrow">{target.weight}</td>
                    <td className="is-number hide-narrow">
                      co {formatDuration(target.check_interval_seconds)}
                    </td>
                    <td className="is-action">
                      <button
                        type="button"
                        className="button is-small"
                        onClick={() => setPanel({ mode: "edit", target })}
                        aria-label={`Edytuj cel ${target.name}`}
                      >
                        Edytuj
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="empty">Nie ma jeszcze żadnego celu. Dodaj pierwszy, żeby zacząć monitorowanie.</p>
        )}
      </QueryState>
      {panel && (
        <TargetPanel
          key={panel.mode === "edit" ? panel.target.id : "new"}
          target={panel.mode === "edit" ? panel.target : undefined}
          onClose={() => setPanel(null)}
        />
      )}
    </>
  );
}
