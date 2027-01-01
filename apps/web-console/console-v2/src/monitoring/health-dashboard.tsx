import { useEffect, useState, type Ref } from "react";
import { request } from "../../../src/api";
import type { Access } from "../../../src/resources";
import { HealthHistoryView, healthComponentLabel, healthEvidenceLabel } from "../../../src/health-intelligence";
import { collectOverview, sampleIntervalMs } from "../dashboard/overview-data";
import { useSample } from "../dashboard/collectors";
import { Button, Modal, Select } from "../design/controls";
import { Icon } from "../design/icon";
import { DataTable, MetricCard, Panel, ResourceState, Status, Timeline, type Tone } from "../design/operations";
import { failureSince, healthEventKey, healthPeriods, healthSummary, healthTimeline, type HealthEvent, type HealthService, type History } from "./health-view-model";

const serviceStates: Record<string, [string, Tone]> = {
  healthy: ["Saudável", "success"], degraded: ["Degradado", "warning"], unavailable: ["Indisponível", "danger"],
  disabled: ["Desabilitado", "unknown"], unknown: ["Desconhecido", "unknown"],
};
const processLabels: Record<string, string> = { running: "Em execução", stopped: "Parado", unknown: "Desconhecido" };
const probeLabels: Record<string, string> = { responding: "Respondendo", failed: "Sem resposta", disabled: "Desabilitada", unknown: "Desconhecida" };
const eventLabels: Record<string, string> = {
  state_observed: "Estado observado", unit_restarted: "Serviço reiniciado", node_restarted: "Nó reiniciado", observation_gap: "Lacuna de observação",
};
const overviewStates = {
  healthy: ["Saudável", "success"],
  warning: ["Atenção", "warning"],
  danger: ["Indisponibilidade observada", "danger"],
  partial: ["Parcial", "warning"],
  unknown: ["Desconhecido", "unknown"],
} as const;
const periodOptions = healthPeriods.map(({ value, label }) => ({ value: String(value), label }));
const fullDate = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });
const timeOnly = new Intl.DateTimeFormat("pt-BR", { timeStyle: "medium" });
const dayOnly = new Intl.DateTimeFormat("pt-BR", { dateStyle: "medium" });

function ObservationTime({ value, short }: { value?: string; short?: boolean }) {
  const at = Date.parse(value ?? "");
  if (!Number.isFinite(at) || at <= 0) return <>—</>;
  return <time dateTime={value} title={fullDate.format(at)}>{(short ? timeOnly : fullDate).format(at)}</time>;
}

async function collectHistory(token: string, signal: AbortSignal): Promise<History> {
  const report = await request<History>("/system/health/history", { token, signal });
  if (!report || !Array.isArray(report.history) || !Array.isArray(report.components)) {
    throw new Error("Histórico de saúde inválido");
  }
  return report;
}

function serviceStatus(service: HealthService) {
  const [label, tone] = serviceStates[service.health] ?? serviceStates.unknown;
  return <Status tone={tone}>{label}</Status>;
}

function eventTone(event: HealthEvent): Tone {
  if (event.kind === "observation_gap") return "warning";
  if (event.kind !== "state_observed") return "info";
  return serviceStates[event.assessment?.state ?? event.current ?? ""]?.[1] ?? "unknown";
}

export function HealthDashboard({ access, refresh, headingRef, onRefresh }: {
  access: Access; refresh: number; headingRef: Ref<HTMLHeadingElement>; onRefresh: () => void;
}) {
  const overview = useSample(access, collectOverview, refresh, true, sampleIntervalMs, 1);
  const history = useSample(access, collectHistory, refresh, true, sampleIntervalMs, 1);
  const [selectedId, setSelected] = useState<string | null>(null);
  const [period, setPeriod] = useState("1");
  const [showHistory, setShowHistory] = useState(false);
  const [now, setNow] = useState(Date.now);
  const report = overview.points.at(-1)?.data;
  const snapshot = history.points.at(-1)?.data;
  useEffect(() => {
    function update() { setNow(Date.now()); }
    update();
    const timer = window.setInterval(update, 5000);
    return () => window.clearInterval(timer);
  }, [report?.sampled_at, snapshot?.observed_at]);

  const pending = Boolean(overview.pending || history.pending);
  const summary = healthSummary(report, snapshot, now);
  const current = overview.status === "ready" && summary.fresh;
  const state = current ? summary.overall : "unknown";
  const [label, tone] = overviewStates[state];
  const available = history.status === "ready";
  const incidentCount = available ? summary.openIncidents : undefined;
  const timeline = healthTimeline(snapshot, Number(period), now);
  const selected = summary.rows.find(({ id }) => id === selectedId);
  const failed = current && summary.failed.length > 0;
  const alertDescription =
    !current || !summary.rows.length ? "Sem uma coleta atual dos serviços." :
      state === "healthy" ? "Os serviços observados estão respondendo." : "A cobertura disponível não permite confirmar todos os serviços.";

  return <div className="stack v2-health-dashboard">
    <div className="v2-page-heading v2-health-heading">
      <div><h1 ref={headingRef} tabIndex={-1}>Health Intelligence</h1><p className="muted">Saúde e incidentes do SBC</p></div>
      <div className="v2-health-refresh">
        <span className="muted">Última atualização <ObservationTime value={summary.sampledAt} short /></span>
        <Button aria-busy={pending || undefined} aria-disabled={pending || undefined} onClick={() => { if (!pending) onRefresh(); }}>
          <Icon name="refresh" />Atualizar
        </Button>
      </div>
    </div>
    <section className="v2-health-banner" data-tone={tone} aria-label="Situação operacional">
      <span className="v2-health-glyph"><Icon name={state === "healthy" ? "health-check" : state === "unknown" ? "health" : "health-alert"} /></span>
      <div><strong>{label}{failed && ` · ${summary.failed.length} ${summary.failed.length === 1 ? "serviço com falha" : "serviços com falha"}`}</strong>
        {!failed && <span>{alertDescription}</span>}</div>
      <Status tone={tone}>{current && summary.rows.length ? "Última coleta" : "Coleta não confirmada"}</Status>
    </section>
    <div className="v2-health-metrics">
      <MetricCard label="Estado geral" value={<span data-tone={tone}>{label}</span>}
        state={<span className="v2-health-glyph"><Icon name="health" /></span>} />
      <MetricCard label="Serviços observados" value={current && summary.rows.length ? <span className="v2-health-counts">
        <span data-tone="success">{summary.healthy} saudáveis</span><span aria-hidden="true">/</span>
        <span data-tone={summary.failed.length ? "warning" : "unknown"}>{summary.failed.length} com falha</span>
      </span> : "—"} state={<span className="v2-health-glyph"><Icon name="configuration" /></span>}
        description={!current || !summary.rows.length ? "Coleta atual indisponível" : undefined} />
      <MetricCard label="Incidentes abertos" value={incidentCount ?? "—"} state={<span className="v2-health-glyph"><Icon name="health-alert" /></span>}
        description={!available ? "Histórico indisponível" : summary.historyStale ? "Histórico desatualizado" :
          summary.storageUnavailable ? "Sem persistência" : incidentCount === undefined ? "Sem dados da fonte" : undefined} />
      <MetricCard label="Última coleta válida" value={<ObservationTime value={summary.sampledAt} short />}
        state={<span className="v2-health-glyph"><Icon name="history" /></span>}
        description={summary.sampledAt ? dayOnly.format(Date.parse(summary.sampledAt)) : undefined} />
    </div>
    <div className="v2-health-layout">
      <div className="v2-health-services">
        <Panel title="Precisa de atenção">
          {!current || !summary.rows.length ? <p className="muted">Estado atual indisponível.</p> :
            summary.failed.length ? <DataTable label="Serviços que precisam de atenção" rows={summary.failed} rowKey={(row) => row.id} columns={[
              { id: "service", label: "Serviço", cell: (row) => row.label },
              { id: "status", label: "Situação", cell: serviceStatus },
              { id: "since", label: "Desde", cell: (row) => <ObservationTime value={available ? failureSince(row, snapshot, summary.sampledAt) : undefined} /> },
              { id: "details", label: "Ação", cell: (row) => <Button aria-label={`Ver detalhes de ${row.label}`} onClick={() => setSelected(row.id)}>Ver detalhes</Button> },
            ]} /> : <p className="muted">{state === "partial" || state === "unknown" ?
              "Nenhuma falha observada nos dados disponíveis. A cobertura é parcial." : "Nenhuma falha ou degradação observada."}</p>}
        </Panel>
        <Panel title="Saúde dos serviços">
          {overview.status === "unauthorized" && <ResourceState state="unauthorized" />}
          {overview.status === "loading" && <ResourceState state="loading" />}
          {overview.status === "unavailable" && <ResourceState state="error" message={report ? "A última coleta continua visível e pode estar desatualizada." : "A coleta de serviços está indisponível."} />}
          {report && !current && overview.status !== "unavailable" && <p className="muted" role="status">A última coleta não representa necessariamente o estado atual.</p>}
          {report && <DataTable label="Saúde dos serviços" rows={summary.rows} rowKey={(row) => row.id} columns={[
            { id: "service", label: "Serviço", cell: (row) => row.label },
            { id: "process", label: "Processo", cell: (row) => processLabels[row.process] ?? "Desconhecido" },
            { id: "probe", label: "Resposta funcional", cell: (row) => probeLabels[row.probe] ?? "Desconhecida" },
            { id: "health", label: "Saúde", cell: serviceStatus },
            { id: "observation", label: "Última observação", cell: () => <ObservationTime value={summary.sampledAt} /> },
            { id: "details", label: "Ação", cell: (row) => <Button aria-label={`Abrir ${row.label}`} onClick={() => setSelected(row.id)}>Detalhes</Button> },
          ]} />}
        </Panel>
      </div>
      <Panel title="Acontecimentos recentes" actions={<Select label="Período dos acontecimentos" value={period} options={periodOptions} onChange={setPeriod} />}>
        {history.status === "unauthorized" && <ResourceState state="unauthorized" />}
        {history.status === "loading" && <ResourceState state="loading" />}
        {history.status === "unavailable" && <ResourceState state="error" message={snapshot ? "Os últimos eventos recebidos continuam visíveis." : "Histórico de saúde indisponível."} />}
        {snapshot && <>
          {timeline.stale && <p className="v2-health-note" role="status">Histórico desatualizado.</p>}
          {summary.storageUnavailable && <p className="v2-health-note" role="status">Persistência dos incidentes indisponível.</p>}
          {timeline.storageUnavailable && <p className="v2-health-note" role="status">Persistência do histórico indisponível.</p>}
          {(timeline.truncated || summary.historyTruncated) && <p className="v2-health-note" role="status">Histórico ou incidentes com retenção limitada.</p>}
          {timeline.partial && <p className="v2-health-note" role="status">Cobertura parcial no período selecionado.</p>}
          {timeline.events.length ?
            <div className="v2-health-timeline" role="region" aria-label="Linha do tempo da saúde" tabIndex={0}>
              <Timeline entries={timeline.events.map((event) => ({
                id: healthEventKey(event), time: event.observed_at, title: eventLabels[event.kind] ?? event.kind, tone: eventTone(event),
                detail: <div className="v2-health-event-detail"><strong>{event.unit ? healthComponentLabel(event.unit) : "Nó"}</strong><span>{healthEvidenceLabel(event.reason)}</span></div>,
              }))} />
            </div> : <p className="muted">Nenhum evento disponível no período observado.</p>}
        </>}
      </Panel>
    </div>
    <details className="v2-health-diagnostic" onToggle={(event) => setShowHistory(event.currentTarget.open)}>
      <summary>Histórico e diagnóstico detalhado</summary>
      {showHistory && (snapshot ? <div className="v2-shared stack v2-health"><HealthHistoryView snapshot={snapshot} /></div> :
        <p className="muted">Aguardando histórico de saúde.</p>)}
    </details>
    {selected && <Modal drawer title={`Detalhes · ${selected.label}`} close={() => setSelected(null)}>
      <dl className="v2-health-detail-values">
        <div><dt>Processo</dt><dd>{processLabels[selected.process] ?? "Desconhecido"}</dd></div>
        <div><dt>Resposta funcional</dt><dd>{probeLabels[selected.probe] ?? "Desconhecida"}</dd></div>
        <div><dt>Saúde</dt><dd>{serviceStatus(selected)}</dd></div>
        <div><dt>Última observação</dt><dd><ObservationTime value={summary.sampledAt} /></dd></div>
      </dl>
      {!current && <p className="muted">Dados da última coleta disponível.</p>}
      <p>A resposta funcional é o resultado da sonda. Um processo pode estar em execução mesmo com a sonda sem resposta.</p>
      <p className="muted">A cobertura histórica varia por serviço. Consulte o diagnóstico detalhado para ver as observações disponíveis.</p>
    </Modal>}
  </div>;
}
