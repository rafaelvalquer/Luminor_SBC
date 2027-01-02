import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type Revision } from "./api";
import { errorMessage, type Access } from "./resources";
import { asUTC, transcodingEngineLabels, type EffectiveVoip, type Profile, type TranscodingEngine } from "./routing-v2-model";

type Numbers = { original: string; normalized: string | null; egress: string | null };
type EvaluatedExpression = {
  side: "a" | "b";
  stage: "filter" | "route" | "egress";
  expression: string;
  matched: boolean;
};
type FilterExpression = Omit<EvaluatedExpression, "stage"> & { stage: "filter" };
type Decision = {
  a: Numbers;
  b: Numbers;
  selected: string | null;
  evaluations: { route_id: string; reason: string; expressions?: FilterExpression[] }[];
  attempts: { outbound: string; uri: string; from: string; a: string; b: string; attempt: number; expressions?: EvaluatedExpression[] }[];
  blocked_attempt?: { attempt: number; outbound: string; reason: string; field: string; message: string };
  evaluated_at_unix: number;
  media_profile?: string;
  effective_voip?: EffectiveVoip;
  requested_transcoding_engine?: TranscodingEngine;
  rejection?: { route_id?: string; code?: string | number; reason?: string; field?: string; message?: string };
  profile_sha256: string;
  artifact_sha256: string;
};
const expressionStage = { filter: "Filtro da rota", route: "Manipulação da rota", egress: "Manipulação da NAP" };
const reasons: Record<string, string> = {
  inbound_mismatch: "Outro ingresso",
  disabled: "Rota desativada",
  outside_period: "Fora do período de funcionamento",
  number_a_mismatch: "Filtro A sem correspondência",
  number_b_mismatch: "Filtro B sem correspondência",
  lower_precedence: "Menor precedência",
  selected: "Selecionada",
  invalid_egress_number: "Número de egresso inválido",
  no_matching_route: "Nenhuma rota elegível",
  invalid_called_number: "Número B recebido inválido",
  ingress_caller_id_not_allowed: "Identidade de origem recebida sem autorização",
  egress_caller_id_not_allowed: "Identidade de egresso sem autorização",
};

function NumberResult({ side, numbers }: { side: string; numbers: Numbers }) {
  return (
    <div>
      <h4>Número {side}</h4>
      <dl>
        <div><dt>Original</dt><dd><code>{numbers.original}</code></dd></div>
        <div><dt>Normalizado</dt><dd><code>{numbers.normalized ?? "Indisponível"}</code></dd></div>
        <div><dt>Egresso</dt><dd><code>{numbers.egress ?? "Indisponível"}</code></dd></div>
      </dl>
    </div>
  );
}

function ExpressionTrace({ expressions }: { expressions: EvaluatedExpression[] }) {
  return (
    <dl>{expressions.map(({ side, stage, expression, matched }) => (
      <div key={`${side}-${stage}`}>
        <dt>{expressionStage[stage]} · {side.toUpperCase()}</dt>
        <dd><code>{expression}</code> · {matched ? "Correspondência" : "Sem correspondência"}</dd>
      </div>
    ))}</dl>
  );
}

function DecisionResult({ decision, route }: { decision: Decision; route: Profile["routing_v2"] }) {
  const selected = route?.routes.find(({ id }) => id === decision.selected);
  return (
    <div className="route-review">
      <h3>Resultado</h3>
      <p role="status">{decision.selected ? `Rota selecionada ${decision.selected}` : "Nenhuma rota selecionada."}</p>
      {Number.isFinite(decision.evaluated_at_unix) &&
        <p>Instante avaliado <time>{new Date(decision.evaluated_at_unix * 1000).toISOString()}</time></p>}
      {decision.rejection && <p className="error" role="alert">
        {[decision.rejection.code, decision.rejection.route_id, decision.rejection.field, decision.rejection.message ??
          reasons[decision.rejection.reason ?? ""] ?? decision.rejection.reason].filter(Boolean).join(" · ")}
      </p>}
      <div className="route-columns">
        <NumberResult side="A" numbers={decision.a} />
        <NumberResult side="B" numbers={decision.b} />
      </div>
      {selected && <dl>
        <div><dt>Prioridade</dt><dd>{selected.priority}</dd></div>
        <div><dt>Perfil de mídia</dt><dd>{decision.media_profile ?? selected.media_profile}</dd></div>
        {decision.effective_voip && <div><dt>Codecs efetivos</dt>
          <dd>{decision.effective_voip.allowed_codecs.join(", ") || "Negociação sem filtro adicional"}
            {decision.effective_voip.transcode_to ? " → " + decision.effective_voip.transcode_to : ""}</dd></div>}
        {!!decision.effective_voip?.automatic_fallbacks?.length && <div><dt>Se faltar codec comum na oferta</dt>
          <dd>{decision.effective_voip.automatic_fallbacks.map(({ source, target }) =>
            source + " → " + target).join(", ")} · RTPengine W2</dd></div>}
        {decision.requested_transcoding_engine && <div><dt>Engine solicitada</dt>
          <dd>{transcodingEngineLabels[decision.requested_transcoding_engine]}</dd></div>}
        {(["a", "b"] as const).map((side) => {
          const { filter, manipulation } = selected[side];
          if (filter.kind !== "regex" && manipulation.kind !== "regex") return null;
          return <div key={side}><dt>Expressões configuradas para {side.toUpperCase()}</dt><dd>
            {filter.kind === "regex" && <code>{filter.pattern}</code>}
            {manipulation.kind === "regex" && <> <code>{manipulation.expression}</code></>}
          </dd></div>;
        })}
      </dl>}
      <details className="route-examples" open>
        <summary>Rotas avaliadas</summary>
        <dl>{decision.evaluations.map(({ route_id, reason, expressions }) => <div key={route_id}>
          <dt>{route_id}</dt><dd>{reasons[reason] ?? reason}</dd>
          {!!expressions?.length && <dd><ExpressionTrace expressions={expressions} /></dd>}
        </div>)}</dl>
      </details>
      {decision.attempts.length > 0 && <details className="route-examples" open>
        <summary>Destinos previstos</summary>
        <ol>{decision.attempts.map(({ attempt, outbound, uri, from, a, b, expressions }) => <li key={attempt}>
          <strong>{outbound}</strong> <code>{uri}</code> <span>A {a} · B {b}</span>
          <p>From <code>{from}</code></p>
          {!!expressions?.length && <ExpressionTrace expressions={expressions} />}
        </li>)}</ol>
      </details>}
      {decision.blocked_attempt && <div className="notice">
        <h4>Tentativa {decision.blocked_attempt.attempt} bloqueada</h4>
        <p>{decision.blocked_attempt.outbound} · {reasons[decision.blocked_attempt.reason] ?? decision.blocked_attempt.reason}</p>
        <p><code>{decision.blocked_attempt.field}</code> · {decision.blocked_attempt.message}</p>
        <p>Se o failover alcançar essa posição, o SBC encaminha a resposta SIP anterior.</p>
      </div>}
      <dl>
        <div><dt>SHA-256 do perfil</dt><dd><code>{decision.profile_sha256}</code></dd></div>
        <div><dt>SHA-256 do artefato</dt><dd><code>{decision.artifact_sha256}</code></dd></div>
      </dl>
    </div>
  );
}

export function RoutingV2Simulation({ access, revision, profile }: { access: Access; revision: Revision; profile: Profile }) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [decision, setDecision] = useState<Decision | null>(null);
  const legacyIngress = new Set(profile.routes?.map(({ inbound }) => inbound));
  const ingress = profile.trunks.filter(({ id, direction }) => direction === "inbound" && !legacyIngress.has(id));
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);

  async function simulate(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const abort = new AbortController();
    controller.current = abort;
    setPending(true);
    setError("");
    setDecision(null);
    try {
      const result = await request<{ revision_id: number; decision: Decision }>("/routing/simulate-v2", {
        token: access.token, method: "POST", signal: abort.signal, body: {
          revision_id: revision.id, inbound: String(data.get("inbound")),
          number_a: String(data.get("number_a")), number_b: String(data.get("number_b")),
          at: asUTC(String(data.get("at") ?? "")),
          call_id: String(data.get("call_id") ?? "") || undefined,
        },
      });
      if (!abort.signal.aborted) setDecision(result.decision);
    } catch (failure) {
      if (abort.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) access.expire();
      else setError(errorMessage(failure));
    } finally {
      if (!abort.signal.aborted) setPending(false);
    }
  }

  return (
    <section className="panel route-section">
      <h2>Simulação da revisão #{revision.id}</h2>
      <p className="muted">A simulação estática usa o perfil e o artefato desta revisão. Disponibilidade e CAC exigem observação das engines.</p>
      <form className="route-form" onSubmit={simulate}>
        <fieldset className="route-metadata" disabled={pending || ingress.length === 0}>
          <label>
            NAP Origem da simulação
            <select name="inbound" required>
              <option value="">Selecione um ingresso</option>
              {ingress.map(({ id }) => <option key={id}>{id}</option>)}
            </select>
          </label>
          <label>Número A recebido<input name="number_a" required maxLength={40} /></label>
          <label>Número B recebido<input name="number_b" required maxLength={40} /></label>
          <label>Data e horário (UTC)<input type="datetime-local" name="at" step={1} min="1970-01-01T00:00:00" max="2038-01-19T03:14:07" /></label>
          <label>Call-ID<input name="call_id" maxLength={255} pattern="[!-~]{1,255}" spellCheck={false} />
            <small>Obrigatório quando a rota selecionada usa um grupo ponderado.</small>
          </label>
        </fieldset>
        {ingress.length === 0 && <p className="muted">A revisão não possui NAPs de ingresso disponíveis para simulação V2.</p>}
        <button type="submit" className="primary preview-submit" disabled={pending || ingress.length === 0}>
          {pending ? "Simulando…" : "Simular revisão"}
        </button>
      </form>
      {error && <p className="error" role="alert">{error}</p>}
      {decision && <DecisionResult decision={decision} route={profile.routing_v2} />}
    </section>
  );
}
