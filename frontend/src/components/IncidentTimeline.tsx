import { Link } from "react-router-dom";
import type { Incident } from "../api/types";
import { incidentLanes, timeTicks } from "../lib/chart";
import { errorLabel, formatDateTime, formatDuration, incidentDuration } from "../lib/format";

interface Props {
  incidents: Incident[];
  /** Okres osi w ms od epoki. */
  start: number;
  end: number;
}

/**
 * Oś czasu awarii: jeden tor na cel, odcinek od początku do końca awarii. Trwająca sięga do
 * prawej krawędzi („teraz”). Szczegóły odcinka są w podpowiedzi po najechaniu lub przejściu Tab.
 */
export function IncidentTimeline({ incidents, start, end }: Props) {
  const lanes = incidentLanes(incidents, start, end);
  const ticks = timeTicks(start, end, 6);
  const percent = (share: number) => `${(share * 100).toFixed(3)}%`;

  return (
    <div className="timeline">
      {lanes.map((lane) => (
        <div className="timeline-row" key={lane.targetId}>
          <div className="timeline-name">
            <Link to={`/cele/${lane.targetId}`}>{lane.targetName}</Link>
            <span className="note">{formatDuration(lane.downtimeSeconds)}</span>
          </div>
          <ul className="timeline-track" aria-label={`Awarie: ${lane.targetName}`}>
            {lane.spans.map(({ incident, offset, width }) => (
              <li
                key={incident.id}
                className={[
                  "timeline-span",
                  incident.resolved_at === null ? "is-open" : "",
                  offset + width / 2 > 0.5 ? "is-right" : "",
                ].join(" ")}
                // Trwająca kończy się na prawej krawędzi, więc liczymy ją od prawej: najmniejsza
                // szerokość odcinka nie wypchnie go wtedy poza tor.
                style={
                  incident.resolved_at === null
                    ? { right: 0, width: percent(width) }
                    : { left: percent(offset), width: percent(width) }
                }
                tabIndex={0}
              >
                <span className="timeline-tip">
                  <strong>{incidentDuration(incident)}</strong>
                  <span>
                    {errorLabel(incident.error_type)}
                    {incident.cause ? `: ${incident.cause}` : ""}
                  </span>
                  <span>
                    {formatDateTime(incident.started_at)}
                    {incident.resolved_at ? ` – ${formatDateTime(incident.resolved_at)}` : " – teraz"}
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      ))}
      <div className="timeline-row is-axis" aria-hidden="true">
        <div className="timeline-name" />
        <div className="timeline-axis">
          {ticks.map((tick) => (
            <span key={tick.at} style={{ left: percent((tick.at - start) / (end - start)) }}>
              {tick.label}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
