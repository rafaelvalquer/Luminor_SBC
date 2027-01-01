import { useEffect, useState } from "react";
import { Data, useResource, type Access } from "../../../src/resources";
import { HealthIntelligence, healthComponentLabel, healthEvidenceLabel } from "../../../src/health-intelligence";
import { DataTable, MetricCard, Panel, Status, type Tone } from "../design/operations";
import type { Overview } from "../dashboard/overview-data";

type Event = { kind: string; unit?: string; observed_at: string; reason: string };
type History = { stale: boolean; history: Event[]; history_truncated: boolean;
  standard_media?: { history: Event[]; history_truncated: boolean };
  transcoding?: { history: Event[]; history_truncated: boolean };
  operations?: { storage_available: boolean; incidents_truncated: boolean; incidents: { status: string }[] } };
const state: Record<string, [string, Tone]> = { healthy: ["Saudável", "success"], degraded: ["Degradado", "warning"], unavailable: ["Indisponível", "danger"], disabled: ["Desabilitado", "unknown"], unknown: ["Desconhecido", "unknown"] };
const process: Record<string, string> = { running: "Em execução", stopped: "Parado", unknown: "Desconhecido" };
const probe: Record<string, string> = { responding: "Respondendo", failed: "Sem resposta", disabled: "Desabilitada", unknown: "Desconhecida" };
const eventName: Record<string, string> = { state_observed: "Estado observado", unit_restarted: "Serviço reiniciado", node_restarted: "Nó reiniciado", observation_gap: "Lacuna de observação" };
function date(value?: string) { const d = new Date(value ?? ""); return Number.isFinite(d.getTime()) ? d.toLocaleString("pt-BR") : "Indisponível"; }

export function HealthDashboard({ access, refresh }: { access: Access; refresh: number }) {
  const [tick, setTick] = useState(0);
  useEffect(() => { const timer = window.setInterval(() => { if (!document.hidden) setTick((value) => value + 1); }, 15_000); return () => window.clearInterval(timer); }, []);
  const generation = refresh * 1_000_000 + tick;
  const overview = useResource<Overview>(access, "/system/overview", generation);
  const history = useResource<History>(access, "/system/health/history", generation);
  const [details, setDetails] = useState(false);
  const [selectedId, setSelected] = useState<string | null>(null);
  const [now, setNow] = useState(Date.now());
  const current = overview && "data" in overview ? overview.data : undefined;
  const snapshot = history && "data" in history ? history.data : undefined;
  const sampleTime = Date.parse(current?.sampled_at ?? "");
  useEffect(() => {
    const updateClock = () => setNow(Date.now());
    updateClock();
    const timer = window.setInterval(updateClock, 5000);
    return () => window.clearInterval(timer);
  }, [sampleTime]);
  const fresh = Number.isFinite(sampleTime) && now - sampleTime >= 0 && now - sampleTime <= 30_000;
  const rows = Array.isArray(current?.health) ? current.health : [];
  const selected = rows.find((row) => row.id === selectedId);
  const failures = rows.filter((row) => row.health === "degraded" || row.health === "unavailable");
  const unknown = rows.some((row) => !["healthy", "degraded", "unavailable", "disabled"].includes(row.health));
  const overall = !fresh || !rows.length ? "Desconhecido" : failures.length ? "Atenção" : unknown ? "Parcial" : "Saudável";
  const incidents = snapshot?.operations?.incidents?.filter((item) => item.status === "open");
  const events = snapshot ? [...(snapshot.history ?? []), ...(snapshot.standard_media?.history ?? []), ...(snapshot.transcoding?.history ?? [])]
    .filter((event, index, all) => Number.isFinite(Date.parse(event.observed_at)) && all.findIndex((other) => other.observed_at === event.observed_at && other.kind === event.kind && other.unit === event.unit && other.reason === event.reason) === index)
    .sort((a, b) => Date.parse(b.observed_at) - Date.parse(a.observed_at)).slice(0, 8) : [];
  return <div className="stack v2-health-dashboard">
    <p className="muted">Estado atual dos serviços e histórico dos componentes monitorados. Processo e sonda são observações distintas.</p>
    <div className="v2-health-metrics">
      <MetricCard label="Estado geral" value={overall} description="Componentes da última coleta" />
      <MetricCard label="Serviços com atenção" value={fresh && rows.length ? failures.length : "—"} description="Degradados ou indisponíveis" />
      <MetricCard label="Incidentes abertos" value={incidents ? incidents.length : "—"} description={snapshot?.stale ? "Última observação desatualizada" : "Incidentes observados"} />
      <MetricCard label="Última coleta válida" value={date(current?.sampled_at)} description="Fonte: Visão Geral" />
    </div>
    <Data resource={overview}>{() => <>
      {!fresh && <p role="status">A coleta da Visão Geral está desatualizada ou sem horário válido. Os dados não representam necessariamente o estado atual.</p>}
      <Panel title="Precisa de atenção">
        {!fresh || !rows.length ? <p>Estado atual indisponível.</p> : failures.length ? <ul>{failures.map((row) => <li key={row.id}>
          {row.label} · {state[row.health]?.[0] ?? "Desconhecido"} <button type="button" onClick={() => setSelected(row.id)}>Ver detalhes</button>
        </li>)}</ul> : <p>{unknown ? "Nenhuma falha observada; há componentes com estado desconhecido." : "Nenhum componente monitorado apresenta falha ou degradação."}</p>}
      </Panel>
      <Panel title="Saúde dos serviços">
        <DataTable label="Saúde dos serviços" rows={rows} rowKey={(row) => row.id} columns={[
          { id: "service", label: "Serviço", cell: (row) => row.label },
          { id: "process", label: "Processo", cell: (row) => process[row.process] ?? "Desconhecido" },
          { id: "probe", label: "Resposta funcional", cell: (row) => probe[row.probe] ?? "Desconhecida" },
          { id: "health", label: "Saúde", cell: (row) => <Status tone={state[row.health]?.[1] ?? "unknown"}>{state[row.health]?.[0] ?? "Desconhecido"}</Status> },
          { id: "details", label: "Detalhes", cell: (row) => <button type="button" onClick={() => setSelected(row.id)}>Abrir {row.label}</button> },
        ]} />
      </Panel>
      {selected && <Panel title={`Detalhes · ${selected.label}`} actions={<button type="button" onClick={() => setSelected(null)}>Fechar</button>}>
        <p>Processo: {process[selected.process] ?? "Desconhecido"} · Resposta funcional: {probe[selected.probe] ?? "Desconhecida"} · Saúde: {state[selected.health]?.[0] ?? "Desconhecido"}</p>
        <p className="muted">Observação da Visão Geral: {date(current?.sampled_at)}. O histórico detalhado depende da cobertura do componente.</p>
        <p>O histórico por serviço depende da cobertura da fonte; consulte o histórico detalhado abaixo.</p>
      </Panel>}
    </>}</Data>
    <Panel title="Acontecimentos recentes">
      <Data resource={history}>{(data) => <>
        {data.stale && <p role="status">Histórico desatualizado; os eventos permanecem disponíveis para consulta.</p>}
        {data.operations && !data.operations.storage_available && <p role="status">Persistência dos incidentes indisponível; a contagem corresponde ao que foi observado.</p>}
        {(data.history_truncated || data.standard_media?.history_truncated || data.transcoding?.history_truncated || data.operations?.incidents_truncated) && <p role="status">Histórico ou incidentes com retenção limitada.</p>}
        {events.length ? <ol className="v2-health-events">{events.map((event, index) => <li key={`${event.observed_at}:${event.unit}:${index}`}>
          <time dateTime={event.observed_at}>{date(event.observed_at)}</time> · {event.unit ? healthComponentLabel(event.unit) : "Nó"} · {eventName[event.kind] ?? event.kind} · {healthEvidenceLabel(event.reason)}
        </li>)}</ol> : <p>Nenhum evento disponível no histórico recebido.</p>}
      </>}</Data>
    </Panel>
    <details open={details} onToggle={(event) => setDetails(event.currentTarget.open)}>
      <summary>Histórico e diagnóstico detalhado</summary>
      {details && <div className="v2-shared stack v2-health"><HealthIntelligence access={access} refresh={refresh} /></div>}
    </details>
  </div>;
}
