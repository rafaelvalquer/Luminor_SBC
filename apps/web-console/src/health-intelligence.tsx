import { useState } from "react";
import { Data, useResource, type Access } from "./resources";

type ComponentHealth = {
  unit: string; process: string; functional: string; reason: string;
  observed_at: string; observed_since: string; last_valid_at?: string; check_duration_ms: number;
  assessment?: Assessment;
};
type Assessment = { state: string; phase: string };
type HealthEvent = {
  kind: string; unit?: string; observed_at: string; previous_observed_at?: string;
  previous?: string; current?: string; reason: string;
  assessment?: Assessment;
};
type Snapshot = {
  observed_at?: string; components: ComponentHealth[]; history: HealthEvent[];
  history_truncated: boolean; storage_available: boolean; stale: boolean;
  transcoding?: { components: ComponentHealth[]; history: HealthEvent[]; history_truncated: boolean; storage_available: boolean };
};

const components: Record<string, string> = {
  "luminor-sbc-signaling.service": "OpenSIPS", "luminor-sbc-media.service": "RTPengine",
  "luminor-sbc-media-rc2@reference.service": "RC.2 Standard",
  "luminor-sbc-media-rc2@optimized.service": "RC.2 Luminor Optimized",
};
const states: Record<string, string> = { healthy: "Saudável", unavailable: "Indisponível", unknown: "Desconhecido", degraded: "Degradado" };
const phases: Record<string, string> = {
  critical_stop: "Parada confirmada", transient: "Falha transitória", sustained: "Falha sustentada",
  recovering: "Confirmação de recuperação", confirmed: "Evidência válida", unmeasured: "Sem medição válida",
};
const processes: Record<string, string> = { running: "Em execução", stopped: "Parado", unknown: "Desconhecido" };
const reasons: Record<string, string> = {
  ng_pong: "Resposta NG recebida", ng_probe_failed: "NG sem resposta válida",
  sip_metrics_ok: "Exportador SIP respondeu", sip_metrics_probe_failed: "Exportador SIP sem resposta válida",
  systemd_query_failed: "Consulta ao systemd indisponível", unit_not_running: "Unidade parada",
  unit_state_transitional: "Unidade em transição", functional_probe_unavailable: "Prova funcional indisponível",
  awaiting_first_observation: "Aguardando primeira observação", observation_gap: "Lacuna de observação",
  agent_resumed: "Node Agent retomado", linux_boot_id_changed: "Mudança no boot do Linux",
  sampling_gap: "Intervalo de amostragem excedido",
  systemd_invocation_changed: "Mudança de invocação no systemd",
  rc2_ready: "Biblioteca verificada na partida e resposta NG recebida",
  rc2_ng_unavailable: "Biblioteca verificada na partida, NG sem resposta válida",
  rc2_not_installed: "Instância opcional ausente", rc2_not_running: "Instância fora de execução",
  rc2_status_unavailable: "Consulta ao systemd indisponível", rc2_startup_unverified: "Evidência de partida indisponível",
  rc2_network_namespace_mismatch: "Instância em outro namespace de rede",
  rc2_state_changed: "Estado mudou durante a consulta",
  health_assessment_changed: "Classificação atualizada",
};

function assessmentText(assessment?: Assessment) {
  if (!assessment) return "Indisponível";
  return `${states[assessment.state] ?? "Desconhecido"} · ${phases[assessment.phase] ?? "Sem detalhe adicional"}`;
}
const eventNames: Record<string, string> = {
  state_observed: "Estado observado", unit_restarted: "Unidade reiniciada",
  node_restarted: "Nó reiniciado", observation_gap: "Lacuna de observação",
};
const clock = new Intl.DateTimeFormat("pt-BR", { dateStyle: "medium", timeStyle: "medium" });

function when(value?: string) {
  if (!value || value.startsWith("0001-")) return "Indisponível";
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? clock.format(date) : "Indisponível";
}

export function HealthIntelligence({ access, refresh }: { access: Access; refresh: number }) {
  const [hours, setHours] = useState(24);
  const resource = useResource<Snapshot>(access, "/system/health/history", refresh);
  return <Data resource={resource}>{(snapshot) => {
    const observed = Date.parse(snapshot.observed_at ?? "");
    const cutoff = observed - hours * 3600000;
    const instances = [...snapshot.components, ...(snapshot.transcoding?.components ?? [])];
    const baseEvents = new Set(snapshot.history.filter((event) => !event.unit).map(gapKey));
    const rc2Events = snapshot.transcoding?.history
      .filter((event) => event.unit || !baseEvents.has(gapKey(event)))
      .map((event) => ({ ...event, scope: "RC.2" })) ?? [];
    const events = [...snapshot.history.map((event) => ({ ...event, scope: "Nó" })), ...rc2Events]
      .filter((event) => Date.parse(event.observed_at) >= cutoff)
      .reverse()
      .sort((left, right) => Date.parse(right.observed_at) - Date.parse(left.observed_at));
    return <>
      <section className="panel" aria-label="Saúde das engines">
        <h2>Saúde das engines</h2>
        <p>Última observação: {when(snapshot.observed_at)}</p>
        {snapshot.stale && <p role="status">A observação atual está indisponível. O histórico permanece visível.</p>}
        {!snapshot.storage_available && <p role="status">Persistência do histórico indisponível.</p>}
        {snapshot.transcoding?.storage_available === false && <p role="status">Persistência do histórico RC.2 indisponível.</p>}
        <div className="table-scroll"><table aria-label="Estado dos componentes">
          <thead><tr><th>Componente</th><th>Processo</th><th>Última sonda</th><th>Evidência</th><th>Classificação</th><th>Última medição válida</th></tr></thead>
          <tbody>{instances.map((item) => <tr key={item.unit}>
            <th scope="row">{components[item.unit] ?? item.unit}</th>
            <td>{processes[item.process] ?? "Desconhecido"}</td>
            <td>{states[item.functional] ?? "Desconhecido"}</td>
            <td>{reasons[item.reason] ?? "Sem detalhe adicional"}</td>
            <td>{assessmentText(item.assessment)}</td>
            <td>{when(item.last_valid_at)}</td>
          </tr>)}</tbody>
        </table></div>
      </section>
      <section className="panel" aria-label="Histórico de saúde">
        <h2>Histórico de saúde</h2>
        <label>Período<select value={hours} onChange={(event) => setHours(Number(event.target.value))}>
          <option value={1}>Última hora observada</option>
          <option value={24}>Últimas 24 horas observadas</option>
          <option value={168}>Últimos 7 dias observados</option>
          <option value={720}>Últimos 30 dias observados</option>
        </select></label>
        {(snapshot.history_truncated || snapshot.transcoding?.history_truncated) && <p role="status">O limite de retenção do histórico foi atingido.</p>}
        {!events.length ? <p role="status">Nenhum evento disponível no período observado.</p> :
          <div className="table-scroll"><table aria-label="Eventos de saúde">
            <thead><tr><th>Observado em</th><th>Componente</th><th>Evento</th><th>Estado anterior</th><th>Estado observado</th><th>Evidência</th><th>Classificação</th></tr></thead>
            <tbody>{events.map((event, index) => <tr key={`${event.observed_at}:${event.unit}:${event.kind}:${index}`}>
              <td>{when(event.observed_at)}</td><td>{event.unit ? components[event.unit] ?? event.unit : event.scope}</td>
              <td>{eventNames[event.kind] ?? event.kind}</td><td>{event.previous ? states[event.previous] ?? "Desconhecido" : "Indisponível"}</td>
              <td>{event.current ? states[event.current] ?? "Desconhecido" : "Indisponível"}</td>
              <td>{reasons[event.reason] ?? "Sem detalhe adicional"}</td><td>{assessmentText(event.assessment)}</td>
            </tr>)}</tbody>
          </table></div>}
      </section>
    </>;
  }}</Data>;
}

function gapKey(event: HealthEvent) {
  return `${event.kind}:${event.reason}:${event.observed_at}:${event.previous_observed_at ?? ""}`;
}
