import { useEffect, useRef, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { useSettings, useSnapshots } from "../api/hooks";
import type { CheckKind, Snapshot, Target } from "../api/types";
import { formatAgo, formatDateTime, formatDuration } from "../lib/format";
import { KIND_HINT, KIND_LABEL, snapshotErrorLabel } from "../lib/snapshots";
import { QueryState } from "./QueryState";
import { ChangeLines, ScreenshotGallery, SnapshotData } from "./SnapshotViews";
import { SNAPSHOTS_UNAVAILABLE } from "./Watch";

const HISTORY_LIMIT = 50;
const DEFAULT_WARNING_DAYS = 14;
const DEFAULT_THRESHOLD = 5;

function HistoryRow({ snapshot }: { snapshot: Snapshot }) {
  const status = snapshot.ok ? (snapshot.changed ? "Zmiana" : "Bez zmian") : snapshotErrorLabel(snapshot.error_type);
  const head = (
    <>
      <time dateTime={snapshot.captured_at}>{formatDateTime(snapshot.captured_at)}</time>
      <span className="history-state">
        <span className={`dot is-${snapshot.ok ? (snapshot.changed ? "changed" : "up") : "down"}`} aria-hidden="true" />
        {status}
        {!snapshot.ok && snapshot.error_message ? `: ${snapshot.error_message}` : ""}
      </span>
    </>
  );
  if (!snapshot.changed || snapshot.changes.length === 0) {
    return <li className="history-row">{head}</li>;
  }
  return (
    <li className="history-row is-changed">
      <details>
        <summary>{head}</summary>
        <ChangeLines snapshot={snapshot} />
      </details>
    </li>
  );
}

function KindPanel({ target, kind }: { target: Target; kind: CheckKind }) {
  const [onlyChanges, setOnlyChanges] = useState(false);
  const settings = useSettings();
  const snapshots = useSnapshots(target.id, {
    kind,
    changed: onlyChanges ? true : undefined,
    limit: HISTORY_LIMIT,
  });
  const rows = snapshots.data ?? [];
  const latest = rows[0];
  const lastOk = rows.find((item) => item.ok);
  const interval = settings.data?.check_intervals[kind];

  return (
    <div className="kind-panel" role="tabpanel" id={`kontrola-${kind}`} aria-label={KIND_LABEL[kind]}>
      <p className="note">
        {KIND_HINT[kind]}
        {interval ? `, co ${formatDuration(interval)}` : ""}
        {latest && !onlyChanges ? `, ostatnio ${formatAgo(latest.captured_at)}` : ""}
      </p>
      <QueryState
        loading={snapshots.isPending}
        error={snapshots.isError ? snapshots.error : null}
        onRetry={() => void snapshots.refetch()}
      >
        {snapshots.data === null ? (
          <p className="notice">{SNAPSHOTS_UNAVAILABLE}</p>
        ) : (
          <>
            {!onlyChanges && latest && !latest.ok && (
              <p className="notice is-error">
                Ostatnia kontrola się nie udała: {snapshotErrorLabel(latest.error_type)}
                {latest.error_message ? ` (${latest.error_message})` : ""}.
                {lastOk ? ` Niżej stan z ${formatDateTime(lastOk.captured_at)}.` : ""}
              </p>
            )}
            {kind === "screenshot" ? (
              !onlyChanges && (
                <ScreenshotGallery
                  screenshots={rows}
                  threshold={settings.data?.screenshot_diff_threshold ?? DEFAULT_THRESHOLD}
                />
              )
            ) : (
              !onlyChanges &&
              lastOk && (
                <SnapshotData
                  snapshot={lastOk}
                  warningDays={settings.data?.cert_warning_days ?? DEFAULT_WARNING_DAYS}
                />
              )
            )}
            {rows.length === 0 && !onlyChanges && (
              <p className="note">Pierwsza kontrola jeszcze się nie odbyła.</p>
            )}

            <div className="section-head history-head">
              <h3>Historia</h3>
              <label className="check">
                <input
                  type="checkbox"
                  checked={onlyChanges}
                  onChange={(event) => setOnlyChanges(event.target.checked)}
                />
                Tylko zmiany
              </label>
            </div>
            {rows.length > 0 ? (
              <ol className="history">
                {rows.map((snapshot) => (
                  <HistoryRow key={snapshot.id} snapshot={snapshot} />
                ))}
              </ol>
            ) : (
              <p className="note">{onlyChanges ? "Bez zmian w ostatnich kontrolach." : "Brak migawek."}</p>
            )}
            {rows.length === HISTORY_LIMIT && (
              <p className="note">Pokazano {HISTORY_LIMIT} najnowszych migawek.</p>
            )}
          </>
        )}
      </QueryState>
    </div>
  );
}

const SCROLL_RETRIES_MS = [300, 800, 1500, 2500];

/** Kontrole okresowe celu (F3–F5): zakładka na każdy włączony rodzaj. */
export function PeriodicChecks({ target }: { target: Target }) {
  const [params, setParams] = useSearchParams();
  const { hash } = useLocation();
  const section = useRef<HTMLElement>(null);

  // Link z widoku Stan prowadzi od razu do tej sekcji (#kontrole); router sam nie przewija.
  useEffect(() => {
    const element = section.current;
    if (hash !== "#kontrole" || !element) {
      return;
    }
    const scroll = () => element.scrollIntoView({ block: "start" });
    scroll();
    // Wykres i dane nad sekcją wczytują się później i przesuwają ją w dół, więc przewijamy
    // jeszcze kilka razy w pierwszych sekundach, do pierwszego ruchu użytkownika.
    const timers = SCROLL_RETRIES_MS.map((delay) => window.setTimeout(scroll, delay));
    const stop = () => timers.forEach((timer) => window.clearTimeout(timer));
    const events = ["wheel", "touchmove", "keydown", "mousedown"] as const;
    events.forEach((name) => window.addEventListener(name, stop, { once: true }));
    return () => {
      stop();
      events.forEach((name) => window.removeEventListener(name, stop));
    };
  }, [hash]);
  const kinds = target.checks;
  const requested = params.get("kontrola") as CheckKind | null;
  const kind = requested && kinds.includes(requested) ? requested : kinds[0];

  function select(next: CheckKind) {
    setParams((current) => {
      const updated = new URLSearchParams(current);
      updated.set("kontrola", next);
      return updated;
    }, { replace: true });
  }

  return (
    <section id="kontrole" ref={section} aria-labelledby="periodic-title">
      <h2 id="periodic-title">Kontrole okresowe</h2>
      {kinds.length === 0 || !kind ? (
        <p className="note">
          Ten cel nie ma włączonych kontroli okresowych. Certyfikat, nagłówki, treść, DNS, WHOIS i zrzuty
          włączysz w edycji celu (dla adresów HTTP i HTTPS).
        </p>
      ) : (
        <>
          <div className="tabs" role="tablist" aria-label="Rodzaj kontroli">
            {kinds.map((item) => (
              <button
                key={item}
                type="button"
                role="tab"
                aria-selected={item === kind}
                aria-controls={`kontrola-${item}`}
                onClick={() => select(item)}
              >
                {KIND_LABEL[item]}
              </button>
            ))}
          </div>
          <KindPanel key={kind} target={target} kind={kind} />
        </>
      )}
    </section>
  );
}
