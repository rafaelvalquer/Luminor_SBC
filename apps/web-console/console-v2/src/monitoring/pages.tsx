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
import { SIPInventory } from "./sip-sessions";
import "../configuration/shared.css";
import "./monitoring.css";

type Context = { access: Access; refresh: number };

export function Calls({ access, refresh }: Context) {
  const [tab, setTab] = useState<"cdr" | "sip">("cdr");
  return <Tabs label="Investigação" selected={tab} onSelect={setTab} items={[
    { id: "cdr", label: "Histórico de chamadas", keepMounted: true, content:
      <div className="v2-shared v2-calls stack"><CallIntelligence access={access} refresh={refresh} operational investigationTabs={Tabs} /></div> },
    { id: "sip", label: "Pernas SIP", content: <SIPInventory key={refresh} access={access} /> },
  ]} />;
}

export function Ladder({ access, refresh }: Context) {
  return <div className="v2-shared stack"><SIPLadder access={access} refresh={refresh} /></div>;
}

export function Health({ access, refresh }: Context) {
  return <div className="v2-shared stack v2-health">
    <p className="muted">O processo indica se o serviço está em execução. A sonda testa a função e a classificação considera o histórico de observação.</p>
    <HealthIntelligence access={access} refresh={refresh} /></div>;
}

function SessionInventory({ access, refresh }: Context) {
  const sessions = useResource<{ calls: string[]; limit: number; limit_reached: boolean }>(access, "/media/sessions", refresh);
  return <Panel title="Inventário de sessões RTP">
    <p className="muted">Identificadores dos relays consultados pelo Node Agent. Use Atualizar para consultar o inventário novamente.</p>
    <Data resource={sessions}>{(result) => <>
      <p role="status">{result.calls.length} {result.calls.length === 1 ? "sessão RTP retornada" : "sessões RTP retornadas"}
        {result.limit_reached && ` · listagem parcial (limite da API: ${result.limit})`}</p>
      <DataTable label="Sessões de mídia do RTPengine" rows={result.calls} rowKey={(id) => id}
        columns={[{ id: "id", label: "Identificador da sessão", cell: (id) => <code>{id}</code> }]} />
    </>}</Data>
  </Panel>;
}

export function Media({ access, refresh }: Context) {
  const [tab, setTab] = useState<"live" | "sessions" | "engines">("live");
  return <Tabs label="Operação de mídia" selected={tab} onSelect={setTab} items={[
    { id: "live", label: "Telemetria", content: <div className="v2-shared v2-media-live stack">
      <p className="muted">Acompanhe as amostras agregadas do RTPengine enviadas pela Management API. Sessões do relay e mídias transcodificadas têm contagens próprias.</p>
      <MediaTelemetry access={access} />
    </div> },
    { id: "sessions", label: "Sessões RTP", content: <SessionInventory access={access} refresh={refresh} /> },
    { id: "engines", label: "Relays e engines", content: <div className="stack">
      <Panel title="Relays Standard e W2">
        <p>Os modos Standard e W2 identificam o relay selecionado para a tentativa, quando esse dado foi registrado.</p>
        <div className="inline"><a href="#/health">Consultar saúde dos serviços</a><a href="#/calls">Investigar tentativas</a></div>
      </Panel>
      <Panel title="Instâncias RC.2 de transcodificação">
        <p className="muted">Diagnóstico das variantes Standard e Luminor Optimized da RC.2. A consulta verifica a partida e a resposta NG. Sessões e quotas por instância estão indisponíveis neste diagnóstico.</p>
        <div className="v2-shared"><TranscodingDiagnostics access={access} /></div>
      </Panel>
    </div> },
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
