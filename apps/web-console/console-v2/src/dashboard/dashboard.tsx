import type { ComponentProps, ReactNode, Ref } from "react";
import { Button } from "../design/controls";
import { Icon } from "../design/icon";
import { DataTable, Panel, ResourceState, Status, type Tone } from "../design/operations";
import type { useSample } from "./collectors";
import { hourMs, lastPoint, measurement, metricValue, sampleIntervalMs, type Metric, type Overview } from "./overview-data";
import { Sparkline } from "./sparkline";
import "./dashboard.css";

const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });
const time = new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const missing = "—";

const processes: Record<string, string> = {
  running: "Em execução", stopped: "Parado", unknown: "Desconhecido",
};
const probes: Record<string, string> = {
  responding: "Respondendo", failed: "Sem resposta", disabled: "Desabilitada", unknown: "Desconhecida",
};
const healthStates: Record<string, [string, Tone]> = {
  healthy: ["Saudável", "success"], degraded: ["Degradado", "warning"],
  unavailable: ["Indisponível", "danger"], disabled: ["Desabilitado", "unknown"],
};
const trunkStates: Record<string, [string, Tone]> = {
  ...healthStates, active: ["Ativo", "success"], pending: ["Aguardando sonda", "warning"],
};

const indicators = {
  calls: { metric: "active_calls", title: "Chamadas ativas", icon: "calls", source: "Chamadas lógicas" },
  cpu: { metric: "cpu_percent", title: "Uso de CPU", icon: "resources", source: "Capacidade total", unit: "%" },
  memory: { metric: "memory_percent", title: "Uso de memória", icon: "media", source: "RAM do servidor", unit: "%" },
  rx: { metric: "rx_mbps", title: "Tráfego de entrada", icon: "traffic", source: "Interface", unit: "Mbps" },
  tx: { metric: "tx_mbps", title: "Tráfego de saída", icon: "traffic", source: "Interface", unit: "Mbps" },
} satisfies Record<string, { metric: Metric; title: string; icon: ComponentProps<typeof Icon>["name"]; source: string; unit?: string }>;

function label(states: Record<string, string>, status: string, fallback = "Desconhecido") {
  return Object.hasOwn(states, status) ? states[status] : fallback;
}

function badge(states: Record<string, [string, Tone]>, status: string) {
  const [text, tone] = Object.hasOwn(states, status) ? states[status] : ["Desconhecido", "unknown"] as const;
  return <Status tone={tone}>{text}</Status>;
}

function SummaryTime({ value }: { value?: string }) {
  return value ? <time dateTime={value}>{time.format(new Date(value))}</time> : <>{missing}</>;
}

function Measure({ title, icon, value, unit, source, children }: {
  title: string; icon: ComponentProps<typeof Icon>["name"]; value: ReactNode; unit?: string;
  source: ReactNode; children: ReactNode;
}) {
  return <Panel title={title} actions={<Icon name={icon} />}>
    <div className="v2-overview-measure">
      <div>
        <p className="v2-overview-value">{value}{unit && <small>{unit === "%" ? unit : ` ${unit}`}</small>}</p>
        <p className="v2-overview-meta">{source}</p>
      </div>
      {children}
    </div>
  </Panel>;
}

function Series({ id, report }: { id: keyof typeof indicators; report?: Overview }) {
  const indicator = indicators[id];
  const { metric, title, icon } = indicator;
  const value = metricValue(lastPoint(report), metric);
  const unit = value === undefined ? undefined : "unit" in indicator ? indicator.unit : undefined;
  const source = metric.endsWith("_mbps") && report?.interface ? `${indicator.source} · ${report.interface}` : indicator.source;
  return <div className={`v2-overview-series v2-overview-series--${id}`}>
    <Measure title={title} icon={icon} value={value === undefined ? missing : number.format(value)} unit={unit}
      source={metric === "active_calls" && report?.sampled_at ? <>{source} · <SummaryTime value={report.sampled_at} /></> : source}>
      <Sparkline report={report} metric={metric} title={title} />
    </Measure>
  </div>;
}

function Disk({ disk }: { disk: Overview["disk"] }) {
  const available = disk && disk.total_bytes > 0 && measurement(disk.total_bytes) && measurement(disk.used_bytes, disk.total_bytes);
  const percent = available ? 100 * (disk.used_bytes / disk.total_bytes) : undefined;
  return <div className="v2-overview-disk">
    <Measure title="Uso de disco" icon="configuration" unit={available ? "GB" : undefined}
      source={available ? `Volume · ${disk.mount}` : "Volume monitorado"}
      value={available ? <>{number.format(disk.used_bytes / 1e9)} <span>/ {number.format(disk.total_bytes / 1e9)}</span></> : missing}>
      {percent !== undefined && <div className="v2-overview-disk-line">
        <progress aria-label="Ocupação do volume monitorado" value={percent} max="100" />
        <strong>{number.format(percent)}%</strong>
      </div>}
    </Measure>
  </div>;
}

function Health({ rows }: { rows: Overview["health"] }) {
  return <DataTable label="Saúde operacional" rows={rows} rowKey={(row) => row.id} columns={[
    { id: "name", label: "Componente", cell: (row) => row.label },
    { id: "process", label: "Processo", cell: (row) => label(processes, row.process) },
    { id: "probe", label: "Sonda", cell: (row) => label(probes, row.probe, "Desconhecida") },
    { id: "health", label: "Saúde", cell: (row) => badge(healthStates, row.health) },
  ]} />;
}

function Trunks({ rows }: { rows: Overview["trunks"] }) {
  return <DataTable label="SIP Trunks" rows={rows} rowKey={(row) => row.name} columns={[
    { id: "name", label: "Nome", cell: (row) => row.name },
    { id: "status", label: "Status", cell: (row) => badge(trunkStates, row.status) },
    { id: "sessions", label: "Sessões", cell: (row) => measurement(row.sessions) ? number.format(row.sessions) : missing },
    { id: "asr", label: "ASR", cell: (row) => measurement(row.asr, 100) ? `${number.format(row.asr)}%` : missing },
  ]} />;
}

export function Dashboard({ sample, onRefresh, headingRef, canConfigure }: {
  sample: ReturnType<typeof useSample<Overview>>; onRefresh: () => void;
  headingRef: Ref<HTMLHeadingElement>; canConfigure: boolean;
}) {
  const { points, status, pending } = sample;
  const report = points.at(-1)?.data;
  const stale = report?.sampled_at && Date.parse(report.window_start) + hourMs - Date.parse(report.sampled_at) > sampleIntervalMs * 2;
  const freshness = status === "unauthorized" ? "Acesso restrito" : pending || status === "loading" ? "Atualizando…" :
    status === "unavailable" ? (report ? "Desatualizado" : "Fonte indisponível") :
      stale ? "Desatualizado" : report?.sampled_at ? "Atualizado" : "Aguardando coleta";
  const tone: Tone = freshness === "Atualizado" ? "success" : freshness === "Desatualizado" ? "warning" :
    status === "unavailable" ? "danger" : "unknown";

  return <div className="v2-overview stack">
    <div className="v2-page-heading">
      <div>
        <h1 ref={headingRef} tabIndex={-1}>Visão geral</h1>
        <p className="muted v2-overview-subtitle">Status operacional, desempenho e serviços do Luminor SBC.</p>
      </div>
      <div className="v2-overview-actions">
        <span className="v2-overview-window">Última hora</span>
        <div className="v2-overview-fresh" role="status">
          <Status tone={tone}>{freshness}</Status>
          <span>Última coleta <SummaryTime value={report?.sampled_at} /></span>
        </div>
        <Button aria-disabled={pending || undefined} onClick={() => { if (!pending) onRefresh(); }}>
          <Icon name="refresh" />Atualizar
        </Button>
      </div>
    </div>
    {!report && <ResourceState state={status === "ready" ? "unavailable" : status}
      message={status === "unauthorized" ? "Seu papel não tem permissão para ver os indicadores." : undefined} />}
    {report && status === "unavailable" && <ResourceState state="error" message="A última coleta continua visível." />}
    {(report || status === "loading") && <section className="v2-overview-metrics" aria-label="Indicadores operacionais">
      <Series id="calls" report={report} />
      <Series id="cpu" report={report} />
      <Series id="memory" report={report} />
      <Disk disk={report?.disk} />
      <Series id="rx" report={report} />
      <Series id="tx" report={report} />
    </section>}
    {report && <div className="v2-overview-tables">
      <Panel title="Saúde operacional">
        <Health rows={report.health} />
      </Panel>
      <Panel title="SIP Trunks" actions={canConfigure &&
        <a href="#/configuration" aria-label="Ver todos os SIP Trunks">Ver todos <span aria-hidden="true">→</span></a>}>
        <Trunks rows={report.trunks} />
      </Panel>
    </div>}
  </div>;
}
