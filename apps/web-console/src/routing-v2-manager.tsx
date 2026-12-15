import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type CompilerDiagnostic, type Revision } from "./api";
import { Data, errorMessage, useResource, type Access } from "./resources";
import { EgressPolicyForm } from "./routing-v2-egress-form";
import {
  hasRC2Media, maxRoutes, newRoute, targetKind, targetName, transcodingEngineLabels,
  type EgressNumberPolicy, type Profile, type RoutingRoute, type TranscodingEngine,
} from "./routing-v2-model";
import { RouteForm } from "./routing-v2-route-form";
import { RouteDeploymentStatus, RouteRevisionReview, useRouteDeployment } from "./routing-v2-review";
import { RoutingV2Simulation } from "./routing-v2-simulation";
import { TranscodingDiagnostics } from "./transcoding-diagnostics";
import type { RevisionComparison } from "./revision-comparison";

type ProfileRevision = Revision & { profile: Profile };
type RouteDeployment = ReturnType<typeof useRouteDeployment>;

type ArtifactProjection = (comparison: RevisionComparison) => RevisionComparison;

export function RoutingManager({ access, canEdit, projectArtifact }: {
  access: Access; canEdit: boolean; projectArtifact?: ArtifactProjection;
}) {
  const [cursor, setCursor] = useState<number | null>(null);
  const [selectedRevision, setSelectedRevision] = useState<Revision | null>(null);
  const [refresh, setRefresh] = useState(0);
  const deployment = useRouteDeployment(access, canEdit);
  const revisions = useResource<Revision[]>(access, `/config/versions${cursor ? `?before=${cursor}` : ""}`, refresh);
  const items = revisions && "data" in revisions ? revisions.data : [];
  const revision = selectedRevision ?? items[0];

  function refreshRevisions() {
    if (revision) setSelectedRevision(revision);
    setRefresh((value) => value + 1);
  }

  return (
    <>
      <RouteDeploymentStatus key={deployment.active?.id} deployment={deployment} />
      <section className="panel route-section">
        <h2>Revisão de origem</h2>
        <div className="route-actions">
          <Data resource={revisions}>{() => revision ? <label className="route-revision">
            Revisão
            <select value={revision.id} onChange={(event) => {
              const next = items.find(({ id }) => id === Number(event.currentTarget.value));
              if (next) setSelectedRevision(next);
            }}>
              {!items.some(({ id }) => id === revision.id) &&
                <option value={revision.id}>#{revision.id} · {revision.description}</option>}
              {items.map((item) => <option key={item.id} value={item.id}>#{item.id} · {item.description}</option>)}
            </select>
          </label> : <p className="muted">Nenhuma revisão disponível.</p>}</Data>
          <button type="button" onClick={refreshRevisions}>
            {revisions && "error" in revisions ? "Tentar novamente" : "Atualizar revisões"}
          </button>
          {cursor !== null && <button type="button" onClick={() => { setCursor(null); setSelectedRevision(null); }}>Mais recentes</button>}
          {items.length === 50 && <button type="button" onClick={() => {
            setCursor(items[49].id);
            setSelectedRevision(null);
          }}>Revisões anteriores</button>}
        </div>
      </section>
      {revision && <RoutingRevision key={revision.id}
        access={access} revisionId={revision.id} canEdit={canEdit} deployment={deployment} projectArtifact={projectArtifact} />}
    </>
  );
}

function RoutingRevision({ access, revisionId, canEdit, deployment, projectArtifact }: {
  access: Access; revisionId: number; canEdit: boolean; deployment: RouteDeployment; projectArtifact?: ArtifactProjection;
}) {
  const [refresh, setRefresh] = useState(0);
  const revision = useResource<ProfileRevision>(access, `/config/versions/${revisionId}`, refresh);
  return (
    <>
      <Data resource={revision}>{(item) =>
        <RouteDraft access={access} revision={item} canEdit={canEdit} deployment={deployment} projectArtifact={projectArtifact} />}</Data>
      {revision && "error" in revision && <button type="button" onClick={() => setRefresh(refresh + 1)}>Recarregar perfil</button>}
    </>
  );
}

function nextCopyId(id: string, rows: RoutingRoute[]) {
  let suffix = 1;
  const candidate = () => `${id.slice(0, 32 - String(suffix).length - "-copia-".length)}-copia-${suffix}`;
  while (rows.some((item) => item.id === candidate())) suffix += 1;
  return candidate();
}

type OpenEditor = { initial: RoutingRoute; index: number; generation: number };

function RouteDraft({ access: { token, expire }, revision, canEdit, deployment, projectArtifact }: {
  access: Access; revision: ProfileRevision; canEdit: boolean; deployment: RouteDeployment; projectArtifact?: ArtifactProjection;
}) {
  const [rows, setRows] = useState(() => revision.profile.routing_v2?.routes ?? []);
  const [selected, setSelected] = useState<OpenEditor | null>(null);
  const [policies, setPolicies] = useState(() => revision.profile.egress_number_policies ?? {});
  const [mediaChoices, setMediaChoices] = useState<Record<string, TranscodingEngine>>({});
  const [egressNAP, setEgressNAP] = useState("");
  const [selectedEgress, setSelectedEgress] = useState<string | null>(null);
  const [migration, setMigration] = useState<string[]>([]);
  const [compiled, setCompiled] = useState<ProfileRevision | null>(null);
  const [reviewSaved, setReviewSaved] = useState(false);
  const simulationRevision = compiled ?? revision;
  const [pending, setPending] = useState(false);
  const deploying = deployment.busy;
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const [diagnostics, setDiagnostics] = useState<CompilerDiagnostic[]>([]);
  const heading = useRef<HTMLHeadingElement>(null);
  const egressHeading = useRef<HTMLHeadingElement>(null);
  const egressListHeading = useRef<HTMLHeadingElement>(null);
  const egressTrigger = useRef<HTMLElement | null>(null);
  const generation = useRef(0);
  const requestController = useRef<AbortController | null>(null);
  const editTrigger = useRef<HTMLButtonElement | null>(null);
  const legacyInbound = [...new Set(revision.profile.routes?.map(({ inbound }) => inbound))];
  const conflicts = legacyInbound.filter((inbound) => rows.some((row) => row.enabled && row.inbound === inbound));
  const policyChanges = JSON.stringify(policies) !== JSON.stringify(revision.profile.egress_number_policies ?? {});
  const routeChanges = JSON.stringify(rows) !== JSON.stringify(revision.profile.routing_v2?.routes ?? []);
  const mediaChanges = Object.keys(mediaChoices).length > 0;
  const changes = policyChanges || routeChanges || mediaChanges;
  const mediaProfiles = Object.entries(revision.profile.media_profiles ?? {});
  const editorOpen = selected !== null || selectedEgress !== null;
  const outgoingNAPs = revision.profile.trunks.filter(({ direction }) => direction === "outbound");
  const selectedField = selected ? `routing_v2.routes[${selected.index}].` : "";

  useEffect(() => () => requestController.current?.abort(), []);
  useEffect(() => {
    if (selected) heading.current?.focus();
    else editTrigger.current?.focus();
  }, [selected]);

  useEffect(() => {
    if (selectedEgress) egressHeading.current?.focus();
    else if (egressTrigger.current?.isConnected && !egressTrigger.current.matches(":disabled")) egressTrigger.current.focus();
    else if (egressTrigger.current) egressListHeading.current?.focus();
  }, [selectedEgress]);

  function openEgress(trunk: string, trigger?: HTMLElement) {
    egressTrigger.current = trigger ?? (document.activeElement instanceof HTMLElement ? document.activeElement : null);
    setSelectedEgress(trunk);
  }

  function open(index: number, initial: RoutingRoute, trigger?: HTMLButtonElement) {
    if (trigger) editTrigger.current = trigger;
    generation.current += 1;
    setSelected({ initial, index, generation: generation.current });
  }

  function close() {
    setSelected(null);
  }

  function clearCompilation() {
    setCompiled(null);
    setNotice("");
    setError("");
    setDiagnostics([]);
  }

  function update(nextRows: RoutingRoute[]) {
    setRows(nextRows);
    clearCompilation();
  }

  function updateEgress(trunk: string, policy?: EgressNumberPolicy) {
    const nextPolicies = { ...policies };
    if (policy) nextPolicies[trunk] = policy;
    else delete nextPolicies[trunk];
    setPolicies(nextPolicies);
    if (trunk === egressNAP) setEgressNAP("");
    clearCompilation();
    setSelectedEgress(null);
  }

  function updateMediaEngine(name: string, engine: TranscodingEngine) {
    const next = { ...mediaChoices };
    const initial = revision.profile.media_profiles?.[name]?.transcoding_engine ?? "standard";
    if (engine === initial) delete next[name];
    else next[name] = engine;
    setMediaChoices(next);
    clearCompilation();
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending || editorOpen || !changes || !canEdit) return;
    if (conflicts.some((inbound) => !migration.includes(inbound))) {
      setError("Confirme a substituição das rotas legadas para as NAPs de origem indicadas.");
      return;
    }
    const profile: Profile = { ...revision.profile };
    if (routeChanges) profile.routing_v2 = { ...revision.profile.routing_v2, routes: rows };
    if (policyChanges) profile.egress_number_policies = policies;
    if (mediaChanges) {
      profile.media_profiles = Object.fromEntries(mediaProfiles.map(([name, media]) => [
        name, Object.hasOwn(mediaChoices, name) ? { ...media, transcoding_engine: mediaChoices[name] } : media,
      ]));
    }
    if (conflicts.length > 0) {
      profile.routes = profile.routes?.filter(({ inbound }) => !conflicts.includes(inbound));
    }
    const description = String(new FormData(event.currentTarget).get("description") ?? "").trim();
    if (!description) {
      setError("Informe a descrição da revisão.");
      return;
    }
    const controller = new AbortController();
    requestController.current = controller;
    setPending(true);
    setError("");
    setDiagnostics([]);
    setNotice("");
    try {
      const result = await request<Revision>("/config/drafts", {
        token, signal: controller.signal, method: "POST", validationDetails: true, body: { description, profile },
      });
      if (controller.signal.aborted) return;
      setCompiled({ ...result, profile });
      setNotice(`Rascunho #${result.id} criado.`);
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) {
        expire();
        return;
      }
      setError(errorMessage(failure));
      if (failure instanceof APIError && failure.diagnostics.length > 0) {
        setDiagnostics(failure.diagnostics);
        const location = /^routing_v2\.routes\[([0-9]+)]/.exec(failure.diagnostics[0].field);
        const index = location ? Number(location[1]) : -1;
        if (rows[index]) open(index, rows[index]);
        const egressField = /^egress_number_policies\.([a-z][a-z0-9_-]{0,31})(?:\.|$)/;
        const trunk = failure.diagnostics.map(({ field }) => egressField.exec(field)?.[1])
          .find((name) => outgoingNAPs.some(({ id }) => id === name));
        if (trunk && !rows[index]) openEgress(trunk, egressListHeading.current ?? undefined);
      }
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return (
    <>
      {mediaProfiles.length > 0 && <section className="panel route-section" aria-labelledby="media-profiles-heading">
        <h2 id="media-profiles-heading">Perfis de mídia</h2>
        <p className="muted">Na RC.2, a Standard usa a biblioteca de referência e a Luminor Optimized usa a variante
          otimizada para conversão G.729.</p>
        {(mediaChanges || hasRC2Media(revision.profile)) && <p className="muted">
          A escolha RC.2 pode ser validada em rascunho. A ativação e a engine efetiva aguardam homologação.
        </p>}
        <div className="table-scroll">
          <table>
            <thead><tr><th scope="col">Perfil</th><th scope="col">Engine solicitada</th></tr></thead>
            <tbody>{mediaProfiles.map(([name, media]) => {
              const engine = Object.hasOwn(mediaChoices, name) ? mediaChoices[name] : media.transcoding_engine ?? "standard";
              return <tr key={name}>
                <th scope="row">{name}</th>
                <td>{canEdit ? <select aria-label={`Engine do perfil ${name}`} value={engine}
                  disabled={pending || deploying || editorOpen}
                  onChange={(event) => updateMediaEngine(name, event.currentTarget.value as TranscodingEngine)}>
                  <option value="standard">{transcodingEngineLabels.standard}</option>
                  <option value="luminor_optimized">{transcodingEngineLabels.luminor_optimized}</option>
                </select> : transcodingEngineLabels[engine]}</td>
              </tr>;
            })}</tbody>
          </table>
        </div>
        <TranscodingDiagnostics access={{ token, expire }} />
      </section>}
      <section className="panel route-section">
        <div className="route-section-heading">
          <h2>Rotas da revisão #{revision.id}</h2>
          {canEdit && <button className="primary" type="button" disabled={pending || deploying || editorOpen || rows.length >= maxRoutes}
            onClick={(event) => open(-1, newRoute(), event.currentTarget)}>Nova rota</button>}
        </div>
        {!canEdit && <p className="muted">Seu papel permite consultar e simular revisões.</p>}
        {rows.length === 0 ? <p className="muted">Esta revisão não contém rotas V2.</p> :
          <div className="table-scroll">
            <table>
              <thead><tr><th scope="col">Rota</th><th scope="col">NAP Origem</th><th scope="col">Destino</th>
                <th scope="col">Prioridade</th><th scope="col">Estado</th><th scope="col">Ações</th></tr></thead>
              <tbody>{rows.map((row, index) => (
                <tr key={row.id}>
                  <th scope="row">{row.name}<small className="route-id muted">{row.id}</small></th>
                  <td>{row.inbound}</td>
                  <td>{targetKind(row.target) === "group" && <span className="muted">Grupo </span>}{targetName(row.target)}</td>
                  <td>{row.priority}</td>
                  <td><span className={row.enabled ? "status good" : "status"}>{row.enabled ? "Ativa" : "Inativa"}</span></td>
                  <td>
                    <div className="route-actions">
                      <button type="button" aria-label={`${canEdit ? "Editar" : "Consultar"} ${row.name}`}
                        disabled={pending || deploying || editorOpen}
                        onClick={(event) => open(index, row, event.currentTarget)}>{canEdit ? "Editar" : "Consultar"}</button>
                      {canEdit && <>
                        <button type="button" aria-label={`Duplicar ${row.name}`} disabled={pending || deploying || editorOpen || rows.length >= maxRoutes}
                          onClick={(event) => open(-1, { ...row, id: nextCopyId(row.id, rows), name: `${row.name.slice(0, 72)} (cópia)`, enabled: false }, event.currentTarget)}>
                          Duplicar
                        </button>
                        <button type="button" aria-label={`${row.enabled ? "Desativar" : "Ativar"} ${row.name}`}
                          disabled={pending || deploying || editorOpen} onClick={() => update(rows.map((item) =>
                            item.id === row.id ? { ...item, enabled: !item.enabled } : item))}>{row.enabled ? "Desativar" : "Ativar"}</button>
                        <button type="button" aria-label={`Excluir ${row.name}`} disabled={pending || deploying || editorOpen}
                          onClick={() => update(rows.filter((item) => item.id !== row.id))}>Excluir</button>
                      </>}
                    </div>
                  </td>
                </tr>
              ))}</tbody>
            </table>
          </div>}
      </section>

      {(canEdit || Object.keys(policies).length > 0) && <section className="panel route-section">
        <h2 tabIndex={-1} ref={egressListHeading}>Políticas por NAP de egresso</h2>
        {canEdit && <p className="muted">
          Destinos diretos e grupos sem retry aceitam políticas de A e B. Grupos com retry aceitam políticas de B por membro.
        </p>}
        {Object.keys(policies).map((trunk) => (
          <div className="route-actions" key={trunk}>
            <span>{trunk}</span>
            <button type="button" disabled={pending || deploying || editorOpen}
              onClick={(event) => openEgress(trunk, event.currentTarget)}>
              {canEdit ? `Editar política de ${trunk}` : `Consultar política de ${trunk}`}
            </button>
          </div>
        ))}
        {canEdit && outgoingNAPs.some(({ id }) => !Object.hasOwn(policies, id)) && <div className="route-actions">
          <label className="route-revision">NAP de egresso
            <select value={egressNAP} disabled={pending || deploying || editorOpen}
              onChange={(event) => setEgressNAP(event.currentTarget.value)}>
              <option value="">Selecione uma NAP</option>
              {outgoingNAPs.filter(({ id }) => !Object.hasOwn(policies, id)).map(({ id }) =>
                <option key={id} value={id}>{id}</option>)}
            </select>
          </label>
          <button type="button" disabled={pending || deploying || editorOpen || !egressNAP}
            onClick={(event) => openEgress(egressNAP, event.currentTarget)}>Nova política de egresso</button>
        </div>}
      </section>}

      {selectedEgress && <section className="panel route-section">
        <h2 ref={egressHeading} tabIndex={-1}>Política de egresso de {selectedEgress}</h2>
        <EgressPolicyForm key={selectedEgress} trunk={selectedEgress}
          initial={Object.hasOwn(policies, selectedEgress) ? policies[selectedEgress] : undefined}
          diagnostics={diagnostics} readOnly={!canEdit} close={() => setSelectedEgress(null)}
          save={(policy) => updateEgress(selectedEgress, policy)}
          remove={() => updateEgress(selectedEgress)} />
      </section>}

      {selected && <section className="panel route-section">
        <h2 tabIndex={-1} ref={heading}>{selected.index < 0 ? "Nova rota" : `Rota ${selected.initial.name}`}</h2>
        <RouteForm key={selected.generation} initial={selected.initial} profile={revision.profile}
          diagnostics={diagnostics.filter(({ field }) => field.startsWith(selectedField))
            .map((item) => ({ ...item, field: item.field.slice(selectedField.length) }))}
          readOnly={!canEdit} usedIds={new Set(rows.filter((_, index) => index !== selected.index).map(({ id }) => id))}
          close={close} save={(route) => {
            update(selected.index < 0 ? [...rows, route] : rows.map((item, index) => index === selected.index ? route : item));
            close();
          }} />
      </section>}

      {canEdit && <section className="panel route-section">
        <h2>Criar rascunho</h2>
        {changes && !compiled && <p className="muted" role="status">Alterações locais na cópia da revisão #{revision.id}.</p>}
        <form className="route-form" onSubmit={submit}>
          {conflicts.length > 0 && <fieldset className="route-number-fields">
            <legend>Migração das NAPs de origem</legend>
            {conflicts.map((inbound) => <label className="route-checkbox" key={inbound}>
              <input type="checkbox" disabled={pending || Boolean(compiled)} checked={migration.includes(inbound)} onChange={(event) => {
                setMigration(event.currentTarget.checked ? [...migration, inbound] : migration.filter((item) => item !== inbound));
                setError("");
              }} />
              Substituir as rotas legadas de {inbound} pelas rotas V2 nesta cópia
            </label>)}
          </fieldset>}
          <label>
            Descrição da revisão
            <input name="description" required maxLength={200} disabled={pending || Boolean(compiled)} />
          </label>
          <button type="submit" className="primary preview-submit"
            disabled={pending || !changes || editorOpen || Boolean(compiled)}>{pending ? "Compilando…" : "Compilar e criar rascunho"}</button>
        </form>
        {error && <div className="error route-feedback" role="alert">
          <p>{error}</p>
          {diagnostics.length > 0 && <ul>{diagnostics.map(({ field, code, message }, index) =>
            <li key={`${code}-${index}`}><code>{field}</code> · {message}</li>)}</ul>}
        </div>}
        {notice && <p role="status" className="route-feedback">{notice}</p>}
        {compiled && <RouteRevisionReview access={{ token, expire }} base={revision.id} target={compiled}
          deployment={deployment} rc2Draft={hasRC2Media(compiled.profile)} projectArtifact={projectArtifact} />}
      </section>}
      {canEdit && (hasRC2Media(revision.profile) || (deployment.enabled && revision.profile.routing_v2))
        && !changes && !compiled && <section className="panel route-section">
        <button type="button" aria-expanded={reviewSaved} onClick={() => setReviewSaved(!reviewSaved)}>
          {hasRC2Media(revision.profile) ? `Revisar rascunho RC.2 #${revision.id}` : `Revisar publicação da revisão #${revision.id}`}
        </button>
        {reviewSaved && <RouteRevisionReview access={{ token, expire }} base={revision.id} target={revision}
          deployment={deployment} rc2Draft={hasRC2Media(revision.profile)} projectArtifact={projectArtifact} />}
      </section>}

      {simulationRevision.profile.routing_v2 &&
        <RoutingV2Simulation key={simulationRevision.id} access={{ token, expire }}
          revision={simulationRevision} profile={simulationRevision.profile} />}
    </>
  );
}
