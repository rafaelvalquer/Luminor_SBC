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
type HealthSeries = {
  components: ComponentHealth[]; history: HealthEvent[];
  history_truncated: boolean; storage_available: boolean;
};
export type HealthSnapshot = HealthSeries & {
  observed_at?: string; stale: boolean;
  transcoding?: HealthSeries;
  standard_media?: HealthSeries;
  operations?: Operations;
};
type Operations = {
  node: string; storage_available: boolean; incidents_truncated: boolean;
    incidents?: {
    id: string; unit: string; severity: string; status: string; initial_state: string; final_state: string;
    started_at: string; last_occurrence_at: string; recovered_at?: string; dismissed_at?: string; observed_ms: number; reason: string; latest_evidence: string;
  }[];
    availability?: { unit: string; from: string; through: string; available_ms: number; unavailable_ms: number; unknown_ms: number }[];
};

const components: Record<string, string> = {
  "luminor-sbc-signaling.service": "OpenSIPS", "luminor-sbc-media.service": "RTPengine",
  "luminor-sbc-media-standard.service": "RTPengine Standard",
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
  rc2_not_configured: "Instância opcional fora de uso", rc2_configuration_unavailable: "Configuração da instância indisponível",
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

export function healthComponentLabel(unit: string) {
  return components[unit] ?? unit;
}

export function healthEvidenceLabel(reason: string) {
  return reasons[reason] ?? "Sem detalhe adicional";
}
const clock = new Intl.DateTimeFormat("pt-BR", { dateStyle: "medium", timeStyle: "medium" });
const seconds = new Intl.NumberFormat("pt-BR", { style: "unit", unit: "second", unitDisplay: "short", maximumFractionDigits: 1 });
const percent = new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 2 });

function elapsed(milliseconds: number) {
  return seconds.format(milliseconds / 1000);
}

function availabilityRatio(available: number, unavailable: number) {
  const measured = available + unavailable;
  return measured > 0 ? percent.format(available / measured) : "Sem medição válida";
}

function when(value?: string) {
  if (!value || value.startsWith("0001-")) return "Indisponível";
  const date = new Date(value);
  return Number.isFinite(date.getTime()) ? clock.format(date) : "Indisponível";
}

export function HealthIntelligence({ access, refresh }: { access: Access; refresh: number }) {
  const resource = useResource<HealthSnapshot>(access, "/system/health/history", refresh);
  return <Data resource={resource}>{(snapshot) => <HealthHistoryView snapshot={snapshot} />}</Data>;
}

export function HealthHistoryView({ snapshot }: { snapshot: HealthSnapshot }) {
  const [hours, setHours] = useState(24);
  const [unit, setUnit] = useState("");
  const observed = Date.parse(snapshot.observed_at ?? "");
  const cutoff = observed - hours * 3600000;
  const additional = [
    { scope: "RC.2", series: snapshot.transcoding },
    { scope: "RTPengine Standard", series: snapshot.standard_media },
  ];
  const instances = [...snapshot.components, ...additional.flatMap(({ series }) => series?.components ?? [])];
  const baseEvents = new Set(snapshot.history.filter((event) => !event.unit).map(gapKey));
  const history = [
    ...snapshot.history.map((event) => ({ ...event, scope: "Nó" })),
    ...additional.flatMap(({ scope, series }) => series?.history
      .filter((event) => event.unit || !baseEvents.has(gapKey(event)))
      .map((event) => ({ ...event, scope })) ?? []),
  ];
  const units = new Set(instances.map((item) => item.unit));
  for (const event of history) {
    if (event.unit) units.add(event.unit);
  }
  // Keep node gaps in component views, even when there are no component transitions.
  const events = history.filter((event) =>
    Date.parse(event.observed_at) >= cutoff &&
    (!unit || event.unit === unit || (!event.unit && (event.scope === "Nó" ||
      additional.some(({ scope, series }) => event.scope === scope &&
        series?.components.some((item) => item.unit === unit))))),
  )
    .reverse()
    .sort((left, right) => Date.parse(right.observed_at) - Date.parse(left.observed_at));
  return <>
    <section className="panel" aria-label="Saúde das engines">
      <h2>Saúde das engines</h2>
      <p>Última observação: {when(snapshot.observed_at)}</p>
      {snapshot.stale && <p role="status">A observação atual está indisponível. O histórico permanece visível.</p>}
      {!snapshot.storage_available && <p role="status">Persistência do histórico indisponível.</p>}
      {additional.map(({ scope, series }) => series?.storage_available === false &&
        <p key={scope} role="status">Persistência do histórico {scope} indisponível.</p>)}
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
    {snapshot.operations && <OperationalHealth operations={snapshot.operations} cutoff={cutoff} />}
    <section className="panel" aria-label="Histórico de saúde">
      <h2>Histórico de saúde</h2>
      <label>Período<select value={hours} onChange={(event) => setHours(Number(event.target.value))}>
        <option value={1}>Última hora observada</option>
        <option value={24}>Últimas 24 horas observadas</option>
        <option value={168}>Últimos 7 dias observados</option>
        <option value={720}>Últimos 30 dias observados</option>
      </select></label>
      <label>Componente do histórico<select value={unit} onChange={(event) => setUnit(event.target.value)}>
        <option value="">Todos os componentes</option>
        {unit && !units.has(unit) && <option value={unit}>{healthComponentLabel(unit)}</option>}
        {[...units].map((id) => <option key={id} value={id}>{healthComponentLabel(id)}</option>)}
      </select></label>
      {unit && !units.has(unit) && <p role="status">O componente selecionado está ausente do histórico recebido.</p>}
      {(snapshot.history_truncated || additional.some(({ series }) => series?.history_truncated)) &&
        <p role="status">O limite de retenção do histórico foi atingido.</p>}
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
}

function OperationalHealth({ operations, cutoff }: { operations: Operations; cutoff: number }) {
  const incidents = [...(operations.incidents ?? [])].reverse().filter((incident) =>
    incident.status === "open" || Date.parse(incident.recovered_at ?? incident.dismissed_at ?? "") >= cutoff,
  );
  return <>
    <section className="panel" aria-label="Incidentes operacionais">
      <h2>Incidentes operacionais</h2>
      <p>Nó {operations.node}</p>
      {!operations.storage_available && <p role="status">Persistência dos incidentes indisponível.</p>}
      {operations.incidents_truncated && <p role="status">O registro conserva os 32 incidentes encerrados mais recentes.</p>}
      {!operations.incidents ? <p>Registro de incidentes indisponível.</p> :
        !incidents.length ? <p>Nenhum incidente registrado no período.</p> :
        <div className="table-scroll"><table aria-label="Incidentes de saúde">
          <thead><tr><th>Componente</th><th>Severidade e situação</th><th>Estados</th><th>Início</th><th>Última ocorrência</th><th>Encerramento</th><th>Falha observada</th><th>Evidência</th></tr></thead>
          <tbody>{incidents.map((incident) => <tr key={incident.id}>
            <th scope="row">{components[incident.unit] ?? incident.unit}</th>
            <td>{incident.severity === "critical" ? "Crítica" : "Alerta"} · {incident.status === "open" ? "Aberto" : incident.status === "dismissed" ? "Fora de escopo" : "Resolvido"}</td>
            <td>{states[incident.initial_state]} → {states[incident.final_state]}</td>
            <td>{when(incident.started_at)}</td><td>{when(incident.last_occurrence_at)}</td><td>{when(incident.recovered_at ?? incident.dismissed_at)}</td>
            <td>{elapsed(incident.observed_ms)}</td>
            <td>{reasons[incident.reason] ?? "Sem detalhe adicional"}
              {incident.latest_evidence !== incident.reason && <> · {reasons[incident.latest_evidence] ?? "Sem detalhe adicional"}</>}
            </td>
          </tr>)}</tbody>
        </table></div>}
    </section>
    <section className="panel" aria-label="Cobertura de observação">
      <h2>Cobertura de observação</h2>
      <p>Tempos acumulados das sondas de cada componente. O percentual usa os períodos disponíveis e indisponíveis observados.</p>
      <div className="table-scroll"><table aria-label="Disponibilidade observada">
        <thead><tr><th>Componente</th><th>Desde</th><th>Até</th><th>Disponível</th><th>Indisponível</th><th>Desconhecido</th><th>Disponibilidade</th></tr></thead>
        <tbody>{(operations.availability ?? []).map((item) => <tr key={item.unit}>
          <th scope="row">{components[item.unit] ?? item.unit}</th><td>{when(item.from)}</td><td>{when(item.through)}</td>
          <td>{elapsed(item.available_ms)}</td><td>{elapsed(item.unavailable_ms)}</td><td>{elapsed(item.unknown_ms)}</td>
          <td>{availabilityRatio(item.available_ms, item.unavailable_ms)}</td>
        </tr>)}</tbody>
      </table></div>
    </section>
  </>;
}

function gapKey(event: HealthEvent) {
  return `${event.kind}:${event.reason}:${event.observed_at}:${event.previous_observed_at ?? ""}`;
}
