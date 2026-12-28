import { useState } from "react";
import type {
  ContentData,
  DnsData,
  DnsRecordType,
  HeadersData,
  SecurityHeader,
  Snapshot,
  SslData,
  WhoisData,
} from "../api/types";
import { formatDate, formatDateTime } from "../lib/format";
import {
  certSeverity,
  diffLineKind,
  formatDaysLeft,
  previousScreenshot,
  splitFieldChange,
} from "../lib/snapshots";

const DAY_MS = 86_400_000;
const EXCERPT = 600;
const DNS_TYPES: DnsRecordType[] = ["A", "AAAA", "CNAME", "MX", "NS", "TXT"];
const HEADER_LABEL: Record<SecurityHeader, string> = {
  "strict-transport-security": "Strict-Transport-Security",
  "content-security-policy": "Content-Security-Policy",
  "x-frame-options": "X-Frame-Options",
  "x-content-type-options": "X-Content-Type-Options",
  "referrer-policy": "Referrer-Policy",
  server: "Server",
};

function SslView({ data, warningDays }: { data: SslData; warningDays: number }) {
  const daysLeft = Math.floor((new Date(data.not_after).getTime() - Date.now()) / DAY_MS);
  const severity = certSeverity(daysLeft, warningDays);
  return (
    <dl className="facts">
      <div>
        <dt>Ważny do</dt>
        <dd className={`cert is-${severity}`}>
          {formatDate(data.not_after)} ({formatDaysLeft(daysLeft)})
        </dd>
      </div>
      <div>
        <dt>Zaufanie</dt>
        <dd className={data.trusted ? undefined : "cert is-expired"}>
          {data.trusted ? "Zaufany" : `Niezaufany${data.verify_error ? `: ${data.verify_error}` : ""}`}
        </dd>
      </div>
      <div>
        <dt>Wystawca</dt>
        <dd className="is-text">{data.issuer}</dd>
      </div>
      <div>
        <dt>Podmiot</dt>
        <dd className="is-text">{data.subject}</dd>
      </div>
      <div>
        <dt>Nazwy (SAN)</dt>
        <dd className="is-text">{data.san.join(", ") || "brak"}</dd>
      </div>
      <div>
        <dt>Ważny od</dt>
        <dd>{formatDate(data.not_before)}</dd>
      </div>
    </dl>
  );
}

function HeadersView({ data }: { data: HeadersData }) {
  return (
    <div className="table-wrap">
      <table className="kv-table">
        <caption className="note">
          Kod odpowiedzi {data.status_code}, brakujące nagłówki bezpieczeństwa: {data.missing.length}
        </caption>
        <tbody>
          {(Object.keys(HEADER_LABEL) as SecurityHeader[]).map((name) => {
            const value = data.headers[name] ?? null;
            const missing = value === null && name !== "server";
            return (
              <tr key={name} className={missing ? "is-missing" : undefined}>
                <th scope="row">{HEADER_LABEL[name]}</th>
                <td className="is-code">{value ?? (missing ? "brak" : "nie podano")}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ContentView({ data }: { data: ContentData }) {
  const excerpt = data.text.length > EXCERPT ? `${data.text.slice(0, EXCERPT)}…` : data.text;
  return (
    <div className="content-view">
      <p className="note">
        Kod odpowiedzi {data.status_code}, rozmiar strony {data.length.toLocaleString("pl-PL")} B
        {data.truncated ? ", tekst ucięty do 100 000 znaków" : ""}
      </p>
      <blockquote className="page-text">{excerpt || "Strona nie ma widocznego tekstu."}</blockquote>
    </div>
  );
}

function DnsView({ data }: { data: DnsData }) {
  return (
    <div className="table-wrap">
      <table className="kv-table">
        <caption className="note">Rekordy domeny {data.domain}</caption>
        <tbody>
          {DNS_TYPES.map((type) => (
            <tr key={type}>
              <th scope="row">{type}</th>
              <td className="is-code">
                {data.records[type]?.length ? (
                  data.records[type].map((value) => <div key={value}>{value}</div>)
                ) : (
                  <span className="note">brak</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function WhoisView({ data }: { data: WhoisData }) {
  return (
    <dl className="facts">
      <div>
        <dt>Domena</dt>
        <dd className="is-text">{data.domain}</dd>
      </div>
      <div>
        <dt>Rejestrator</dt>
        <dd className="is-text">{data.registrar ?? "brak"}</dd>
      </div>
      <div>
        <dt>Zarejestrowana</dt>
        <dd>{formatDate(data.creation_date)}</dd>
      </div>
      <div>
        <dt>Wygasa</dt>
        <dd>{formatDate(data.expiration_date)}</dd>
      </div>
      <div>
        <dt>Serwery NS</dt>
        <dd className="is-text">{data.name_servers.join(", ") || "brak"}</dd>
      </div>
    </dl>
  );
}

/** Stan z migawki w czytelnej postaci; zrzuty pokazuje galeria. */
export function SnapshotData({ snapshot, warningDays }: { snapshot: Snapshot; warningDays: number }) {
  if (!snapshot.data) return null;
  switch (snapshot.kind) {
    case "ssl":
      return <SslView data={snapshot.data} warningDays={warningDays} />;
    case "headers":
      return <HeadersView data={snapshot.data} />;
    case "content":
      return <ContentView data={snapshot.data} />;
    case "dns":
      return <DnsView data={snapshot.data} />;
    case "whois":
      return <WhoisView data={snapshot.data} />;
    case "screenshot":
      return null;
  }
}

/** Opis zmiany: diff treści z kolorami albo tabela „pole: przed → po”. */
export function ChangeLines({ snapshot }: { snapshot: Pick<Snapshot, "kind" | "changes"> }) {
  if (snapshot.kind === "content") {
    return (
      <pre className="diff" aria-label="Różnice w treści">
        {snapshot.changes.map((line, index) => (
          <span key={index} className={`diff-line is-${diffLineKind(line)}`}>
            {line}
            {"\n"}
          </span>
        ))}
      </pre>
    );
  }
  const rows = snapshot.changes.map((line) => ({ line, parts: splitFieldChange(line) }));
  return (
    <div className="table-wrap">
      <table className="change-table">
        <thead>
          <tr>
            <th scope="col">Pole</th>
            <th scope="col">Przed</th>
            <th scope="col">Po</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ line, parts }, index) =>
            parts ? (
              <tr key={index}>
                <th scope="row">{parts.field}</th>
                <td className="is-code is-before">{parts.before}</td>
                <td className="is-code is-after">{parts.after}</td>
              </tr>
            ) : (
              <tr key={index}>
                <td colSpan={3}>{line}</td>
              </tr>
            ),
          )}
        </tbody>
      </table>
    </div>
  );
}

type CompareMode = "side" | "diff";

/** Galeria zrzutów celu i porównanie wybranego z poprzednim udanym. */
export function ScreenshotGallery({ screenshots, threshold }: { screenshots: Snapshot[]; threshold: number }) {
  const shots = screenshots.filter((item) => item.kind === "screenshot" && item.ok && item.data);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [mode, setMode] = useState<CompareMode>("side");
  const selected = shots.find((item) => item.id === selectedId) ?? shots[0];

  if (!selected || selected.kind !== "screenshot" || !selected.data) {
    return <p className="note">Nie ma jeszcze udanego zrzutu ekranu.</p>;
  }
  const before = previousScreenshot(shots, selected.id);
  const beforeData = before?.kind === "screenshot" ? before.data : null;
  const percent = selected.data.diff_percent;

  return (
    <div className="gallery">
      <div className="section-head">
        <p className="compare-caption">
          <strong>{formatDateTime(selected.captured_at)}</strong>
          {percent === null
            ? " – pierwszy zrzut celu, bez porównania"
            : ` – różnica ${percent.toLocaleString("pl-PL")} % (próg zmiany ${threshold.toLocaleString("pl-PL")} %)`}
        </p>
        {beforeData && (
          <div className="range" role="group" aria-label="Sposób porównania">
            <button type="button" aria-pressed={mode === "side"} onClick={() => setMode("side")}>
              Obok siebie
            </button>
            <button type="button" aria-pressed={mode === "diff"} onClick={() => setMode("diff")}>
              Obraz różnicy
            </button>
          </div>
        )}
      </div>

      {beforeData && mode === "side" ? (
        <div className="compare">
          <figure>
            <img src={beforeData.image_url} alt={`Zrzut przed zmianą, ${formatDateTime(before!.captured_at)}`} />
            <figcaption className="note">Przed: {formatDateTime(before!.captured_at)}</figcaption>
          </figure>
          <figure>
            <img src={selected.data.image_url} alt={`Zrzut po zmianie, ${formatDateTime(selected.captured_at)}`} />
            <figcaption className="note">Po: {formatDateTime(selected.captured_at)}</figcaption>
          </figure>
        </div>
      ) : beforeData && selected.data.diff_url ? (
        <figure className="compare-single">
          <img src={selected.data.diff_url} alt="Obraz różnicy: zmienione piksele zaznaczone kolorem" />
          <figcaption className="note">Zmienione piksele względem zrzutu z {formatDateTime(before!.captured_at)}</figcaption>
        </figure>
      ) : (
        <figure className="compare-single">
          <img src={selected.data.image_url} alt={`Zrzut z ${formatDateTime(selected.captured_at)}`} />
          {beforeData && <figcaption className="note">Obrazu różnicy brak.</figcaption>}
        </figure>
      )}

      <ol className="thumbs" aria-label="Zrzuty, od najnowszego">
        {shots.map((shot) =>
          shot.kind === "screenshot" && shot.data ? (
            <li key={shot.id}>
              <button
                type="button"
                className={shot.changed ? "thumb is-changed" : "thumb"}
                aria-pressed={shot.id === selected.id}
                onClick={() => setSelectedId(shot.id)}
              >
                <img src={shot.data.image_url} alt="" loading="lazy" />
                <span>
                  {formatDateTime(shot.captured_at)}
                  {shot.changed ? ", zmiana" : ""}
                </span>
              </button>
            </li>
          ) : null,
        )}
      </ol>
    </div>
  );
}
