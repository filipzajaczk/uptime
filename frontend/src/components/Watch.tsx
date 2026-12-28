import { Link } from "react-router-dom";
import { useCertificates, useChanges, useSettings } from "../api/hooks";
import type { Certificate, Change } from "../api/types";
import { formatAgo, formatDate } from "../lib/format";
import {
  KIND_LABEL,
  certSeverity,
  diffLineKind,
  formatDaysLeft,
  splitFieldChange,
} from "../lib/snapshots";
import { QueryState } from "./QueryState";

export const SNAPSHOTS_UNAVAILABLE =
  "Ta część pojawi się po wdrożeniu API kontroli okresowych (wersja końcowa).";

const DEFAULT_WARNING_DAYS = 14;
const CERT_ROWS = 6;
const CHANGE_ROWS = 8;

/** Link do szczegółów celu z otwartą zakładką rodzaju kontroli. */
export function kindLink(targetId: string, kind: string): string {
  return `/cele/${targetId}?kontrola=${kind}#kontrole`;
}

/** Jednolinijkowy opis zmiany do list. */
export function changeSummary(change: Pick<Change, "kind" | "changes">): string {
  if (change.changes.length === 0) {
    return "zmiana bez opisu";
  }
  if (change.kind === "content") {
    const added = change.changes.filter((line) => diffLineKind(line) === "added").length;
    const removed = change.changes.filter((line) => diffLineKind(line) === "removed").length;
    return `linie dodane: ${added}, usunięte: ${removed}`;
  }
  const first = splitFieldChange(change.changes[0]);
  const text = first ? `${first.field}: ${first.before} → ${first.after}` : change.changes[0];
  const more = change.changes.length - 1;
  return more > 0 ? `${text} (i ${more} więcej)` : text;
}

function CertificateRow({ certificate, warningDays }: { certificate: Certificate; warningDays: number }) {
  const severity = certSeverity(certificate.days_left, warningDays);
  return (
    <li className={`watch-row is-${severity}`}>
      <span className="watch-value">{formatDaysLeft(certificate.days_left)}</span>
      <div className="watch-main">
        <Link to={kindLink(certificate.target_id, "ssl")}>{certificate.target_name}</Link>
        <span className="note">
          {certificate.trusted ? "zaufany" : "niezaufany"}, ważny do{" "}
          {formatDate(certificate.not_after)}
        </span>
      </div>
    </li>
  );
}

export function CertificateWatch() {
  const certificates = useCertificates();
  const settings = useSettings();
  const warningDays = settings.data?.cert_warning_days ?? DEFAULT_WARNING_DAYS;
  const rows = certificates.data ?? [];
  const soon = rows.filter((item) => certSeverity(item.days_left, warningDays) !== "ok").length;

  return (
    <section className="watch" aria-labelledby="certificates-title">
      <div className="section-head">
        <h2 id="certificates-title">Najbliżej wygasające certyfikaty</h2>
        {certificates.data && rows.length > 0 && (
          <span className="note">
            {soon > 0 ? `do odnowienia w ${warningDays} dni: ${soon}` : `wszystkie ważne ponad ${warningDays} dni`}
          </span>
        )}
      </div>
      <QueryState
        loading={certificates.isPending}
        error={certificates.isError ? certificates.error : null}
        onRetry={() => void certificates.refetch()}
      >
        {certificates.data === null ? (
          <p className="notice">{SNAPSHOTS_UNAVAILABLE}</p>
        ) : rows.length > 0 ? (
          <ol className="watch-list">
            {rows.slice(0, CERT_ROWS).map((certificate) => (
              <CertificateRow key={certificate.target_id} certificate={certificate} warningDays={warningDays} />
            ))}
          </ol>
        ) : (
          <p className="note">Brak sprawdzonych certyfikatów. Kontrola działa dla celów HTTPS.</p>
        )}
      </QueryState>
    </section>
  );
}

export function ChangeWatch() {
  const changes = useChanges({ limit: CHANGE_ROWS });

  return (
    <section className="watch" aria-labelledby="changes-title">
      <div className="section-head">
        <h2 id="changes-title">Ostatnie zmiany</h2>
      </div>
      <QueryState
        loading={changes.isPending}
        error={changes.isError ? changes.error : null}
        onRetry={() => void changes.refetch()}
      >
        {changes.data === null ? (
          <p className="notice">{SNAPSHOTS_UNAVAILABLE}</p>
        ) : changes.data && changes.data.length > 0 ? (
          <ol className="watch-list">
            {changes.data.map((change) => (
              <li key={change.id} className={`watch-row is-kind-${change.kind}`}>
                <span className="watch-value">{KIND_LABEL[change.kind]}</span>
                <div className="watch-main">
                  <Link to={kindLink(change.target_id, change.kind)}>{change.target_name}</Link>
                  <span className="watch-detail">{changeSummary(change)}</span>
                </div>
                <time dateTime={change.captured_at} className="note">
                  {formatAgo(change.captured_at)}
                </time>
              </li>
            ))}
          </ol>
        ) : (
          <p className="note">Kontrole okresowe nie wykryły jeszcze żadnej zmiany.</p>
        )}
      </QueryState>
    </section>
  );
}
