import { useId, type ReactNode } from "react";
import { Button } from "./controls";

export type Tone = "success" | "warning" | "danger" | "info" | "unknown";

export function Status({ tone = "unknown", children }: { tone?: Tone; children: ReactNode }) {
  return <span className={`v2-status v2-status--${tone}`}><span aria-hidden="true" />{children}</span>;
}

export function Panel({ title, actions, children }: { title: string; actions?: ReactNode; children: ReactNode }) {
  const id = useId();
  return <section className="v2-panel" aria-labelledby={id}>
    <header><h2 id={id}>{title}</h2>{actions}</header>
    {children}
  </section>;
}

export function MetricCard({ label, value, description, state }: {
  label: string; value: ReactNode; description?: ReactNode; state?: ReactNode;
}) {
  return <Panel title={label} actions={state}>
    <p className="v2-metric">{value}</p>
    {description && <p className="muted">{description}</p>}
  </Panel>;
}

export function HealthStatus({ name, process, functional }: { name: string; process: string; functional: ReactNode }) {
  return <li className="v2-health-row"><strong>{name}</strong>
    <dl><div><dt>Processo</dt><dd>{process}</dd></div><div><dt>Função</dt><dd>{functional}</dd></div></dl>
  </li>;
}

export function Gauge({ label, value, max, display }: { label: string; value: number; max: number; display: string }) {
  return <div className="v2-gauge">
    <div><strong>{label}</strong><span>{display}</span></div>
    {max > 0 && value >= 0 && value <= max && <meter aria-label={label} value={value} max={max} />}
  </div>;
}

export function Stale({ label, observedAt }: { label?: string; observedAt?: string }) {
  return <div className="inline"><Status tone="warning">{label ?? "Dados desatualizados"}</Status>
    {observedAt && <time dateTime={observedAt}>{new Date(observedAt).toLocaleString("pt-BR")}</time>}
  </div>;
}

export function Notice({ tone = "info", children }: { tone?: Tone; children: ReactNode }) {
  return <div className={`v2-notice v2-status--${tone}`} role={tone === "danger" ? "alert" : "status"}>{children}</div>;
}

export function ResourceState({ state, message, retry }: {
  state: "loading" | "empty" | "error" | "unauthorized" | "unavailable"; message?: string; retry?: () => void;
}) {
  const labels = {
    loading: "Carregando…", empty: "Nenhum registro encontrado", error: "Falha na consulta",
    unauthorized: "Acesso restrito", unavailable: "Fonte indisponível",
  };
  return <div className="v2-state" role={state === "error" ? "alert" : "status"} aria-busy={state === "loading"}>
    {state === "loading" && <span className="v2-skeleton" aria-hidden="true" />}
    <strong>{labels[state]}</strong>
    {message && <p className="muted">{message}</p>}
    {retry && <Button onClick={retry}>Tentar novamente</Button>}
  </div>;
}

export function DataTable<Row>({ label, rows, columns, rowKey }: {
  label: string; rows: readonly Row[]; columns: readonly { id: string; label: string; cell: (row: Row) => ReactNode }[];
  rowKey: (row: Row) => string;
}) {
  if (!rows.length) return <ResourceState state="empty" />;
  return <div className="v2-table-wrap" role="region" aria-label={label} tabIndex={0}>
    <table><caption className="sr-only">{label}</caption>
      <thead><tr>{columns.map((column) => <th key={column.id} scope="col">{column.label}</th>)}</tr></thead>
      <tbody>{rows.map((row) => <tr key={rowKey(row)}>{columns.map((column) =>
        <td key={column.id} data-label={column.label}>{column.cell(row)}</td>)}</tr>)}</tbody>
    </table>
  </div>;
}

export type TimelineEntry = { id: string; time: string; title: string; detail?: ReactNode; tone?: Tone };

export function Timeline({ entries }: { entries: readonly TimelineEntry[] }) {
  if (!entries.length) return <ResourceState state="empty" />;
  return <ol className="v2-timeline">{entries.map((entry) => <li key={entry.id}>
    <time dateTime={entry.time}>{new Date(entry.time).toLocaleString("pt-BR")}</time>
    <Status tone={entry.tone}>{entry.title}</Status>
    {entry.detail && <div>{entry.detail}</div>}
  </li>)}</ol>;
}

export function CodeEditor({ label, value, onChange }: { label: string; value: string; onChange: (value: string) => void }) {
  return <label className="v2-field">{label}<textarea className="v2-code" rows={8} spellCheck={false}
    value={value} onChange={(event) => onChange(event.target.value)} /></label>;
}

export function redactSIP(message: string): string {
  const lines = message.split(/\r?\n/);
  let inHeaders = true;
  let redacting = false;
  return lines.map((line, index) => {
    if (index === 0 || !inHeaders) return line;
    if (!line.trim()) { inHeaders = false; return line; }
    if (/^[ \t]/.test(line)) return redacting ? " [oculto]" : line;
    const sensitive = /^(authorization|proxy-authorization|www-authenticate|proxy-authenticate)\s*:/i.exec(line);
    redacting = !!sensitive;
    return sensitive ? `${sensitive[1]}: [oculto]` : line;
  }).join("\n");
}

export function SIPMessage({ message, label }: { message: string; label: string }) {
  return <pre className="v2-code" aria-label={label} tabIndex={0}>{redactSIP(message)}</pre>;
}

export function Diff({ before, after }: { before: string; after: string }) {
  return <div className="v2-diff"><section><h3>Anterior</h3><pre className="v2-code">{before}</pre></section>
    <section><h3>Atual</h3><pre className="v2-code">{after}</pre></section></div>;
}
