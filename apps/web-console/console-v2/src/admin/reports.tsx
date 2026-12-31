import { useState, type FormEvent } from "react";
import { Data, useResource, type Access } from "../../../src/resources";
import { Button, DateRange, Field, Pagination } from "../design/controls";
import { DataTable, Notice, Panel } from "../design/operations";
import "./admin.css";

type CallRow = { identity: { node: string; boot: string; logical_call: string }; search_started_us: number;
  overview: { state: string; final_sip_code: number | null; billable_us: number | null } };
type CallPage = { calls: CallRow[]; next: string };
const day = 86_400_000;
const utcTime = new Intl.DateTimeFormat("pt-BR", { timeZone: "UTC", dateStyle: "short", timeStyle: "medium" });
const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 3 });
const outcome: Record<string, string> = { answered: "Atendida", failed: "Falhou", started: "Iniciada", completed: "Concluída",
  ended: "Encerrada", canceled: "Cancelada", establishing: "Em estabelecimento", progressing: "Em progresso", unknown: "Desconhecido" };

function Result({ access, query }: { access: Access; query: string }) {
  const [cursors, setCursors] = useState<string[]>([]);
  const filters = new URLSearchParams(query);
  const cursor = cursors.at(-1);
  const page = useResource<CallPage>(access, `/call-intelligence/calls?${query}${cursor ? `&after=${encodeURIComponent(cursor)}` : ""}`);
  return <>
    <div className="v2-report-query">
      <strong>Filtros aplicados · UTC</strong>
      <span>{utcTime.format(new Date(filters.get("from")!))} até {utcTime.format(new Date(filters.get("to")!))} (fim exclusivo)</span>
      <span>Nó · {filters.get("node") ?? "Todos"} · SIP final · {filters.get("final_sip_code") ?? "Todos"}</span>
    </div>
    <Data resource={page}>{(data) => <>
    <DataTable label="Registros de chamadas no período" rows={data.calls} rowKey={(row) =>
      `${row.identity.node}:${row.identity.boot}:${row.identity.logical_call}`} columns={[
      { id: "time", label: "Início (UTC)", cell: (row) => utcTime.format(new Date(row.search_started_us / 1000)) },
      { id: "node", label: "Nó", cell: (row) => row.identity.node },
      { id: "identity", label: "Chamada", cell: (row) => <code title={row.identity.logical_call}>{row.identity.logical_call.slice(0, 12)}</code> },
      { id: "outcome", label: "Estado", cell: (row) => outcome[row.overview.state] ?? row.overview.state },
      { id: "sip", label: "SIP final", cell: (row) => row.overview.final_sip_code ?? "—" },
      { id: "duration", label: "Duração faturável", cell: (row) => row.overview.billable_us === null ? "—" :
        `${number.format(row.overview.billable_us / 1_000_000)} s` },
    ]} />
    <Pagination previous={cursor ? () => setCursors(cursors.slice(0, -1)) : undefined}
      next={data.next ? () => setCursors([...cursors, data.next]) : undefined}>
      <strong>Página {cursors.length + 1}</strong>
      <span>{data.calls.length} {data.calls.length === 1 ? "registro" : "registros"} nesta página</span>
    </Pagination>
    </>}</Data>
  </>;
}

export function Reports({ access }: { access: Access }) {
  const [range, setRange] = useState(() => {
    const today = new Date().toISOString().slice(0, 10);
    return { from: today, to: today };
  });
  const [query, setQuery] = useState<{ filters: string; request: number }>();
  const [error, setError] = useState("");
  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const start = Date.parse(`${range.from}T00:00:00Z`);
    const end = Date.parse(`${range.to}T00:00:00Z`) + day;
    if (!Number.isFinite(start) || !Number.isFinite(end) || start >= end || end - start > 31 * day) {
      setError("Use um período válido de até 31 dias.");
      return;
    }
    const fields = new FormData(event.currentTarget);
    const next = new URLSearchParams({ from: new Date(start).toISOString(), to: new Date(end).toISOString() });
    const node = String(fields.get("node") ?? "").trim();
    const sip = String(fields.get("sip") ?? "").trim();
    if (node) next.set("node", node);
    if (sip) next.set("final_sip_code", sip);
    setError("");
    setQuery((last) => ({ filters: next.toString(), request: (last?.request ?? 0) + 1 }));
  }

  return <Panel title="Registros por período UTC">
    <form className="v2-report-form" onSubmit={search}>
      <DateRange {...range} onChange={(from, to) => setRange({ from, to })} />
      <Field label="Nó" name="node" maxLength={128} />
      <Field label="Código SIP final" name="sip" type="number" min={200} max={699} />
      <Button tone="primary" type="submit">Consultar</Button>
    </form>
    {error && <Notice tone="danger">{error}</Notice>}
    <p className="muted">Selecione até 31 dias em UTC, incluindo o último dia. A consulta exibe apenas registros retidos, sem total global.
      Para investigar ou exportar CSV, use <a href="#/calls">Chamadas e CDRs</a>.</p>
    {query && <Result key={query.request} access={access} query={query.filters} />}
  </Panel>;
}
