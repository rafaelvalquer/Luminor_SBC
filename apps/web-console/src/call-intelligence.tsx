import { useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { APIError, requestCSVFile } from "./api";
import { Data, errorMessage, useResource, type Access } from "./resources";
import { SIPTraceDetail } from "./sip-ladder";
import { RTCPHistory } from "./rtcp-history";
import { healthComponentLabel, healthEvidenceLabel } from "./health-intelligence";

type CallIdentity = { node: string; boot: string; logical_call: string };
type Milestone = { phase: string; observed_us: number; sip_response: number | null };
type Attempt = { leg: string; attempt: number; milestones: Milestone[] };
type RoutingEvaluation = {
  excluded_candidates: { trunk: string; reason: string }[];
  passed_admission_checks: { policy: string; scope: string }[];
};
type RoutingTrace = {
  truncated: boolean;
  attempts: {
    attempt: number; observed_us: number; ingress: string; route: string; group?: string; strategy: string;
    next_hop_host: string; next_hop_port?: number; media_profile?: string; requested_media_engine?: string; retry_sip_code?: number;
    egress_trunk?: string; profile_sha256?: string; evaluation?: RoutingEvaluation;
    media_relay_mode?: "standard" | "w2";
  }[];
};
type MediaCounters = { packets: number; bytes: number; errors: number };
type RTCPQuality = {
  reporter_ssrc: number; reported_source_ssrc: number; samples: number; jitter_ms: number;
  reported_loss_percent: number; mos_tenths: number; round_trip_leg_us?: number;
};
type MediaDirection = { rtp?: MediaCounters; rtcp?: MediaCounters; rtcp_quality?: RTCPQuality; received_audio_codec?: string };
type MediaTrace = {
  truncated: boolean;
  attempts: { attempt: number; observed_us: number; ingress: MediaDirection; egress: MediaDirection;
    offer_refusal?: "transcoding_quota" }[];
};
const transcodingQuotaRefusal = "Oferta de mídia recusada por quota de transcodificação.";
type IncidentReport = {
  status: string; partial: boolean;
  matches: {
    incident: { id: string; unit: string; severity: string; started_at: string; last_occurrence_at: string; reason: string };
    phases: string[]; component_basis: string; observed_points_us?: number[];
  }[];
};
type CallReport = {
  identity: CallIdentity;
  overview: {
    state: string;
    started_us: number | null;
    progressed_us: number | null;
    answered_us: number | null;
    ended_us: number | null;
    observation_lost_us: number | null;
    setup_us: number | null;
    total_us: number | null;
    billable_us: number | null;
    pdd_us: number | null;
    answer_sip_code: number | null;
    final_sip_code: number | null;
  };
  milestones: Milestone[];
  attempts: Attempt[];
  legs: Attempt[];
  sip_trace: { id: string; partial: boolean } | null;
  next: string;
};

const unavailable = "Indisponível";
const states: Record<string, string> = {
  establishing: "Em estabelecimento", progressing: "Em progresso", answered: "Atendida",
  ended: "Encerrada", failed: "Falhou", canceled: "Cancelada", unknown: "Desconhecido",
};
const phases: Record<string, string> = {
  "cdr.started": "Início", "cdr.progressed": "Progresso", "cdr.answered": "Atendimento", "cdr.ended": "Fim",
  "cdr.observation_lost": "Observação interrompida",
};
const clock = new Intl.DateTimeFormat("pt-BR", { dateStyle: "medium", timeStyle: "medium" });
const milliseconds = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 3 });
const incidentPhases: Record<string, string> = {
  setup: "Estabelecimento", media: "Período atendido", termination: "Encerramento",
};
const routingStrategies: Record<string, string> = { direct: "Direta", priority: "Prioridade", least_cost: "Menor custo", weighted: "Ponderada" };
const requestedEngines: Record<string, string> = { standard: "Standard", luminor_optimized: "Luminor Optimized" };
const exclusionReasons: Record<string, string> = { probe_ineligible: "Indisponível na sondagem", number_policy: "Regra de numeração" };

function instant(us: number | null) {
  return us === null ? unavailable : clock.format(new Date(us / 1000));
}

function duration(us: number | null) {
  return us === null ? unavailable : `${milliseconds.format(us / 1000)} ms`;
}

function Milestones({ events, label }: { events: Milestone[]; label: string }) {
  if (!events.length) return <p role="status">Sem eventos registrados.</p>;
  return <div className="table-scroll"><table aria-label={label}>
    <thead><tr><th>Horário</th><th>Evento</th><th>Resposta SIP</th></tr></thead>
    <tbody>{events.map((event) => <tr key={event.phase}>
      <td>{instant(event.observed_us)}</td>
      <td>{phases[event.phase] ?? event.phase}</td>
      <td>{event.sip_response ?? unavailable}</td>
    </tr>)}</tbody>
  </table></div>;
}

function CallIncidents({ resource }: { resource: ReturnType<typeof useResource<IncidentReport>> }) {
  return <Data resource={resource}>{({ status, partial, matches }) => <>
    {status === "insufficient_call_evidence" && <p>Os marcos disponíveis não delimitam uma observação da chamada.</p>}
    {status === "no_health_coverage" && <p>Histórico operacional indisponível para o nó e o período da chamada.</p>}
    {status === "available" && <>
      {partial && <p role="status">A consulta tem cobertura parcial.</p>}
      {matches.length === 0 ? <p>Sem incidentes coincidentes no histórico consultado.</p> :
        <div className="table-scroll"><table aria-label="Possíveis relações temporais">
          <thead><tr><th>Componente</th><th>Período da chamada</th><th>Primeira ocorrência</th><th>Última ocorrência</th><th>Evidência</th></tr></thead>
          <tbody>{matches.map(({ incident, phases, component_basis }) => <tr key={incident.id}>
            <th scope="row">{healthComponentLabel(incident.unit)}</th>
            <td>{phases.map((phase) => incidentPhases[phase] ?? phase).join(", ")}</td>
            <td>{clock.format(new Date(incident.started_at))}</td><td>{clock.format(new Date(incident.last_occurrence_at))}</td>
            <td>{incident.severity === "critical" ? "Crítica" : "Alerta"} · {healthEvidenceLabel(incident.reason)}
              {component_basis === "node_media_window" && <div>Engine de mídia do nó, com participação na chamada ainda por confirmar.</div>}
            </td>
          </tr>)}</tbody>
        </table></div>}
    </>}
  </>}</Data>;
}

function CallRoutingEvaluation({ attempt, evaluation }: { attempt: number; evaluation: RoutingEvaluation }) {
  const { excluded_candidates: excluded, passed_admission_checks: passed } = evaluation;
  return <details>
    <summary>Avaliação de roteamento da tentativa {attempt}</summary>
    <h4>Troncos descartados</h4>
    {excluded.length === 0 ? <p>Nenhum tronco descartado.</p> :
      <ul>{excluded.map(({ trunk, reason }) => <li key={trunk}>{trunk} · {exclusionReasons[reason] ?? reason}</li>)}</ul>}
    <h4>Verificações de admissão aprovadas</h4>
    {passed.length === 0 ? <p>Nenhuma verificação de admissão aprovada.</p> :
      <ul>{passed.map(({ policy, scope }) => <li key={`${policy}:${scope}`}>
        {admissionPolicies[policy] ?? policy} · {admissionScopes[scope] ?? scope}
      </li>)}</ul>}
  </details>;
}

function CallRoutingTrace({ attempts, truncated }: RoutingTrace) {
  const showRelay = attempts.some((attempt) => attempt.media_relay_mode);
  return <>
    {truncated && <p role="status">Exibindo apenas as primeiras tentativas registradas.</p>}
    {!attempts.length ? <p>Sem decisões de roteamento registradas para esta chamada.</p> :
      <div className="table-scroll"><table aria-label="Decisões de roteamento por tentativa">
        <thead><tr><th>Tentativa</th><th>Observada em</th><th>Entrada</th><th>Rota e política</th><th>Tronco selecionado</th><th>Próximo salto</th><th>Mídia solicitada</th>{showRelay && <th>Relay selecionado</th>}<th>SIP anterior</th><th>Hash do perfil de origem</th></tr></thead>
        <tbody>{attempts.map((entry) => {
          const host = entry.next_hop_host;
          const target = entry.next_hop_port ? `${host.includes(":") ? `[${host}]` : host}:${entry.next_hop_port}` : host;
          return <tr key={entry.attempt}>
            <th scope="row">{entry.attempt}</th><td>{instant(entry.observed_us)}</td><td>{entry.ingress}</td>
            <td>{[entry.route, entry.group, routingStrategies[entry.strategy]].filter(Boolean).join(" · ")}</td>
            <td>{entry.egress_trunk ?? unavailable}</td>
            <td>{target}</td>
            <td>{[entry.media_profile, entry.requested_media_engine && requestedEngines[entry.requested_media_engine]].filter(Boolean).join(" · ") || unavailable}</td>
            {showRelay && <td>{entry.media_relay_mode === "standard" ? "Standard" : entry.media_relay_mode === "w2" ? "W2" : unavailable}</td>}
            <td>{entry.retry_sip_code ?? unavailable}</td>
            <td>{entry.profile_sha256 ? <code>{entry.profile_sha256}</code> : unavailable}</td>
          </tr>;
        })}</tbody>
      </table></div>}
    {attempts.map(({ attempt, evaluation }) => evaluation &&
      <CallRoutingEvaluation key={attempt} attempt={attempt} evaluation={evaluation} />)}
  </>;
}

type CallTimelineReport = Pick<CallReport, "milestones" | "legs" | "attempts">;
type TimelineEvent = {
  id: string;
  observed: number;
  category: "Sinalização" | "Roteamento" | "Mídia" | "Sistema";
  severity: "Informativa" | "Aviso" | "Erro";
  scope: string;
  detail: string;
};

const timelineClock = new Intl.DateTimeFormat("pt-BR", {
  year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", fractionalSecondDigits: 3,
});

function timelineEvents(
  report: CallTimelineReport, routing: RoutingTrace["attempts"], media: MediaTrace["attempts"],
  incidents: IncidentReport["matches"],
): TimelineEvent[] {
  const events = new Map<string, TimelineEvent>();
  function addMilestones(source: Milestone[], key: string, scope: string) {
    for (const { phase, observed_us, sip_response } of source) {
      const id = JSON.stringify([key, phase]);
      events.set(id, {
        id, observed: observed_us, category: "Sinalização", scope,
        severity: sip_response !== null && sip_response >= 500 ? "Erro" :
          phase === "cdr.observation_lost" || (sip_response !== null && sip_response >= 400) ? "Aviso" : "Informativa",
        detail: [phases[phase] ?? phase, sip_response !== null && `SIP ${sip_response}`].filter(Boolean).join(" · "),
      });
    }
  }
  addMilestones(report.milestones, "call", "Chamada");
  for (const { leg, attempt, milestones } of [...report.legs, ...report.attempts]) {
    const scope = attempt > 0 ? `Tentativa ${attempt} · Perna ${leg}` : `Perna ${leg}`;
    addMilestones(milestones, JSON.stringify([leg, attempt]), scope);
  }
  for (const entry of routing) {
    const id = JSON.stringify(["routing", entry.attempt]);
    events.set(id, {
      id, observed: entry.observed_us, category: "Roteamento", severity: "Informativa",
      scope: `Tentativa ${entry.attempt}`,
      detail: [entry.route, entry.group, routingStrategies[entry.strategy], entry.retry_sip_code &&
        `SIP anterior ${entry.retry_sip_code}`].filter(Boolean).join(" · "),
    });
  }
  for (const { attempt, observed_us, ingress, egress, offer_refusal } of media) {
    const id = JSON.stringify(["media", attempt]);
    const refused = offer_refusal === "transcoding_quota";
    const hasErrors = [ingress.rtp, ingress.rtcp, egress.rtp, egress.rtcp]
      .some((counters) => counters && counters.errors > 0);
    events.set(id, {
      id, observed: observed_us, category: "Mídia", scope: "Tentativa " + attempt,
      severity: refused || hasErrors ? "Aviso" : "Informativa",
      detail: refused ? transcodingQuotaRefusal :
        hasErrors ? "Medição final de mídia com erros registrados" : "Medição final de mídia",
    });
  }
  for (const { incident, component_basis, observed_points_us } of incidents) {
    const component = healthComponentLabel(incident.unit);
    const scope = component_basis === "node_media_window" ? `${component} do nó` : component;
    for (const observed of observed_points_us ?? []) {
      const id = JSON.stringify(["incident", incident.id, observed]);
      events.set(id, {
        id, observed, category: "Sistema", scope,
        severity: incident.severity === "critical" ? "Erro" : "Aviso",
        detail: `Coincidência temporal · Abertura do incidente: ${healthEvidenceLabel(incident.reason)}`,
      });
    }
  }
  return [...events.values()].sort((a, b) => a.observed - b.observed || a.id.localeCompare(b.id, "en"));
}

function CallTimeline({ report, routing, media, mediaRequested, incidents, incidentsRequested,
  partial, category, severity, setCategory, setSeverity }: {
  report: CallTimelineReport; routing: ReturnType<typeof useResource<RoutingTrace>>;
  media: ReturnType<typeof useResource<MediaTrace>>; mediaRequested: boolean;
  incidents: ReturnType<typeof useResource<IncidentReport>>; incidentsRequested: boolean; partial: boolean;
  category: string; severity: string; setCategory: (value: string) => void; setSeverity: (value: string) => void;
}) {
  const routeData = routing && "data" in routing ? routing.data : undefined;
  const health = incidents && "data" in incidents && incidents.data.status === "available" ? incidents.data : undefined;
  const mediaData = media && "data" in media ? media.data : undefined;
  const waitingForSource = (category === "Sistema" && !health) || (category === "Mídia" && !mediaData);
  const rows = timelineEvents(report, routeData?.attempts ?? [], mediaData?.attempts ?? [], health?.matches ?? []).filter((event) =>
    (!category || event.category === category) && (!severity || event.severity === severity));
  return <section aria-label="Linha do tempo da chamada">
    <h3>Linha do tempo da chamada</h3>
    <p>Ordem pelos horários registrados nas fontes.</p>
    {routing === null && <p role="status">Consultando decisões de rota…</p>}
    {report.milestones.some(({ phase }) => phase === "cdr.observation_lost") &&
      <p role="status">O CDR registra uma interrupção na observação desta chamada.</p>}
    {routing && "error" in routing && <p className="error" role="alert">Routing Trace indisponível. {routing.error}</p>}
    {(partial || routeData?.truncated) && <p role="status">
      Cobertura parcial. A linha do tempo usa os marcos desta página e as decisões de rota retornadas.
    </p>}
    {mediaData?.truncated && <p role="status">Cobertura parcial das medições de mídia.</p>}
    {media && "error" in media && <p role="status">Medições de mídia indisponíveis. {media.error}</p>}
    {health?.partial && <p role="status">Cobertura parcial dos incidentes do nó.</p>}
    {health?.matches.some((match) => !match.observed_points_us?.length) &&
      <p role="status">Algumas relações temporais estão disponíveis apenas no painel de incidentes.</p>}
    <div className="panel-actions">
      <label>Categoria <select value={category} onChange={(event) => setCategory(event.target.value)}>
        <option value="">Todas</option><option>Sinalização</option><option>Roteamento</option><option>Mídia</option><option>Sistema</option>
      </select></label>
      <label>Severidade <select value={severity} onChange={(event) => setSeverity(event.target.value)}>
        <option value="">Todas</option><option>Informativa</option><option>Aviso</option><option>Erro</option>
      </select></label>
    </div>
    {category === "Sistema" && !incidentsRequested && <p role="status">
      Use “Consultar possíveis relações” no painel de incidentes para carregar as observações do nó.
    </p>}
    {category === "Sistema" && incidentsRequested && !health && <p role="status">
      {incidents ? "Consulte a situação do histórico no painel de incidentes." : "Consultando incidentes do nó…"}
    </p>}
    {category === "Mídia" && !mediaRequested && <p role="status">
      Use “Consultar mídia por tentativa” para carregar as medições.
    </p>}
    {category === "Mídia" && mediaRequested && media === null && <p role="status">Consultando medições de mídia…</p>}
    {rows.length === 0 && !waitingForSource ? <p role="status">
      {routeData || category === "Sistema" || category === "Mídia" ? "Sem eventos para os filtros selecionados." : "Sem marcos CDR para os filtros selecionados."}
    </p> : rows.length > 0 &&
      <div className="table-scroll"><table aria-label="Eventos da linha do tempo">
        <thead><tr><th>Horário</th><th>Categoria</th><th>Escopo</th><th>Evento</th><th>Severidade</th></tr></thead>
        <tbody>{rows.map(({ id, observed, category, scope, detail, severity }) => <tr key={id}>
          <td>{timelineClock.format(new Date(observed / 1000))}</td>
          <td>{category}</td><td>{scope}</td><td>{detail}</td><td>{severity}{category === "Sistema" && " (incidente)"}</td>
        </tr>)}</tbody>
      </table></div>}
  </section>;
}

const qualityNumber = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 3 });
const qualityPercent = new Intl.NumberFormat("pt-BR", { style: "percent" });

function MediaQualityTable({ attempt, ingress, egress }: { attempt: number; ingress: MediaDirection; egress: MediaDirection }) {
  if (!ingress.rtcp_quality && !egress.rtcp_quality) return null;
  const directions = [["Entrada", "Saída", ingress.rtcp_quality], ["Saída", "Entrada", egress.rtcp_quality]] as const;
  return <div className="table-scroll"><table aria-label={`Qualidade RTCP da tentativa ${attempt}`}>
    <thead><tr><th>Perna que reportou</th><th>Fluxo recebido de</th><th>Amostras</th><th>Jitter</th>
      <th>Perda reportada</th><th>RTT da perna</th><th>MOS estimado</th></tr></thead>
    <tbody>{directions.map(([reporter, source, quality]) => <tr key={reporter}>
      <th scope="row">{reporter}</th><td>{source}</td>
      {quality ? <>
        <td>{quality.samples}</td>
        <td>{qualityNumber.format(quality.jitter_ms)} ms</td>
        <td>{qualityPercent.format(quality.reported_loss_percent / 100)}</td>
        <td>{quality.round_trip_leg_us === undefined ? "Sem medição" :
          `${qualityNumber.format(quality.round_trip_leg_us / 1000)} ms`}</td>
        <td>{qualityNumber.format(quality.mos_tenths / 10)}</td>
      </> : <td colSpan={5}>Sem medição</td>}
    </tr>)}</tbody>
  </table></div>;
}

function CallMediaTrace({ access, query, refresh, resource, operational }: {
  access: Access; query: string; refresh: number; resource: ReturnType<typeof useResource<MediaTrace>>;
  operational: boolean;
}) {
  const [historyAttempt, setHistoryAttempt] = useState<number | null>(null);
  return <Data resource={resource}>{({ attempts, truncated }) => <>
    {truncated && <p role="status">Exibindo apenas as primeiras tentativas com observações de mídia registradas.</p>}
    {attempts.length === 0 && <p role="status">Sem medições de mídia registradas para esta chamada.</p>}
    {attempts.map(({ attempt, observed_us, ingress, egress, offer_refusal }) => <section key={attempt}>
      <h3>Tentativa {attempt}</h3>
      <p>Registro final em {instant(observed_us)}</p>
      {offer_refusal === "transcoding_quota" ? <p>{transcodingQuotaRefusal}</p> : <>
      {(operational || ingress.received_audio_codec || egress.received_audio_codec) && <p>
        Codec de áudio recebido predominante · Entrada: {ingress.received_audio_codec ?? "Sem medição"} · Saída: {egress.received_audio_codec ?? "Sem medição"}
      </p>}
      <div className="table-scroll"><table aria-label={`Contadores de mídia da tentativa ${attempt}`}>
        <thead><tr><th>Perna de origem</th><th>Fluxo</th><th>Pacotes recebidos</th><th>Bytes recebidos</th><th>Erros</th></tr></thead>
        <tbody>{([["Entrada", ingress], ["Saída", egress]] as const).flatMap(([leg, direction]) =>
          (["rtp", "rtcp"] as const).map((flow) => {
            const counters = direction[flow];
            return <tr key={`${leg}:${flow}`}>
              <td>{leg}</td><td>{flow.toUpperCase()}</td>
              {counters ? [counters.packets, counters.bytes, counters.errors].map((count, index) =>
                <td key={index}>{Number.isSafeInteger(count) ? count : "Fora do intervalo exibível"}</td>
              ) : <td colSpan={3}>Sem medição</td>}
            </tr>;
          }))}
        </tbody>
      </table></div>
      <MediaQualityTable attempt={attempt} ingress={ingress} egress={egress} />
      {operational && !ingress.rtcp_quality && !egress.rtcp_quality && <p className="muted">Sem indicadores de qualidade RTCP nesta tentativa.</p>}
      <button type="button" aria-expanded={historyAttempt === attempt}
        onClick={() => setHistoryAttempt(historyAttempt === attempt ? null : attempt)}>
        {historyAttempt === attempt ? "Ocultar" : "Consultar"} histórico RTCP da tentativa {attempt}
      </button>
      {historyAttempt === attempt && <RTCPHistory key={refresh} access={access} query={query} attempt={attempt} />}
      </>}
    </section>)}
  </>}</Data>;
}

function CallDetail({ access, query, refresh, operational }: {
  access: Access; query: string; refresh: number; operational: boolean;
}) {
  const [pages, setPages] = useState([""]);
  const [showLadder, setShowLadder] = useState(false);
  const [showIncidents, setShowIncidents] = useState(false);
  const [showRouting, setShowRouting] = useState(false);
  const [showMedia, setShowMedia] = useState(false);
  const [showTimeline, setShowTimeline] = useState(false);
  const [category, setCategory] = useState("");
  const [severity, setSeverity] = useState("");
  const routingPath = showRouting || showTimeline ? `/call-intelligence/calls/routing?${query}` : null;
  const routing = useResource<RoutingTrace>(access, routingPath, refresh);
  const media = useResource<MediaTrace>(access, showMedia ? `/call-intelligence/calls/media?${query}` : null, refresh);
  const incidentsPath = showIncidents ? `/call-intelligence/calls/incidents?${query}` : null;
  const incidents = useResource<IncidentReport>(access, incidentsPath, refresh);
  const cursor = pages[pages.length - 1];
  const path = `/call-intelligence/calls/detail?${query}${cursor ? `&after=${encodeURIComponent(cursor)}` : ""}`;
  const resource = useResource<CallReport>(access, path, refresh);
  const attemptsHeading = useRef<HTMLHeadingElement>(null);
  const eventsHeading = useRef<HTMLHeadingElement>(null);
  const mediaHeading = useRef<HTMLHeadingElement>(null);
  const ladderHeading = useRef<HTMLHeadingElement>(null);
  const incidentsHeading = useRef<HTMLHeadingElement>(null);
  const eventActions = <>
    <button type="button" aria-expanded={showTimeline} onClick={() => setShowTimeline(!showTimeline)}>
      {showTimeline ? "Ocultar linha do tempo" : "Consultar linha do tempo"}
    </button>{" "}
    <button type="button" aria-expanded={showRouting} onClick={() => setShowRouting(!showRouting)}>
      {showRouting ? "Ocultar Routing Trace" : "Consultar Routing Trace"}
    </button>
  </>;
  return <Data resource={resource}>{({ identity, overview, milestones, legs, attempts, sip_trace, next }) => <>
    <section className={operational ? "panel v2-call-summary" : "panel"} aria-label="Resumo da chamada">
      <h2>Resumo da chamada</h2>
      <dl className="details">
        <div><dt>Luminor Call ID</dt><dd><code>{identity.logical_call}</code></dd></div>
        <div><dt>Nó</dt><dd>{identity.node}</dd></div>
        {operational && <div><dt>Geração do OpenSIPS</dt><dd><code>{identity.boot}</code></dd></div>}
        <div><dt>Último estado observado</dt><dd>{operational ?
          <span className="v2-call-state" data-state={overview.state}>{states[overview.state] ?? states.unknown}</span> :
          states[overview.state] ?? states.unknown}</dd></div>
        <div><dt>Resposta SIP no encerramento</dt><dd>{overview.final_sip_code ?? unavailable}</dd></div>
        <div><dt>Resposta SIP de atendimento</dt><dd>{overview.answer_sip_code ?? unavailable}</dd></div>
        <div><dt>Início</dt><dd>{instant(overview.started_us)}</dd></div>
        <div><dt>Atendimento</dt><dd>{instant(overview.answered_us)}</dd></div>
        <div><dt>Encerramento</dt><dd>{instant(overview.ended_us)}</dd></div>
        <div><dt>Tempo de estabelecimento</dt><dd>{duration(overview.setup_us)}</dd></div>
        <div><dt>Duração total</dt><dd>{duration(overview.total_us)}</dd></div>
        <div><dt>Duração atendida</dt><dd>{duration(overview.billable_us)}</dd></div>
        <div><dt>PDD</dt><dd>{duration(overview.pdd_us)}</dd></div>
      </dl>
      {operational && <>
        <p className="muted">Fonte dos marcos e do resultado SIP · CDR. Os números de origem e destino não fazem parte deste registro.</p>
        {overview.observation_lost_us != null && <p className="notice" role="status">
          Observação interrompida em {instant(overview.observation_lost_us)}.
        </p>}
        <nav className="panel-actions" aria-label="Evidências da chamada">
          <button type="button" onClick={() => attemptsHeading.current?.focus()}>Tentativas e pernas</button>
          <button type="button" onClick={() => eventsHeading.current?.focus()}>Routing Trace e eventos</button>
          <button type="button" onClick={() => mediaHeading.current?.focus()}>Mídia e RTCP</button>
          {sip_trace && <button type="button" onClick={() => ladderHeading.current?.focus()}>Sinalização SIP</button>}
          <button type="button" onClick={() => incidentsHeading.current?.focus()}>Incidentes do nó</button>
        </nav>
      </>}
      <Milestones events={milestones} label="Marcos da chamada" />
    </section>
    <section className="panel" aria-label="Tentativas de roteamento">
      <h2 ref={attemptsHeading} tabIndex={operational ? -1 : undefined}>Tentativas de roteamento</h2>
      {!attempts.length && <p role="status">Sem tentativas registradas nesta página.</p>}
      {attempts.map((attempt) => <section key={`${attempt.leg}:${attempt.attempt}`}>
        <h3>Tentativa {attempt.attempt}</h3>
        <Milestones events={attempt.milestones} label={`Marcos da tentativa ${attempt.attempt}`} />
      </section>)}
      {legs.map((leg) => <section key={`${leg.leg}:${leg.attempt}`}>
        <h3>Perna {leg.leg}</h3>
        <Milestones events={leg.milestones} label={`Marcos da perna ${leg.leg}`} />
      </section>)}
      {(pages.length > 1 || next) && <div className="panel-actions">
        <button type="button" disabled={pages.length === 1} onClick={() => setPages(pages.slice(0, -1))}>Anterior</button>
        {operational && <span>Página {pages.length} de pernas e tentativas do CDR</span>}
        <button type="button" disabled={!next} onClick={() => setPages([...pages, next])}>Próxima</button>
      </div>}
    </section>
    <section className="panel" aria-label="Mídia por tentativa">
      <h2 ref={mediaHeading} tabIndex={operational ? -1 : undefined}>Mídia por tentativa</h2>
      {operational && <p className="muted">Observações finais do RTPengine por perna. A qualidade, quando informada, vem dos relatórios RTCP recebidos.</p>}
      <button type="button" aria-expanded={showMedia} onClick={() => setShowMedia(!showMedia)}>
        {showMedia ? "Ocultar mídia por tentativa" : "Consultar mídia por tentativa"}
      </button>
      {showMedia && <CallMediaTrace resource={media} access={access} query={query} refresh={refresh} operational={operational} />}
    </section>
    <section className="panel" aria-label="Eventos observados">
      <h2 ref={eventsHeading} tabIndex={operational ? -1 : undefined}>Eventos observados</h2>
      {operational && <p className="muted">O Routing Trace mostra a rota, o trunk selecionado e a resposta SIP anterior que motivou uma nova tentativa, quando registrada.</p>}
      {operational ? <div className="panel-actions">{eventActions}</div> : eventActions}
      {showTimeline && <CallTimeline report={{ milestones, legs, attempts }} routing={routing} media={media} mediaRequested={showMedia}
        incidents={incidents} incidentsRequested={showIncidents}
        partial={pages.length > 1 || Boolean(next)} category={category} severity={severity}
        setCategory={setCategory} setSeverity={setSeverity} />}
      {showRouting && (!showTimeline || (routing && "data" in routing)) &&
        <Data resource={routing}>{(data) => <CallRoutingTrace {...data} />}</Data>}
    </section>
    <section className="panel" aria-label="Incidentes no período da chamada">
      <h2 ref={incidentsHeading} tabIndex={operational ? -1 : undefined}>Incidentes no período da chamada</h2>
      <button type="button" aria-expanded={showIncidents} onClick={() => setShowIncidents(!showIncidents)}>
        {showIncidents ? "Ocultar incidentes" : "Consultar possíveis relações"}
      </button>
      {showIncidents && <>
        <p>As coincidências de horário indicam possíveis relações. Atribuir uma falha exige evidência direta.</p>
        <CallIncidents resource={incidents} />
      </>}
    </section>
    <section className="panel" aria-label="Captura SIP associada">
      <h2 ref={ladderHeading} tabIndex={operational ? -1 : undefined}>SIP Ladder</h2>
      {sip_trace ? <>
        {operational && sip_trace.partial && !showLadder && <p className="notice">Captura SIP parcial.</p>}
        <button type="button" aria-expanded={showLadder} onClick={() => setShowLadder(!showLadder)}>
          {showLadder ? "Ocultar SIP Ladder" : "Abrir SIP Ladder"}
        </button>
        {showLadder && <SIPTraceDetail key={sip_trace.id} access={access} id={sip_trace.id} refresh={refresh} />}
      </> : <p role="status">Captura SIP indisponível para esta chamada.</p>}
    </section>
  </>}</Data>;
}

type SearchPage = { calls: (Pick<CallReport, "identity" | "overview"> & { search_started_us: number })[]; next: string };

function requireCsvSafeInteger(value: number) {
  if (!Number.isSafeInteger(value)) throw new RangeError("CSV integer precision");
}

function csvCell(value: string | number | null): string {
  if (value == null) return "";
  if (typeof value === "number") {
    requireCsvSafeInteger(value);
    return String(value);
  }
  // Quoting alone does not prevent a spreadsheet from interpreting text as a formula.
  const text = /^[=+\-@＝＋－＠]/u.test(value.trimStart()) || /^[\t\r\n]/u.test(value) ? `'${value}` : value;
  return `"${text.replaceAll('"', '""')}"`;
}

function csvInstant(us: number | null) {
  if (us == null) return null;
  requireCsvSafeInteger(us);
  const ms = Math.floor(us / 1000);
  const fraction = String(us - ms * 1000).padStart(3, "0");
  return new Date(ms).toISOString().replace("Z", `${fraction}Z`);
}

function downloadCallPage(calls: SearchPage["calls"]) {
  const columns = [
    "node", "boot", "logical_call", "search_started_utc", "state", "started_utc", "progressed_utc",
    "answered_utc", "ended_utc", "observation_lost_utc", "setup_us", "total_us", "billable_us", "pdd_us",
    "answer_sip_code", "final_sip_code",
  ];
  const rows = calls.map(({ identity, overview, search_started_us }) => [
    identity.node, identity.boot, identity.logical_call, csvInstant(search_started_us), overview.state,
    csvInstant(overview.started_us), csvInstant(overview.progressed_us), csvInstant(overview.answered_us),
    csvInstant(overview.ended_us), csvInstant(overview.observation_lost_us), overview.setup_us,
    overview.total_us, overview.billable_us, overview.pdd_us, overview.answer_sip_code, overview.final_sip_code,
  ]);
  const csv = [columns, ...rows].map((row) => row.map(csvCell).join(",")).join("\r\n") + "\r\n";
  const url = URL.createObjectURL(new Blob([csv], { type: "text/csv;charset=utf-8" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = "luminor-chamadas-pagina.csv";
  try {
    document.body.append(link);
    link.click();
  } finally {
    link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  }
}

function CallPageExport({ calls, page }: { calls: SearchPage["calls"]; page: number }) {
  const [error, setError] = useState("");
  function exportPage() {
    try {
      downloadCallPage(calls);
      setError("");
    } catch (cause) {
      setError(cause instanceof RangeError
        ? "Não foi possível exportar a página sem perder precisão numérica."
        : "Não foi possível exportar a página CSV.");
    }
  }
  return <>
    <div className="panel-actions">
      <span>Página {page} · {calls.length} {calls.length === 1 ? "chamada" : "chamadas"}</span>
      <button type="button" onClick={exportPage}>Exportar página CSV</button>
    </div>
    {error && <p className="error" role="alert">{error}</p>}
  </>;
}

function CallPeriodExport({ access, query }: { access: Access; query: string }) {
  const pending = useRef<AbortController | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useLayoutEffect(() => {
    setLoading(false);
    setError("");
    return () => {
      pending.current?.abort();
      pending.current = null;
    };
  }, [access.token, query]);

  async function exportPeriod() {
    if (pending.current) return;
    const controller = new AbortController();
    pending.current = controller;
    setLoading(true);
    setError("");
    try {
      const csv = await requestCSVFile(`/call-intelligence/calls/export?${query}`, {
        token: access.token, signal: controller.signal,
      });
      if (controller.signal.aborted) return;
      const url = URL.createObjectURL(csv);
      const link = document.createElement("a");
      link.href = url;
      link.download = "luminor-cdr-periodo.csv";
      try {
        document.body.append(link);
        link.click();
      } finally {
        link.remove();
        setTimeout(() => URL.revokeObjectURL(url), 0);
      }
    } catch (cause) {
      if (controller.signal.aborted) return;
      if (cause instanceof APIError && cause.status === 401) access.expire();
      else if (cause instanceof APIError && cause.status === 413) setError("O período excede o limite de 1.000 sessões. Reduza o período e pesquise novamente.");
      else setError(errorMessage(cause));
    } finally {
      if (pending.current === controller) {
        pending.current = null;
        setLoading(false);
      }
    }
  }

  return <>
    <div className="panel-actions">
      <button type="button" disabled={loading} onClick={exportPeriod}>Exportar período CSV</button>
      {loading && <span role="status">Preparando exportação…</span>}
    </div>
    <p className="muted">Exporta o resumo comercial observado das chamadas do período pesquisado, com os filtros aplicados e limite de 1.000 sessões. Inclui tentativas, roteamento e mídia quando registrados; campos indisponíveis ficam vazios.</p>
    {error && <p className="error" role="alert">{error}</p>}
  </>;
}

type RoutingAdmissions = {
  decisions: {
    node: string; boot: string; transaction_digest: string; observed_us: number; ingress: string; route?: string;
    group?: string; policy: string; scope: string; cause: string; sip_code: number;
  }[];
  truncated: boolean;
};

const admissionPolicies: Record<string, string> = { rate: "Taxa de chamadas", session: "Reserva de sessão", routing: "Roteamento" };
const admissionScopes: Record<string, string> = {
  trunk: "Tronco", route_group: "Grupo de rotas", ip_group: "Grupo de IP", direction: "Direção",
  global: "Global", standard_engine: "Standard", luminor_optimized_engine: "Luminor Optimized",
  destination: "Destino",
};
const admissionCauses: Record<string, string> = {
  check_denied: "Verificação de taxa recusada",
  quota_exhausted: "Quota atingida",
  reservation_denied: "Reserva recusada · causa indeterminada",
  no_matching_route: "Nenhuma rota correspondente",
  no_healthy_trunk: "Nenhum tronco elegível pelas sondas",
};

function AdmissionResults({ access, query, refresh }: { access: Access; query: string; refresh: number }) {
  const resource = useResource<RoutingAdmissions>(access, `/call-intelligence/routing-admissions?${query}`, refresh);
  return <Data resource={resource}>{({ decisions, truncated }) => <>
    {truncated && <p role="status">Exibindo as 64 recusas mais recentes. Reduza o período para consultar as demais.</p>}
    {!decisions.length ? <p role="status">Sem recusas registradas no período.</p> :
      <div className="table-scroll"><table aria-label="Recusas de admissão no período">
        <thead><tr><th>Horário</th><th>Nó</th><th>Entrada</th><th>Rota</th><th>Política e escopo</th><th>Motivo</th><th>Resposta SIP local</th></tr></thead>
        <tbody>{decisions.map((item) => <tr key={JSON.stringify([item.node, item.boot, item.transaction_digest])}>
          <td>{instant(item.observed_us)}</td><td>{item.node}</td><td>{item.ingress}</td>
          <td>{[item.route, item.group].filter(Boolean).join(" · ") || unavailable}</td>
          <td>{admissionPolicies[item.policy] ?? item.policy} · {admissionScopes[item.scope] ?? item.scope}</td>
          <td>{admissionCauses[item.cause] ?? item.cause}</td><td>{item.sip_code}</td>
        </tr>)}</tbody>
      </table></div>}
  </>}</Data>;
}

function RoutingAdmissionPanel({ access, query, refresh }: { access: Access; query: string; refresh: number }) {
  const [expanded, setExpanded] = useState(false);
  return <section className="panel" aria-label="Recusas de admissão">
    <h2>Recusas de admissão</h2>
    <button type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      {expanded ? "Ocultar recusas" : "Consultar recusas do período"}
    </button>
    {expanded && <>
      <p>Decisões antes do encaminhamento SIP. O filtro Código SIP final vale para a lista de chamadas.</p>
      <AdmissionResults access={access} query={query} refresh={refresh} />
    </>}
  </section>;
}

function identityQuery(identity: CallIdentity) {
  return new URLSearchParams({ node: identity.node, boot: identity.boot, logical_call: identity.logical_call }).toString();
}

function SearchResults({ access, query, refresh, open, operational, selected }: {
  access: Access; query: string; refresh: number; open: (identity: CallIdentity, button: HTMLButtonElement) => void;
  operational: boolean; selected: string;
}) {
  const [pages, setPages] = useState([""]);
  const cursor = pages[pages.length - 1];
  const resource = useResource<SearchPage>(access,
    `/call-intelligence/calls?${query}${cursor ? `&after=${encodeURIComponent(cursor)}` : ""}`, refresh);
  const filters = new URLSearchParams(query);
  const from = filters.get("from");
  const to = filters.get("to");
  const node = filters.get("node");
  const code = filters.get("final_sip_code");
  return <Data resource={resource}>{({ calls, next }) => <>
    {operational && <div className="v2-call-page-summary">
      {from && to && <p>Período consultado no horário local · {clock.format(new Date(from))} até {clock.format(new Date(to))} (exclusivo)</p>}
      {(node || code) && <p>{[node && `Nó ${node}`, code && `SIP final ${code}`].filter(Boolean).join(" · ")}</p>}
      <p role="status">Página {pages.length} · {calls.length} {calls.length === 1 ? "registro exibido" : "registros exibidos"}
        {next ? " · Há outra página" : " · Fim dos resultados"}</p>
    </div>}
    <CallPeriodExport access={access} query={query} />
    {!calls.length ? <p role="status">Sem chamadas com início observado no período.</p> : <>
      <CallPageExport calls={calls} page={pages.length} />
      <div className="table-scroll"><table aria-label="Chamadas no período">
        <thead><tr><th>Início usado na busca</th><th>Nó</th><th>Último estado observado</th><th>Resposta SIP no encerramento</th><th>Chamada</th></tr></thead>
        <tbody>{calls.map(({ identity, overview, search_started_us }) => {
          const key = identityQuery(identity);
          return <tr key={key}>
            <td>{instant(search_started_us)}</td>
            <td>{identity.node}</td>
            <td>{states[overview.state] ?? states.unknown}</td>
            <td>{overview.final_sip_code ?? unavailable}</td>
            <td><button type="button" aria-current={operational && selected === key ? true : undefined}
              onClick={(event) => open(identity, event.currentTarget)}>Detalhes de {identity.logical_call.substring(0, 12)}</button></td>
          </tr>;
        })}</tbody>
      </table></div>
    </>}
    {(pages.length > 1 || next) && <div className="panel-actions">
      <button type="button" disabled={pages.length === 1} onClick={() => setPages(pages.slice(0, -1))}>Anterior</button>
      <button type="button" disabled={!next} onClick={() => setPages([...pages, next])}>Próxima</button>
    </div>}
  </>}</Data>;
}


export function CallIntelligence({ access, refresh, operational = false }: {
  access: Access; refresh: number; operational?: boolean;
}) {
  const [query, setQuery] = useState("");
  const [period, setPeriod] = useState<{ calls: string; admissions: string } | null>(null);
  const [periodError, setPeriodError] = useState("");
  const investigationHeading = useRef<HTMLHeadingElement>(null);
  const periodSubmit = useRef<HTMLButtonElement>(null);
  const exactSubmit = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLButtonElement | null>(null);

  useLayoutEffect(() => {
    if (operational && query) investigationHeading.current?.focus();
  }, [operational, query]);

  function openCall(identity: string, button: HTMLButtonElement | null) {
    opener.current = button;
    if (operational && identity === query) investigationHeading.current?.focus();
    setQuery(identity);
  }

  function closeCall() {
    setQuery("");
    const fallback = period ? periodSubmit.current : exactSubmit.current;
    (opener.current?.isConnected ? opener.current : fallback)?.focus();
  }

  function searchPeriod(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const from = new Date(String(data.get("from") ?? ""));
    const to = new Date(String(data.get("to") ?? ""));
    const interval = to.getTime() - from.getTime();
    if (!(interval > 0 && interval <= 31 * 86400000)) {
      setPeriodError("Informe um período válido de até 31 dias.");
      return;
    }
    const params = new URLSearchParams({ from: from.toISOString(), to: to.toISOString() });
    const node = String(data.get("period-node") ?? "");
    const status = String(data.get("final-sip-code") ?? "");
    if (node) params.set("node", node);
    const admissions = params.toString();
    if (status) params.set("final_sip_code", status);
    setPeriodError("");
    setQuery("");
    setPeriod({ calls: params.toString(), admissions });
  }

  function search(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const fields = ["node", "boot", "logical_call"].map((name) => [name, String(data.get(name) ?? "")]);
    if (fields.every(([, value]) => value)) openCall(new URLSearchParams(fields).toString(), exactSubmit.current);
  }
  return <>
    <section className="panel" aria-label="Chamadas por período">
      <h2>Chamadas por período</h2>
      {operational && <p className="muted">Filtre pelo início registrado no CDR. A consulta aceita até 31 dias e exibe os resultados por página.</p>}
      <form onSubmit={searchPeriod}>
        <label>Início do período<input name="from" type="datetime-local" required /></label>
        <label>Fim do período<input name="to" type="datetime-local" required /></label>
        <label>Nó do período<input name="period-node" maxLength={128} /></label>
        <label>Código SIP final<input name="final-sip-code" type="number" min={200} max={699} /></label>
        <div className="panel-actions"><button type="submit" ref={periodSubmit}>Pesquisar período</button></div>
      </form>
      {periodError && <p role="alert" className="error">{periodError}</p>}
      {period && <SearchResults key={period.calls} access={access} query={period.calls} refresh={refresh} operational={operational}
        selected={query} open={(identity, button) => openCall(identityQuery(identity), button)} />}
    </section>
    {period && <RoutingAdmissionPanel key={period.admissions} access={access} query={period.admissions} refresh={refresh} />}

    <section className="panel" aria-label="Pesquisar chamada">
      <h2>Pesquisar chamada</h2>
      {operational && <p className="muted">Use a identidade completa do CDR para consultar uma chamada específica.</p>}
      <form onSubmit={search}>
        <label>Nó<input name="node" maxLength={128} required /></label>
        <label>Geração do OpenSIPS<input name="boot" maxLength={128} required /></label>
        <label>Luminor Call ID<input name="logical_call" maxLength={128} required /></label>
        <div className="panel-actions"><button type="submit" className="primary" ref={exactSubmit}>Consultar chamada</button></div>
      </form>
    </section>
    {query && (operational ? <section className="v2-call-investigation stack" aria-label="Investigação da chamada">
      <div className="v2-call-investigation-heading">
        <h2 tabIndex={-1} ref={investigationHeading}>Investigação da chamada</h2>
        <button type="button" onClick={closeCall}>Fechar investigação</button>
      </div>
      <CallDetail key={query} access={access} query={query} refresh={refresh} operational />
    </section> : <CallDetail key={query} access={access} query={query} refresh={refresh} operational={false} />)}
  </>;
}
