import { useEffect, useRef, useState } from "react";
import { APIError, request, type Revision } from "../../../src/api";
import { Data, useResource, type Access } from "../../../src/resources";
import { RouteRevisionReview, useRouteDeployment } from "../../../src/routing-v2-review";
import { SimpleRoutingManager } from "../../../src/routing-v2-manager";
import { hasRC2Media, type Profile } from "../../../src/routing-v2-model";
import { Button, Field, Modal, Select, Tabs } from "../design/controls";
import { DataTable, Notice, Panel, ResourceState } from "../design/operations";
import { ProfilePicker, record, scalar, type ProfileRevision } from "./profile";
import { TrunkDraft } from "./trunk-draft";
import { TrunkRegistration, type NewRegistration } from "./trunk-registration";
import { logicalTrunks, type LogicalTrunk, type TrunkDirection } from "./trunk-pairs";
import { projectArtifact } from "./artifact";
import { RoutingCatalog } from "./routing-catalog";
import { sampleIntervalMs, type Overview } from "../dashboard/overview-data";
import { ListenerContext, mediaAssignments, TrunkMediaContext, trunkListeners, TrunkSourceContext } from "./trunk-resources";
import "./shared.css";
import "./trunk-editor.css";

type Context = { access: Access; refresh: number };
type Filter = "all" | TrunkDirection;
type Sort = "name" | "address";

type Deployment = ReturnType<typeof useRouteDeployment>;
type DeploymentRead = { active: { revision_id: number } | null; latest: { status: string; revision_id: number } | null };
type TrunkDialog = { mode: "show" | "registration"; entry: LogicalTrunk };
const editorRoot = "/configuration/trunks/";
function goToEditor(id?: string) { window.location.hash = "#" + editorRoot + (id ? "edit/" + id : "new"); }
function closeEditor() { window.location.hash = "#/configuration"; }

function registrationTarget(profile: Profile, applied: boolean, entry?: LogicalTrunk) {
  const egress = entry?.pair ? profile.trunks.find((item) => item.id === entry.pair?.egress) : entry?.trunk;
  return applied && egress?.direction === "outbound" && (egress.transport ?? "udp") === "udp" ? egress.id : undefined;
}
const filters = [{ value: "all", label: "Todos" }, { value: "inbound", label: "Entrada" }, { value: "outbound", label: "Saída" }, { value: "bidirectional", label: "Bidirecional" }] as const;
const sorts = [{ value: "name", label: "Nome" }, { value: "address", label: "Endereço" }] as const;

function Trunks({ revision, access, canEdit, applied, latest }: {
  revision: ProfileRevision; access: Access; canEdit: boolean; applied: boolean; latest: DeploymentRead["latest"] | undefined;
}) {
  const { profile } = revision;
  const [direction, setDirection] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("name");
  const [query, setQuery] = useState("");
  const [editor, setEditor] = useState<TrunkDialog | null>(null);
  const currentEntry = editor?.entry;
  const current = currentEntry?.trunk;
  const all = logicalTrunks(profile);
  const probes = record(profile.trunk_probes);
  const observeProbes = applied && probes.report_state === true;
  const [probeRefresh, setProbeRefresh] = useState(0);
  useEffect(() => {
    if (!observeProbes) return;
    const timer = window.setInterval(() => setProbeRefresh((value) => value + 1), sampleIntervalMs);
    return () => window.clearInterval(timer);
  }, [observeProbes]);
  const observation = useResource<Overview>(access, observeProbes ? "/system/overview" : null, probeRefresh);
  const rows = observation && "data" in observation && Array.isArray(observation.data.trunks) ? observation.data.trunks : [];
  const probeStatuses = new Map(rows.filter((row) => row.probe_revision === revision.id).map((row) => [row.name, row.status]));

  const endpoints = record(profile.resolved_endpoints);
  const normalized = query.trim().toLocaleLowerCase("pt-BR");
  const entries = all.filter((entry) => {
    const values = record(entry.trunk);
    return (direction === "all" || entry.direction === direction) &&
      [entry.id, values.address, endpoints[scalar(values.address)], values.port, entry.trunk.transport ?? "udp",
        values.listener, values.source_group].some((value) =>
        (typeof value === "number" || typeof value === "string") && String(value).toLocaleLowerCase("pt-BR").includes(normalized));
  })
    .sort((a, b) => (sort === "name" ? a.id.localeCompare(b.id) : scalar(record(a.trunk).address).localeCompare(scalar(record(b.trunk).address))));
  const currentValues = record(current);
  const approvedAddress = endpoints[scalar(currentValues.address)];

  const registrationID = registrationTarget(profile, applied, currentEntry);
  return <Panel title="Trunks cadastrados" actions={canEdit &&
    <Button tone="primary" onClick={() => goToEditor()}>Adicionar SIP Trunk</Button>}>
    <p className="muted">{applied ? `Configuração aplicada · Revisão #${revision.id}` :
      `Última revisão cadastrada #${revision.id} · Nenhuma aplicação confirmada`}.</p>
    <div className="v2-filter-row"><Field label="Pesquisar trunk" type="search"
      hint="Nome, endereço, porta, transporte, listener ou grupo de origens"
      value={query} onChange={(event) => setQuery(event.target.value)} />
      <Select label="Direção" value={direction} options={filters} onChange={setDirection} />
      <Select label="Ordenar por" value={sort} options={sorts} onChange={setSort} /></div>
    <p className="muted" role="status">{entries.length} de {all.length} trunks na revisão.</p>
    {entries.length === 0 ? <ResourceState state="empty" message={all.length ?
      "Nenhum trunk corresponde aos filtros." : "Nenhum trunk cadastrado."} /> :
      <DataTable label="SIP Trunks" rows={entries} rowKey={(entry) => entry.id} columns={[
      { id: "id", label: "Trunk", cell: (entry) => <Button onClick={() => setEditor({ mode: "show", entry })}>{entry.id}</Button> },
      { id: "dir", label: "Direção", cell: (entry) => entry.direction === "bidirectional" ? "Bidirecional" : entry.direction === "inbound" ? "Entrada" : "Saída" },
      { id: "addr", label: "Domínio", cell: (entry) => <code>{scalar(record(entry.trunk).address)}</code> },
      { id: "port", label: "Porta", cell: (entry) => scalar(record(entry.trunk).port) },
      { id: "transport", label: "Transporte", cell: (entry) => (entry.trunk.transport ?? "udp").toUpperCase() },
      { id: "listener", label: "Listener", cell: (entry) => scalar(record(entry.trunk).listener) },
      { id: "auth", label: "Autenticação", cell: (entry) => authentication(record(entry.trunk)) },
      { id: "probe", label: "Keep Alive", cell: (entry) => {
        const probeID = entry.pair?.egress ?? entry.id;
        if (!Array.isArray(probes.trunks) || !probes.trunks.includes(probeID)) return "Desativado";
        const state = probeStatuses.get(probeID);
        const summary = `SIP OPTIONS · ${String(record(probes.intervals)[probeID] ?? probes.interval)} s`;
        const label = state === "active" ? "Respondendo" : state === "unavailable" ? "Falha na sonda" :
          state === "pending" ? "Aguardando sonda" : "Sem observação";
        return observeProbes ? `${summary} · ${label}` : summary;
      } },
      { id: "registration", label: "Registro SIP", cell: (entry) => registrationTarget(profile, applied, entry)
        ? <Button aria-label={`Registro SIP de ${entry.id}`} onClick={() => setEditor({ mode: "registration", entry })}>Consultar</Button> : "—" },
      { id: "configuration", label: "Configuração", cell: () => latest?.revision_id === revision.id
        ? latest.status === "pending" || latest.status === "applying" ? "Pendente" :
          latest.status === "failed" || latest.status === "recovery_required" ? "Falha na aplicação" :
          applied ? "Aplicada" : "Aplicação não confirmada"
        : applied ? "Aplicada" : "Aplicação não confirmada" },
      ...(canEdit ? [{ id: "actions", label: "Ações", cell: (entry: LogicalTrunk) =>
        <Button aria-label={`Editar ${entry.id}`} onClick={() => goToEditor(entry.id)}>Editar</Button> }] : []),
    ]} />}
    {editor && <Modal title={editor.mode === "registration" ? "Registro SIP de " + editor.entry.id : "Trunk " + editor.entry.id}
      close={() => setEditor(null)} drawer>
      {editor.mode === "registration" && registrationID &&
        <TrunkRegistration key={registrationID} trunkID={registrationID} access={access} canEdit={canEdit} />}
      {current && editor.mode === "show" && <dl className="v2-details">
        {currentEntry?.pair && <div><dt>Referências nas rotas</dt><dd>Entrada {currentEntry.pair.ingress} · Saída {currentEntry.pair.egress}</dd></div>}
        <div><dt>Endereço</dt><dd>{scalar(currentValues.address)}</dd></div>
        {typeof approvedAddress === "string" && <div><dt>IPv4 aprovado</dt><dd>{approvedAddress}</dd></div>}
        <div><dt>Porta</dt><dd>{scalar(currentValues.port)}</dd></div>
        <div><dt>Transporte</dt><dd>{(current.transport ?? "udp").toUpperCase()}</dd></div>
        {typeof currentValues.listener === "string" && <div><dt>Listener SIP</dt><dd>{currentValues.listener}</dd></div>}
        {typeof currentValues.source_group === "string" && <div><dt>Grupo de origens</dt><dd>{currentValues.source_group}</dd></div>}
        <div><dt>Autenticação</dt><dd>{authentication(currentValues)}</dd></div>
        {current.transport === "tls" && current.direction === "inbound" &&
          <div><dt>Reutilização do fluxo TLS</dt><dd>{currentValues.reuse_tls_flow === true ? "Configurada" : "Desativada"}</dd></div>}
        <div><dt>Perfis de mídia associados por rota</dt><dd>{[...new Set(mediaAssignments(profile).filter(({inbound, outbound}) =>
          [current.id, currentEntry?.pair?.egress].includes(inbound) || [current.id, currentEntry?.pair?.egress].includes(outbound))
          .map(({media}) => media).filter(Boolean))].join(", ") || "Sem associação explícita"}</dd></div>
        <div><dt>Limite de sessões configurado</dt><dd>{scalar(currentValues.max_sessions)}</dd></div>
        <div><dt>Limite de tentativas por segundo configurado</dt><dd>{scalar(currentValues.max_caps)}</dd></div>
      </dl>}
      {editor.mode === "show" && current && <div className="stack">
        <h3>Rede, listeners e NAT</h3>
        <ListenerContext access={access} profile={profile} listeners={trunkListeners(profile, current.transport ?? "udp")}
          editedIDs={new Set(currentEntry?.pair ? [currentEntry.pair.ingress, currentEntry.pair.egress] : [current.id])} />
        <h3>Identificação de origem</h3>
        <TrunkSourceContext profile={profile} trunk={current} editedIDs={new Set([current.id])} />
        <h3>Mídia</h3>
        <TrunkMediaContext access={access} profile={profile}
          editedIDs={new Set(currentEntry?.pair ? [currentEntry.pair.ingress, currentEntry.pair.egress] : [current.id])} />
        {canEdit && <Button onClick={() => goToEditor(editor.entry.id)}>Editar</Button>}
      </div>}
    </Modal>}
  </Panel>;
}

function TrunkEditorPage({ access, refresh, sourceID, canEdit, applied, deployment, editorPath }: Context & {
  sourceID: number; canEdit: boolean; applied: boolean; deployment: Deployment; editorPath: string;
}) {
  const [saved, setSaved] = useState<{ item: Revision; base: number; rc2Draft: boolean; logicalID: string } | null>(null);
  const deferredRegistration = useRef<{ trunkID: string; input: NewRegistration } | undefined>(undefined);
  const writer = useRef<AbortController | null>(null);
  const [registrationResult, setRegistrationResult] = useState<"idle" | "sending" | "sent" | "conflict" | "uncertain">("idle");
  const activeDeployment = deployment.active;
  const published = !!saved && activeDeployment?.revision_id === saved.item.id;
  const { token, expire } = access;
  useEffect(() => () => writer.current?.abort(), []);
  useEffect(() => {
    const account = deferredRegistration.current;
    if (!canEdit || !published || !activeDeployment?.id || !account) return;
    deferredRegistration.current = undefined;
    const controller = new AbortController();
    writer.current = controller;
    setRegistrationResult("sending");
    const path = "/sip/trunks/" + encodeURIComponent(account.trunkID) + "/registration";
    void request(path, {
      method: "PUT", token, signal: controller.signal, timeoutMs: 40_000,
      body: { ...account.input, expected_active_deployment_id: activeDeployment.id },
    }).then(() => {
      if (!controller.signal.aborted) setRegistrationResult("sent");
    }, (error: unknown) => {
      if (controller.signal.aborted) return;
      if (error instanceof APIError && error.status === 401) expire();
      setRegistrationResult(error instanceof APIError && error.status === 409 ? "conflict" : "uncertain");
    }).finally(() => { writer.current = null; });
  }, [activeDeployment, canEdit, expire, published, token]);
  const resource = useResource<ProfileRevision>(access, "/config/versions/" + sourceID, refresh);
  const id = editorPath.startsWith("edit/") ? editorPath.slice(5) : undefined;
  const title = id ? "Editar " + id : "Adicionar SIP Trunk";
  if (!canEdit) return <Panel title={title} actions={<a href="#/configuration">Voltar aos SIP Trunks</a>}>
    <ResourceState state="unauthorized" message="O seu papel permite consultar os trunks na lista." />
  </Panel>;
  return <Panel title={title} actions={<a href="#/configuration">Voltar aos SIP Trunks</a>}>
    <Data resource={resource}>{(revision) => {
      const entry = logicalTrunks(revision.profile).find((item) => item.id === (saved?.logicalID ?? id));
      const target = registrationTarget(revision.profile, applied, entry);
      if (saved) return <div className="v2-shared stack">
        {published ? <Notice tone="success">Configuração aplicada.</Notice> :
          <p role="status">Rascunho #{saved.item.id} criado. A configuração aplicada permanece na revisão anterior até a publicação.</p>}
        {!published && <RouteRevisionReview access={access} base={saved.base} target={saved.item} deployment={deployment}
          rc2Draft={saved.rc2Draft} projectArtifact={projectArtifact} />}
        {published && registrationResult === "sending" && <p role="status">Enviando as credenciais de registro SIP…</p>}
        {published && registrationResult === "sent" && <Notice tone="info">Credenciais enviadas. Confira o estado observado do registro.</Notice>}
        {published && registrationResult === "conflict" && <Notice tone="info">A revisão mudou ou já existe uma conta. Confira o estado observado do registro.</Notice>}
        {published && registrationResult === "uncertain" && <Notice tone="info">Não foi possível confirmar o envio das credenciais. Confira o estado observado antes de tentar novamente.</Notice>}
        {published && target && registrationResult !== "sending" && <section className="stack" aria-label="Registro">
          <h3>Registro</h3><TrunkRegistration key={target} trunkID={target} access={access} canEdit={canEdit} />
        </section>}
      </div>;
      if (id && !entry) return <ResourceState state="empty" message="O trunk solicitado não está nesta revisão." />;
      return <TrunkDraft key={revision.id} access={access} revision={revision} trunk={entry?.trunk}
        logicalID={entry?.id} pair={entry?.pair} registrationID={target} close={closeEditor}
        onSaved={(item, logicalID, registration) => {
          deferredRegistration.current = registration;
          setSaved({ item, base: revision.id, rc2Draft: hasRC2Media(revision.profile), logicalID });
        }} />;
    }}</Data>
  </Panel>;
}

function authentication(entry: Record<string, unknown>) {
  if (entry.digest && typeof entry.digest === "object") return "Digest SHA-256";
  if (entry.transport === "tls") return "TLS mútuo";
  return entry.direction === "inbound" ? "ACL de origem" : "—";
}

function TrunkListProfile({ access, refresh, id, applied, canEdit, latest }: Context & {
  id: number; applied: boolean; canEdit: boolean; latest?: DeploymentRead["latest"];
}) {
  const resource = useResource<ProfileRevision>(access, "/config/versions/" + id, refresh);
  return <Data resource={resource}>{(revision) =>
    <Trunks key={revision.id} revision={revision} applied={applied} access={access} canEdit={canEdit} latest={latest} />}
  </Data>;
}

export function Configuration({ access, refresh, canEdit, editorPath }: Context & { canEdit: boolean; editorPath?: string }) {
  const deployment = useRouteDeployment(access, canEdit, true);
  const state = useResource<DeploymentRead>(access, "/config/deployments", refresh);
  const active = deployment.active?.revision_id ?? (state && "data" in state ? state.data.active?.revision_id : undefined);
  const versions = useResource<Revision[]>(access, state && "data" in state && !active ? "/config/versions" : null, refresh);
  const latest = deployment.operation ?? (state && "data" in state ? state.data.latest : null);
  const status = latest?.status === "pending" || latest?.status === "applying" ? "Aplicação de configuração em andamento." :
    latest?.status === "failed" ? "A última aplicação de configuração falhou." :
    latest?.status === "recovery_required" ? "A última aplicação de configuração exige recuperação." : undefined;
  function showProfile(id: number, applied: boolean) {
    const shared = { access, refresh, canEdit, applied };
    return editorPath
      ? <TrunkEditorPage key={editorPath} {...shared} sourceID={id} deployment={deployment} editorPath={editorPath} />
      : <TrunkListProfile {...shared} id={id} latest={latest} />;
  }

  return <>
    {status && <p role="status">{status}</p>}
    <Data resource={state}>{() => active
      ? showProfile(active, true)
      : <Data resource={versions}>{(items) => items[0]
        ? showProfile(items[0].id, false)
        : <Panel title="Trunks cadastrados"><ResourceState state="empty"
          message="Crie o perfil inicial em Configuração inicial para cadastrar trunks." /></Panel>}</Data>}</Data>
  </>;
}

export function Routing({ access, refresh, canEdit }: Context & { canEdit: boolean }) {
  const [tab, setTab] = useState<"manager" | "diagram">("manager");
  return <Tabs label="Roteamento" selected={tab} onSelect={setTab} items={[
    { id: "manager", label: "Editor e simulação V2", keepMounted: true,
      content: <div className="v2-shared stack"><SimpleRoutingManager access={access} canEdit={canEdit} projectArtifact={projectArtifact} /></div> },
    { id: "diagram", label: "Catálogo da revisão", content: <div className="stack"><ProfilePicker access={access} refresh={refresh}>
      {({ profile, id }) => <RoutingCatalog key={id} profile={profile} />}</ProfilePicker></div> },
  ]} />;
}
