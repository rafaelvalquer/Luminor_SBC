import { useEffect, useRef, useState } from "react";
import { APIError, request, type Revision } from "./api";
import { Data, errorMessage, useResource, type Access } from "./resources";
import { RevisionChanges, type RevisionComparison } from "./revision-comparison";
type Validation = { id: number; result: string; revision_id: number };
type Deployment = {
  id: number; revision_id: number; previous_revision_id?: number;
  operation: "publish" | "rollback"; status: "pending" | "applying" | "applied" | "failed" | "recovery_required";
  requested_at: string; finished_at?: string;
};
const deploymentEnabled = import.meta.env.VITE_ROUTING_V2_DEPLOY === "1";
const states: Record<Deployment["status"], string> = {
  pending: "Solicitação recebida. Aguarda aplicação.",
  applying: "Aplicação em andamento.",
  applied: "Revisão aplicada.",
  failed: "A operação falhou.",
  recovery_required: "A operação exige recuperação.",
};

type DeploymentState = { active: Deployment | null; latest: Deployment | null };
const operationKey = "luminor.routing-v2.accepted-operation";

function lastAcceptedOperation() {
  try {
    const id = Number(window.sessionStorage.getItem(operationKey));
    if (Number.isSafeInteger(id) && id > 0) return id;
  } catch { /* O navegador pode desativar o armazenamento da aba. */ }
  return null;
}

function unresolved(deployment: Deployment | null | undefined) {
  return deployment?.status === "pending" || deployment?.status === "applying" ||
    deployment?.status === "recovery_required";
}

export function useRouteDeployment({ token, expire }: Access, canEdit: boolean, enabledForTrunks = false) {
  const enabled = (deploymentEnabled || enabledForTrunks) && canEdit;
  const [state, setState] = useState<DeploymentState | null>(null);
  const [accepted, setAccepted] = useState(() => enabled ? lastAcceptedOperation() : null);
  const [tracked, setTracked] = useState<Deployment | null>(null);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [pollError, setPollError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const controller = useRef<AbortController | null>(null);

  useEffect(() => () => controller.current?.abort(), []);
  useEffect(() => {
    if (!enabled) return;
    const poll = new AbortController();
    let timer: number;
    async function observe() {
      try {
        const result = await request<DeploymentState>("/config/deployments", { token, signal: poll.signal });
        if (poll.signal.aborted) return;
        setState(result);
        setPollError("");
        if (result.latest?.status === "pending" || result.latest?.status === "applying") {
          timer = window.setTimeout(observe, 1000);
        }
        if (accepted && accepted !== result.latest?.id) {
          const own = await request<Deployment>(`/config/deployments/${accepted}`, { token, signal: poll.signal });
          if (!poll.signal.aborted) setTracked(own.id === accepted ? own : null);
        }
      } catch (failure) {
        if (poll.signal.aborted) return;
        if (failure instanceof APIError && failure.status === 401) expire();
        else if (failure instanceof APIError && failure.status === 404 && accepted) {
          try { window.sessionStorage.removeItem(operationKey); } catch { /* Armazenamento indisponível. */ }
          setAccepted(null);
          setTracked(null);
        } else setPollError(errorMessage(failure));
      }
    }
    void observe();
    return () => { poll.abort(); window.clearTimeout(timer); };
  }, [accepted, enabled, token, expire, refresh]);

  const checking = enabled && state === null;
  const busy = pending || checking || Boolean(pollError) || unresolved(state?.latest);
  async function deploy(kind: Deployment["operation"], id: number, restart: boolean) {
    if (!enabled || busy || !state || controller.current) return;
    setPending(true);
    setError("");
    const abort = new AbortController();
    controller.current = abort;
    try {
      const result = await request<Deployment>(`/config/${kind}`, {
        token, method: "POST", signal: abort.signal,
        body: { revision_id: id, restart_authorized: restart, expected_active_deployment_id: state.active?.id ?? 0 },
      });
      if (!abort.signal.aborted) {
        setAccepted(result.id);
        setTracked(result);
        setState({ active: state.active, latest: result });
        try { window.sessionStorage.setItem(operationKey, String(result.id)); } catch { /* Armazenamento indisponível. */ }
      }
    } catch (failure) {
      if (abort.signal.aborted) return;
      setState(null);
      if (failure instanceof APIError && failure.status === 401) expire();
      else if (failure instanceof APIError && failure.status === 409) {
        setError("A publicação foi recusada. Confira a revisão aplicada e o estado da última operação.");
      } else setError(errorMessage(failure));
    } finally {
      controller.current = null;
      if (!abort.signal.aborted) {
        setPending(false);
        setRefresh((value) => value + 1);
      }
    }
  }

  return {
    enabled, active: state?.active, operation: state?.latest, busy, pending, checking, pollError, error, deploy,
    tracked: tracked && tracked.id === accepted && tracked.id !== state?.latest?.id ? tracked : null,
    resume: () => setRefresh((value) => value + 1),
  };
}

type RouteDeployment = ReturnType<typeof useRouteDeployment>;

export function RouteDeploymentStatus({ deployment }: { deployment: RouteDeployment }) {
  const { enabled, active, operation, tracked, busy, pending, checking, pollError, error, deploy, resume } = deployment;
  const [restart, setRestart] = useState(false);
  if (!enabled) return null;
  const rollbackId = active?.previous_revision_id;
  return (
    <section className="panel route-section">
      <h2>Acompanhamento de publicação</h2>
      {pending && <p role="status">Solicitando operação…</p>}
      {checking && !pollError && <p role="status">Consultando o estado das publicações…</p>}
      {active && <p>Última revisão aplicada: #{active.revision_id}</p>}
      {operation && <div role="status" className="notice">
        <p>Operação #{operation.id} · Revisão #{operation.revision_id}</p>
        <p>{operation.operation === "rollback" && operation.status === "applied"
          ? "Revisão anterior restaurada." : states[operation.status]}</p>
        {operation.finished_at && <p>Concluída em <time dateTime={operation.finished_at}>{operation.finished_at}</time></p>}
      </div>}
      {tracked && <p role="status">Operação solicitada nesta aba #{tracked.id} · Revisão #{tracked.revision_id} · {states[tracked.status]}</p>}
      {error && <p className="error" role="alert">{error}</p>}
      {pollError && <p className="error" role="alert">{pollError}</p>}
      <button type="button" disabled={pending} onClick={resume}>Atualizar publicações</button>
      {rollbackId && rollbackId !== active?.revision_id && <div className="route-form">
        <label className="route-checkbox">
          <input type="checkbox" checked={restart} disabled={busy} onChange={(event) => setRestart(event.currentTarget.checked)} />
          Autorizar reinício da sinalização para restauração
        </label>
        <button type="button" className="preview-submit" disabled={busy || !restart}
          onClick={() => { setRestart(false); void deploy("rollback", rollbackId, restart); }}>Restaurar revisão #{rollbackId}</button>
      </div>}
    </section>
  );
}

export function RouteRevisionReview({ access, base, target, deployment, rc2Draft, projectArtifact, sourceGeneration }: {
  access: Access; base: number; target: Revision; deployment: RouteDeployment; rc2Draft: boolean;
  projectArtifact?: (comparison: RevisionComparison) => RevisionComparison;
  sourceGeneration?: number;
}) {
  const [validation, setValidation] = useState<Validation | null>(null);
  const [validating, setValidating] = useState(false);
  const [error, setError] = useState("");
  const [compareRefresh, setCompareRefresh] = useState(0);
  const [restartGeneration, setRestartGeneration] = useState<number | null>(null);
  const controller = useRef<AbortController | null>(null);
  const activeRevision = deployment.active?.revision_id;
  const comparisonBase = activeRevision ?? base;
  const generation = deployment.active?.id ?? 0;
  const restart = restartGeneration === generation;
  const comparison = useResource<RevisionComparison>(access, `/config/versions/${target.id}/compare?base=${comparisonBase}`, compareRefresh);
  useEffect(() => () => controller.current?.abort(), []);
  const sourceChanged = sourceGeneration !== undefined && generation !== sourceGeneration;
  const canPublish = !sourceChanged && deployment.enabled && !rc2Draft && validation?.result === "approved" && activeRevision !== target.id;

  async function validate() {
    setValidating(true);
    setError("");
    const abort = new AbortController();
    controller.current = abort;
    try {
      const result = await request<Validation>("/config/validate", {
        token: access.token, signal: abort.signal, method: "POST", body: { revision_id: target.id },
      });
      if (!abort.signal.aborted) setValidation(result);
    } catch (failure) {
      if (abort.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) access.expire();
      else {
        setValidation(null);
        setError(errorMessage(failure));
      }
    } finally {
      if (!abort.signal.aborted) setValidating(false);
    }
  }

  return (
    <div className="route-review">
      <h3>Validação da revisão #{target.id}</h3>
      {rc2Draft && <p className="muted">A publicação deste rascunho RC.2 está bloqueada até a homologação da ativação.</p>}
      <div className="route-actions">
        <button type="button" disabled={validating || validation?.result === "approved"}
          onClick={() => void validate()}>{validating ? "Validando…" : "Validar com a engine"}</button>
        {validation && validation.result !== "approved" && <p role="alert">A engine recusou a validação.</p>}
        {validation?.result === "approved" && <p role="status">Validação aprovada.</p>}
      </div>
      {error && <p className="error" role="alert">{error}</p>}
      {sourceChanged && <p role="alert">A configuração aplicada mudou. Reabra o gerenciador e revise a rota antes de publicar.</p>}
      <h3>Comparação com a revisão #{comparisonBase}</h3>
      <Data resource={comparison}>{(result) => <>
        <p>{result.restart_required ? "Os artefatos comparados são diferentes." : "Os artefatos comparados são idênticos."}</p>
        {activeRevision !== undefined && result.restart_required &&
          <p>A aplicação exige reinício da sinalização.</p>}
        <dl>
          <div><dt>SHA-256 do perfil</dt><dd><code>{target.profile_sha256}</code></dd></div>
          <div><dt>SHA-256 do artefato</dt><dd><code>{target.opensips_sha256}</code></dd></div>
        </dl>
        <RevisionChanges comparison={projectArtifact ? projectArtifact(result) : result} />
        {canPublish && <div className="route-form">
          {activeRevision === undefined && <p>A primeira publicação exige autorização de reinício.</p>}
          <label className="route-checkbox">
            <input type="checkbox" checked={restart} disabled={deployment.busy}
              onChange={(event) => setRestartGeneration(event.currentTarget.checked ? generation : null)} />
            Autorizar reinício da sinalização para esta operação
          </label>
          <button type="button" className="primary preview-submit"
            disabled={deployment.busy || ((activeRevision === undefined || result.restart_required) && !restart)}
            onClick={() => { setRestartGeneration(null); void deployment.deploy("publish", target.id, restart); }}>
            Publicar revisão #{target.id}
          </button>
        </div>}
      </>}</Data>
      {comparison && "error" in comparison &&
        <button type="button" onClick={() => setCompareRefresh(compareRefresh + 1)}>Recarregar comparação</button>}
    </div>
  );
}
