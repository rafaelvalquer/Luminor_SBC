import { useState } from "react";
import { CallIntelligence } from "../../../src/call-intelligence";
import { HealthIntelligence } from "../../../src/health-intelligence";
import { MediaTelemetry } from "../../../src/media-telemetry";
import { Data, useResource, type Access } from "../../../src/resources";
import { SIPLadder } from "../../../src/sip-ladder";
import { TranscodingDiagnostics } from "../../../src/transcoding-diagnostics";
import { collectLinux, cpuUsage, useSample } from "../dashboard/collectors";
import { Tabs } from "../design/controls";
import { DataTable, Gauge, Panel, ResourceState, Stale } from "../design/operations";
import "../configuration/shared.css";

type Context = { access: Access; refresh: number };

export function Calls({ access, refresh }: Context) {
  return <>
    <p className="muted">A pesquisa consulta registros de chamadas. A contagem global de chamadas ativas lógicas está indisponível.</p>
    <div className="v2-shared stack"><CallIntelligence access={access} refresh={refresh} /></div>
  </>;
}

export function Ladder({ access, refresh }: Context) {
  return <div className="v2-shared stack"><SIPLadder access={access} refresh={refresh} /></div>;
}

export function Health({ access, refresh }: Context) {
  return <div className="v2-shared stack"><HealthIntelligence access={access} refresh={refresh} /></div>;
}

function SessionInventory({ access, refresh }: Context) {
  const sessions = useResource<{ calls: string[]; limit: number; limit_reached: boolean }>(access, "/media/sessions", refresh);
  return <Panel title="Inventário de sessões RTP">
    <Data resource={sessions}>{(result) => <>
      <p>{result.limit_reached ? `Pelo menos ${result.calls.length} sessões · listagem parcial` : `${result.calls.length} sessões RTP`}</p>
      <DataTable label="Sessões de mídia do RTPengine" rows={result.calls} rowKey={(id) => id}
        columns={[{ id: "id", label: "Identificador da sessão", cell: (id) => <code>{id}</code> }]} />
    </>}</Data>
  </Panel>;
}

export function Media({ access, refresh }: Context) {
  const [tab, setTab] = useState<"live" | "sessions" | "engines">("live");
  return <Tabs label="Operação de mídia" selected={tab} onSelect={setTab} items={[
    { id: "live", label: "Telemetria", content: <div className="v2-shared"><MediaTelemetry access={access} /></div> },
    { id: "sessions", label: "Sessões RTP", content: <SessionInventory access={access} refresh={refresh} /> },
    { id: "engines", label: "Engines de transcoding", content: <Panel title="Instâncias RC.2">
      <div className="v2-shared"><TranscodingDiagnostics access={access} /></div>
    </Panel> },
  ]} />;
}

const bytes = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 1 });

export function Resources({ access, refresh }: Context) {
  const sample = useSample(access, collectLinux, refresh);
  const latest = sample.points.at(-1);
  const cpu = cpuUsage(sample.points.at(-2)?.data.cpu, latest?.data.cpu);
  return <Panel title="Recursos Linux observados">
    {!latest ? <ResourceState state={sample.status === "ready" ? "empty" : sample.status} /> : <>
      {sample.status === "unavailable" && <Stale observedAt={latest.observed} />}
      <Gauge label="Memória em uso" value={latest.data.used} max={latest.data.total}
        display={`${bytes.format(latest.data.used / 1_048_576)} / ${bytes.format(latest.data.total / 1_048_576)} MiB`} />
      {cpu !== null ? <Gauge label="CPU ocupada" value={cpu} max={100} display={`${cpu}%`} /> :
        <p className="muted">CPU aguardando duas amostras consecutivas válidas.</p>}
      <p>Última recepção <time dateTime={latest.observed}>{new Date(latest.observed).toLocaleString("pt-BR")}</time></p>
    </>}
    <p className="muted">A coleta não inclui capacidade geral de disco do host.</p>
  </Panel>;
}
