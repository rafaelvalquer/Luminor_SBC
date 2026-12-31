import type { ReactNode } from "react";
import { request } from "../../../src/api";
import type { Access } from "../../../src/resources";
import { DataTable, Gauge, MetricCard, Panel, ResourceState, Stale, Status, Timeline, type Tone } from "../design/operations";
import { collectLinux, collectMedia, collectSIP, cpuUsage, useSample } from "./collectors";
import { Icon } from "../design/icon";
import "./dashboard.css";

const integer = new Intl.NumberFormat("pt-BR");
const size = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const names: Record<string, string> = {
  "luminor-sbc-signaling.service": "OpenSIPS", "luminor-sbc-media.service": "RTPengine",
  "luminor-sbc-media-standard.service": "RTPengine Standard",
  "luminor-sbc-media-rc2@reference.service": "RC.2 Standard",
  "luminor-sbc-media-rc2@optimized.service": "RC.2 Luminor Optimized",
};
const processes: Record<string, string> = { running: "Em execução", stopped: "Parado" };
const healthLabels: Record<string, { text: string; tone: Tone }> = {
  healthy: { text: "Saudável", tone: "success" }, degraded: { text: "Degradado", tone: "warning" },
  unavailable: { text: "Indisponível", tone: "danger" },
};
const eventLabels: Record<string, string> = {
  state_observed: "Estado observado", unit_restarted: "Unidade reiniciada", node_restarted: "Nó reiniciado", observation_gap: "Lacuna de observação",
};

type HealthRow = { unit: string; process: string; functional: string; assessment?: { state: string } };
type HealthEvent = { kind: string; unit?: string; observed_at: string };
type Incident = { id: string; unit: string; severity: string; status: string; last_occurrence_at: string };
type Availability = { unit: string; from?: string; through?: string; available_ms: number; unavailable_ms: number; unknown_ms: number };
type Health = { observed_at?: string; components: HealthRow[]; history: HealthEvent[]; stale: boolean;
  transcoding?: { components: HealthRow[]; history?: HealthEvent[] };
  standard_media?: { components: HealthRow[]; history: HealthEvent[] };
  operations?: { node?: string; observed_at?: string; incidents: Incident[]; availability: Availability[]; storage_available: boolean; incidents_truncated: boolean } };

async function collectHealth(token: string, signal: AbortSignal) {
  const result = await request<Health>("/system/health/history", { token, signal });
  if (!Array.isArray(result.components) || !Array.isArray(result.history) || typeof result.stale !== "boolean") {
    throw new Error("Histórico de saúde inválido");
  }
  return result;
}

function StatsState({ state, observed }: { state: "loading" | "ready" | "unavailable" | "unauthorized"; observed?: string }) {
  if (state === "ready") return null;
  if (observed && state === "unavailable") return <Stale observedAt={observed} />;
  return <ResourceState state={state} />;
}

function Observation({ source, time }: { source: string; time?: string }) {
  return <span className="v2-observation">{source}{time && <> · <time dateTime={time}>
    {new Date(time).toLocaleTimeString("pt-BR")}</time></>}</span>;
}

function mib(bytes: number) {
  return `${size.format(bytes / 1_048_576)} MiB`;
}

function Bars({ type, items }: { type: string; items: readonly { label: string; value: number }[] }) {
  const maximum = Math.max(1, ...items.map((item) => item.value));
  return <ul className="v2-bars" aria-label={type}>
    {items.map(({ label, value }) => <li key={label}>
      <span>{label}</span><span className="v2-bar-track" aria-hidden="true"><span style={{ width: `${value / maximum * 100}%` }} /></span>
      <strong>{integer.format(value)}</strong>
    </li>)}
  </ul>;
}

function Trend({ label, values, max }: { label: string; values: readonly number[]; max?: number }) {
  if (values.length < 2) return null;
  const scale = max ?? Math.max(1, ...values);
  return <div className="v2-trend">
    <p>{label}</p>
    <small className="muted">{values.length} amostras nesta aba · mín. {integer.format(Math.min(...values))} · máx. {integer.format(Math.max(...values))}</small>
    <ul aria-label={label}>{values.map((value, index) => <li key={index} aria-label={`Amostra ${index + 1}: ${value}`}>
      <span aria-hidden="true" title={`${value}`} style={{ height: `${100 * value / scale}%` }} />
    </li>)}</ul>
  </div>;
}

function availabilityTime(ms: number) {
  return `${size.format(ms / 1000)} s`;
}

export function Dashboard({ access, refresh, role, engineStatus }: {
  access: Access; refresh: number; role: string; engineStatus: ReactNode;
}) {
  const canCollectResources = role === "admin" || role === "operator";
  const media = useSample(access, collectMedia, refresh, canCollectResources);
  const resources = useSample(access, collectLinux, refresh, canCollectResources);
  const sip = useSample(access, collectSIP, refresh);
  const health = useSample(access, collectHealth, refresh);
  const recentMedia = media.points.at(-1);
  const recentLinux = resources.points.at(-1);
  const recentSIP = sip.points.at(-1);
  const recentHealth = health.points.at(-1);
  const operations = recentHealth?.data.operations;
  const recentEvents = [
    ...(recentHealth?.data.history ?? []),
    ...(recentHealth?.data.transcoding?.history?.filter((event) => event.unit) ?? []),
    ...(recentHealth?.data.standard_media?.history?.filter((event) => event.unit) ?? []),
  ].filter((event) => event.kind in eventLabels)
    .sort((left, right) => Date.parse(right.observed_at) - Date.parse(left.observed_at))
    .slice(0, 5);
  const usage = cpuUsage(resources.points.at(-2)?.data.cpu, recentLinux?.data.cpu);
  const fullSessions = media.points.filter((point) => !point.data.partial).map((point) => point.data.sessions);

  const staleMedia = recentMedia && media.status !== "ready";
  const unavailable = media.status === "unauthorized" ? "Acesso restrito" :
    media.status === "loading" ? "Carregando…" : "Indisponível";
  const missingSeries = recentMedia?.data.source === "Inventário RTPengine" ? "Indisponível no inventário" : unavailable;
  const healthTime = recentHealth?.data.observed_at ?? recentHealth?.observed;
  const healthSource = recentHealth?.data.observed_at ? "Sonda" : "Recepção";
  const mediaBadge = (name: "media" | "routing" | "traffic", value?: number) => staleMedia && value !== undefined ?
    <Status tone="warning">Desatualizado</Status> : <Icon name={name} />;

  return <div className="stack v2-dashboard">
    <nav className="v2-shortcuts" aria-label="Acesso rápido">
      {canCollectResources && <>
        <a href="#/calls"><Icon name="calls" />Investigar chamada</a>
        <a href="#/configuration"><Icon name="configuration" />Trunks SIP</a>
        <a href="#/routing"><Icon name="routing" />Rotas</a>
      </>}
      <a href="#/health"><Icon name="health" />Diagnóstico de saúde</a>
      {role === "admin" && <a href="#/packet-capture"><Icon name="packet-capture" />Capturar pacotes</a>}
    </nav>
    <div className="v2-metric-grid">
      <MetricCard label="Sessões de mídia" state={mediaBadge("media", recentMedia?.data.sessions)}
        value={recentMedia ? `${recentMedia.data.partial ? "≥ " : ""}${integer.format(recentMedia.data.sessions)}` : "—"}
        description={recentMedia ? recentMedia.data.partial ? "Contagem parcial de sessões RTP" : "Sessões RTP observadas" : unavailable} />
      <MetricCard label="Transcodificação" state={mediaBadge("routing", recentMedia?.data.transcoding)}
        value={recentMedia?.data.transcoding === undefined ? "—" : integer.format(recentMedia.data.transcoding)}
        description={recentMedia?.data.transcoding === undefined ? missingSeries : "Fluxos de mídia em conversão"} />
      <MetricCard label="Tráfego de mídia" state={mediaBadge("traffic", recentMedia?.data.packetsPerSecond)}
        value={recentMedia?.data.packetsPerSecond === undefined ? "—" : integer.format(recentMedia.data.packetsPerSecond)}
        description={recentMedia?.data.packetsPerSecond === undefined ? missingSeries : "Pacotes por segundo"} />
      <MetricCard label="Chamadas ativas" state={<Icon name="calls" />} value="—"
        description="Contagem de chamadas lógicas indisponível" />
    </div>
    <div className="v2-source-row">
      <Observation source={recentMedia?.data.source ?? "RTPengine"} time={recentMedia?.observed} />
      <span>Coleta a cada 15 s com a aba visível</span>
    </div>
    <div className="v2-dashboard-columns">
      <Panel title="Saúde operacional" actions={recentHealth && <Observation source={healthSource} time={healthTime} />}>
        <StatsState state={health.status} observed={recentHealth?.observed} />
        {!recentHealth ? engineStatus : <>
          {recentHealth.data.stale && <Stale label="Coleta desatualizada" observedAt={recentHealth.data.observed_at} />}
          <DataTable label="Saúde por componente" rows={[
            ...recentHealth.data.components,
            ...(recentHealth.data.transcoding?.components ?? []),
            ...(recentHealth.data.standard_media?.components ?? []),
          ]}
            rowKey={(component) => component.unit} columns={[
              { id: "name", label: "Componente", cell: (component) => names[component.unit] ?? component.unit },
              { id: "process", label: "Processo", cell: (component) => processes[component.process] ?? "Desconhecido" },
              { id: "functional", label: "Última sonda", cell: (component) => {
                const label = healthLabels[component.functional];
                return <Status tone={label?.tone}>{label?.text ?? "Desconhecido"}</Status>;
              } },
              { id: "assessment", label: "Classificação", cell: (component) =>
                healthLabels[component.assessment?.state ?? ""]?.text ?? "Desconhecido" },
            ]} />
        </>}
      </Panel>
      <Panel title="Recursos do sistema" actions={<Observation source="Linux" time={recentLinux?.observed} />}>
        <StatsState state={resources.status} observed={recentLinux?.observed} />
        {recentLinux && <>
          <Gauge label="Memória usada" value={recentLinux.data.used} max={recentLinux.data.total}
            display={`${mib(recentLinux.data.used)} / ${mib(recentLinux.data.total)}`} />
          {usage === null ? <p className="muted">CPU aguardando duas amostras consecutivas válidas.</p> :
            <Gauge label="CPU ocupada" value={usage} max={100} display={`${usage}%`} />}
        </>}
      </Panel>
    </div>
    <div className="v2-dashboard-columns">
      <Panel title="Respostas de transações SIP" actions={<Observation source="OpenSIPS" time={recentSIP?.observed} />}>
        <StatsState state={sip.status} observed={recentSIP?.observed} />
        {recentSIP && <>
          <Bars type="Transações SIP por classe de resposta" items={recentSIP.data.map((item) => ({ label: item.label, value: item.count }))} />
          <p className="muted">Contadores acumulados reportados pelo OpenSIPS</p>
        </>}
      </Panel>
      <Panel title="Eventos de disponibilidade" actions={<Observation source="Últimos 5 · Saúde" time={healthTime} />}>
        {recentHealth?.data.stale && <Status tone="warning">Histórico desatualizado</Status>}
        <StatsState state={health.status} observed={recentHealth?.observed} />
        {recentHealth && <Timeline entries={recentEvents
          .map((item, index) => ({ id: `${item.observed_at}-${index}`, time: item.observed_at,
            title: eventLabels[item.kind], detail: item.unit ? names[item.unit] ?? item.unit : undefined, tone: "info" }))} />}
      </Panel>
    </div>
    {(fullSessions.length > 1 || resources.points.length > 1) && <Panel title="Histórico desta aba">
      <div className="v2-trends">
        <Trend label="Sessões RTP · coletas completas" values={fullSessions} />
        <Trend label="Memória ocupada em %" max={100} values={resources.points.map(({ data }) => Math.round(data.used / data.total * 100))} />
        <Trend label="CPU ocupada em %" max={100} values={resources.points.slice(1).flatMap(({ data }, index) => {
          const value = cpuUsage(resources.points[index].data.cpu, data.cpu);
          return value === null ? [] : [value];
        })} />
      </div>
      <small className="muted">Até 12 amostras por fonte, em ordem de coleta. Leituras incompletas ou indisponíveis são omitidas.</small>
    </Panel>}
    {operations && <div className="v2-dashboard-columns">
      <Panel title="Incidentes reportados" actions={<Observation source={operations.node ?? "Últimos 5 · Saúde"} time={operations.observed_at} />}>
        {(recentHealth?.data.stale || health.status !== "ready") && <Status tone="warning">Histórico desatualizado</Status>}
        {!operations.storage_available && <Stale label="Persistência de incidentes indisponível" />}
        {operations.incidents_truncated && <p className="muted">Histórico limitado pela retenção da API.</p>}
        <Timeline entries={operations.incidents.slice().sort((a, b) =>
          Date.parse(b.last_occurrence_at) - Date.parse(a.last_occurrence_at)).slice(0, 5).map((incident) => ({
          id: incident.id, time: incident.last_occurrence_at,
          title: incident.status === "open" ? "Incidente aberto" : incident.status === "resolved" ? "Incidente resolvido" :
            incident.status === "dismissed" ? "Incidente fora de escopo" : "Estado desconhecido",
          tone: incident.status === "dismissed" ? "info" : incident.status === "resolved" ? "success" : incident.severity === "critical" ? "danger" : "warning", detail: names[incident.unit] ?? incident.unit,
        }))} />
      </Panel>
      <Panel title="Disponibilidade observada" actions={<Observation source={operations.node ?? "Saúde"} time={operations.observed_at} />}>
        {(recentHealth?.data.stale || health.status !== "ready") && <Status tone="warning">Histórico desatualizado</Status>}
        <DataTable label="Tempo observado por serviço" rows={operations.availability}
        rowKey={(row) => row.unit} columns={[
          { id: "unit", label: "Serviço", cell: (row) => <>{names[row.unit] ?? row.unit}
            {row.from && row.through && <div className="muted"><small>{new Date(row.from).toLocaleString("pt-BR")} até {new Date(row.through).toLocaleString("pt-BR")}</small></div>}</> },
          { id: "up", label: "Disponível", cell: (row) => availabilityTime(row.available_ms) },
          { id: "down", label: "Indisponível", cell: (row) => availabilityTime(row.unavailable_ms) },
          { id: "unknown", label: "Desconhecido", cell: (row) => availabilityTime(row.unknown_ms) },
        ]} /></Panel>
    </div>}
  </div>;
}
