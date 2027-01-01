import { useState } from "react";
import type { Revision } from "../../../src/api";
import { Data, useResource, type Access } from "../../../src/resources";
import { RouteRevisionReview, useRouteDeployment } from "../../../src/routing-v2-review";
import { RoutingManager } from "../../../src/routing-v2-manager";
import { hasRC2Media, targetName, transcodingEngineLabels, type MediaProfile, type Profile } from "../../../src/routing-v2-model";
import { Button, Field, Modal, Select, Tabs } from "../design/controls";
import { DataTable, Panel, ResourceState } from "../design/operations";
import { ProfilePicker, record, scalar, type ProfileRevision } from "./profile";
import { TrunkDraft } from "./trunk-draft";
import { projectArtifact } from "./artifact";
import { RoutingCatalog } from "./routing-catalog";
import "./shared.css";

type Context = { access: Access; refresh: number };
type Filter = "all" | "inbound" | "outbound";
type Sort = "name" | "address";
type RevisionTab = "trunks" | "listeners" | "groups" | "media";

type Trunk = Profile["trunks"][number];
type Deployment = ReturnType<typeof useRouteDeployment>;
type DeploymentRead = { active: { revision_id: number } | null; latest: { status: string; revision_id: number } | null };
type TrunkEditor = { mode: "show" | "edit" | "add"; trunk?: Trunk };
const filters = [{ value: "all", label: "Todos" }, { value: "inbound", label: "Ingresso" }, { value: "outbound", label: "Egresso" }] as const;
const sorts = [{ value: "name", label: "Nome" }, { value: "address", label: "Endereço" }] as const;

function Trunks({ revision, access, canEdit, applied, deployment }: {
  revision: ProfileRevision; access: Access; canEdit: boolean; applied: boolean; deployment: Deployment;
}) {
  const { profile } = revision;
  const [direction, setDirection] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("name");
  const [query, setQuery] = useState("");
  const [editor, setEditor] = useState<TrunkEditor | null>(null);
  const [saved, setSaved] = useState<Revision | null>(null);
  const current = editor?.trunk;
  const probes = record(profile.trunk_probes);
  const endpoints = record(profile.resolved_endpoints);
  const normalized = query.trim().toLocaleLowerCase("pt-BR");
  const entries = profile.trunks.filter((entry) => {
    const values = record(entry);
    return (direction === "all" || entry.direction === direction) &&
      [entry.id, values.address, endpoints[scalar(values.address)], values.port, entry.transport ?? "udp",
        values.listener, values.source_group].some((value) =>
        (typeof value === "number" || typeof value === "string") && String(value).toLocaleLowerCase("pt-BR").includes(normalized));
  })
    .sort((a, b) => (sort === "name" ? a.id.localeCompare(b.id) : scalar(record(a).address).localeCompare(scalar(record(b).address))));
  const currentValues = record(current);
  const approvedAddress = endpoints[scalar(currentValues.address)];
  function open(next: TrunkEditor) {
    setSaved(null);
    setEditor(next);
  }
  return <Panel title="Trunks cadastrados" actions={canEdit &&
    <Button tone="primary" onClick={() => open({ mode: "add" })}>Adicionar SIP Trunk</Button>}>
    <p className="muted">{applied ? `Configuração aplicada · Revisão #${revision.id}` :
      `Última revisão cadastrada #${revision.id} · Nenhuma aplicação confirmada`}.</p>
    <p className="muted">O estado operacional do registro e das sondas não está disponível neste inventário.</p>
    <div className="v2-filter-row"><Field label="Pesquisar trunk" type="search"
      hint="Nome, endereço, porta, transporte, listener ou grupo de origens"
      value={query} onChange={(event) => setQuery(event.target.value)} />
      <Select label="Direção" value={direction} options={filters} onChange={setDirection} />
      <Select label="Ordenar por" value={sort} options={sorts} onChange={setSort} /></div>
    <p className="muted" role="status">{entries.length} de {profile.trunks.length} trunks na revisão.</p>
    {entries.length === 0 ? <ResourceState state="empty" message={profile.trunks.length ?
      "Nenhum trunk corresponde aos filtros." : "Nenhum trunk cadastrado."} /> :
      <DataTable label="SIP Trunks" rows={entries} rowKey={(entry) => entry.id} columns={[
      { id: "id", label: "Trunk", cell: (entry) => <Button onClick={() => open({ mode: "show", trunk: entry })}>{entry.id}</Button> },
      { id: "dir", label: "Direção", cell: (entry) => entry.direction === "inbound" ? "Entrada" : "Saída" },
      { id: "addr", label: "Domínio", cell: (entry) => <code>{scalar(record(entry).address)}</code> },
      { id: "port", label: "Porta", cell: (entry) => scalar(record(entry).port) },
      { id: "transport", label: "Transporte", cell: (entry) => (entry.transport ?? "udp").toUpperCase() },
      { id: "listener", label: "Listener", cell: (entry) => scalar(record(entry).listener) },
      { id: "auth", label: "Autenticação", cell: (entry) => authentication(record(entry)) },
      { id: "probe", label: "Keep Alive", cell: (entry) => Array.isArray(probes.trunks) && probes.trunks.includes(entry.id)
        ? `SIP OPTIONS · ${String(record(probes.intervals)[entry.id] ?? probes.interval)} s` : "Desativado" },
      ...(canEdit ? [{ id: "actions", label: "Ações", cell: (entry: Trunk) =>
        <Button aria-label={`Editar ${entry.id}`} onClick={() => open({ mode: "edit", trunk: entry })}>Editar</Button> }] : []),
    ]} />}
    {editor && <Modal title={editor.mode === "add" ? "Adicionar SIP Trunk" :
      editor.mode === "edit" ? `Editar ${current?.id}` : `Trunk ${current?.id}`} close={() => setEditor(null)} drawer>
      {current && !saved && <dl className="v2-details">
        <div><dt>Endereço</dt><dd>{scalar(currentValues.address)}</dd></div>
        {typeof approvedAddress === "string" && <div><dt>IPv4 aprovado</dt><dd>{approvedAddress}</dd></div>}
        <div><dt>Porta</dt><dd>{scalar(currentValues.port)}</dd></div>
        <div><dt>Transporte</dt><dd>{(current.transport ?? "udp").toUpperCase()}</dd></div>
        {typeof currentValues.listener === "string" && <div><dt>Listener SIP</dt><dd>{currentValues.listener}</dd></div>}
        {typeof currentValues.source_group === "string" && <div><dt>Grupo de origens</dt><dd>{currentValues.source_group}</dd></div>}
        <div><dt>Autenticação</dt><dd>{authentication(currentValues)}</dd></div>
        {current.transport === "tls" && current.direction === "inbound" &&
          <div><dt>Reutilização do fluxo TLS</dt><dd>{currentValues.reuse_tls_flow === true ? "Configurada" : "Desativada"}</dd></div>}
        <div><dt>Perfis de mídia associados por rota</dt><dd>{trunkMediaProfiles(profile, current.id).join(", ") || "Sem associação explícita"}</dd></div>
        <div><dt>Limite de sessões configurado</dt><dd>{scalar(currentValues.max_sessions)}</dd></div>
        <div><dt>Limite de tentativas por segundo configurado</dt><dd>{scalar(currentValues.max_caps)}</dd></div>
      </dl>}
      {editor.mode === "show" && current && canEdit && <Button onClick={() => open({ mode: "edit", trunk: current })}>Editar</Button>}
      {editor.mode !== "show" && !saved && <TrunkDraft access={access} revision={revision} trunk={current}
        close={() => setEditor(null)} onSaved={setSaved} />}
      {saved && <div className="v2-shared stack">
        <p role="status">Rascunho #{saved.id} criado. A configuração aplicada permanece na revisão anterior até a publicação.</p>
        {!deployment.enabled && <p>Publicação pelo Console indisponível neste build. Consulte <a href="#/history">Histórico de configuração</a>.</p>}
        <RouteRevisionReview access={access} base={revision.id} target={saved} deployment={deployment}
          rc2Draft={hasRC2Media(profile)} projectArtifact={projectArtifact} />
      </div>}
    </Modal>}
  </Panel>;
}

function trunkMediaProfiles(profile: Profile, trunk: string) {
  const profiles = new Set<string>();
  function add(media: unknown) {
    if (typeof media === "string" && media) profiles.add(media);
  }
  function include(inbound: string, outbound: unknown, group: unknown, media: unknown) {
    if (inbound === trunk || outbound === trunk) add(media);
    if (typeof group !== "string") return;
    for (const member of profile.route_groups?.[group]?.members ?? []) {
      if (member.trunk !== trunk && inbound !== trunk) continue;
      add(record(member).media_profile ?? media);
    }
  }
  for (const route of profile.routing_v2?.routes ?? []) {
    const group = "group" in route.target ? targetName(route.target) : undefined;
    include(route.inbound, "trunk" in route.target ? route.target.trunk : undefined, group, route.media_profile);
  }
  for (const route of profile.routes ?? []) {
    const fields = record(route);
    include(route.inbound, fields.outbound, fields.route_group, fields.media_profile);
  }
  return [...profiles].sort();
}

function authentication(entry: Record<string, unknown>) {
  if (entry.digest && typeof entry.digest === "object") return "Digest SHA-256";
  if (entry.transport === "tls") return "TLS mútuo";
  return entry.direction === "inbound" ? "ACL de origem" : "—";
}

function Listeners({ profile }: { profile: Profile }) {
  const listener = typeof profile.listener === "string" ? profile.listener : null;
  const named = Object.entries(record(profile.sip_listeners));
  const configured = named.length > 0 ? named.map(([name, value]) => {
    const item = record(value);
    return { name, address: item.bind, port: item.port, transport: item.transport,
      announcement: item.advertised_ip ? `${scalar(item.advertised_ip)}:${scalar(item.advertised_port)}` : "—" };
  }) : listener ? [...new Set(profile.trunks.map((trunk) => trunk.transport ?? "udp"))].map((transport) => ({
    name: transport, address: listener, port: transport === "tls" ? 5061 : 5060, transport,
    announcement: profile.advertised_ip ? `${scalar(profile.advertised_ip)}:${transport === "tls" ? 5061 : 5060}` : "—",
  })) : [];
  return <Panel title="SIP listeners configurados">
    <p className="muted">Binds e endereços anunciados declarados na revisão. A presença do endereço no nó pode ser consultada em <a href="#/network">Rede</a>.</p>
    {configured.length ? <DataTable label="Listeners da revisão" rows={configured} rowKey={(item) => item.name}
      columns={[
        { id: "name", label: "Listener", cell: (item) => item.name },
        { id: "address", label: "Endereço", cell: (item) => scalar(item.address) },
        { id: "port", label: "Porta", cell: (item) => scalar(item.port) },
        { id: "transport", label: "Transporte", cell: (item) => scalar(item.transport).toUpperCase() },
        { id: "announcement", label: "Endereço anunciado (NAT)", cell: (item) => item.announcement },
      ]} /> : <ResourceState state="empty" />}
  </Panel>;
}

function Groups({ profile }: { profile: Profile }) {
  const networks = Object.entries(record(profile.network_groups));
  return <><Panel title="IP Groups configurados"><DataTable label="Grupos IP da revisão"
    rows={Object.entries(record(profile.ip_groups))} rowKey={([name]) => name} columns={[
      { id: "name", label: "Grupo", cell: ([name]) => name },
      { id: "members", label: "Trunks de ingresso", cell: ([, item]) => strings(record(item).members) },
      { id: "quota", label: "Limite de sessões", cell: ([, item]) => scalar(record(item).max_sessions) },
    ]} /></Panel>
    {networks.length > 0 && <Panel title="Grupos de origens"><DataTable label="Grupos de origens da revisão"
      rows={networks} rowKey={([name]) => name} columns={[
        { id: "name", label: "Grupo", cell: ([name]) => name },
        { id: "members", label: "IPs, redes e FQDNs", cell: ([, item]) => strings(item) },
      ]} /></Panel>}
  </>;
}

function strings(value: unknown) {
  return Array.isArray(value) ? value.filter((item) => typeof item === "string").join(", ") || "—" : "—";
}

function dtmfLabel(profile: MediaProfile) {
  if (profile.telephone_event === false) return "DTMF desabilitado";
  if (profile.dtmf_info_leg === "caller") return "SIP INFO na origem · RFC 4733 no destino";
  if (profile.dtmf_info_leg === "callee") return "RFC 4733 na origem · SIP INFO no destino";
  if (profile.sip_info_to_rtp === true) return "SIP INFO → RFC 4733";
  if (profile.rtp_to_sip_info === true) return "RFC 4733 → SIP INFO";
  return "RFC 4733";
}

function MediaProfiles({ profile }: { profile: Profile }) {
  return <Panel title="Perfis de mídia configurados">
    <DataTable label="Perfis de mídia da revisão" rows={Object.entries(profile.media_profiles ?? {})} rowKey={([name]) => name}
      columns={[
        { id: "name", label: "Perfil", cell: ([name]) => name },
        { id: "caller", label: "Origem", cell: ([, item]) => item.caller.toUpperCase() },
        { id: "callee", label: "Destino", cell: ([, item]) => item.callee.toUpperCase() },
        { id: "codecs", label: "Codecs permitidos", cell: ([, item]) => strings(record(item).allowed_codecs) },
        { id: "order", label: "Ordem de preferência", cell: ([, item]) => strings(record(item).preferred_codecs) },
        { id: "dtmf", label: "DTMF", cell: ([, item]) => dtmfLabel(item) },
        { id: "target", label: "Codec alvo (conversão fixa)", cell: ([, item]) => scalar(record(item).transcode_to) },
        { id: "engine", label: "Política de transcodificação", cell: ([, item]) => item.transcoding_engine ?
          transcodingEngineLabels[item.transcoding_engine] ?? "Indisponível" : "Padrão do compilador (Standard)" },
      ]} />
    <p className="muted">A política só se aplica quando há conversão. O relay efetivo depende da tentativa. Consulte <a href="#/media">Mídia e transcoding</a> para ver os dados de execução disponíveis.</p>
  </Panel>;
}

function ConfigurationProfile({ access, refresh, id, applied, canEdit, deployment }: Context & {
  id: number; applied: boolean; canEdit: boolean; deployment: Deployment;
}) {
  const [tab, setTab] = useState<RevisionTab>("trunks");
  const resource = useResource<ProfileRevision>(access, `/config/versions/${id}`, refresh);
  return <Data resource={resource}>{(revision) => <Tabs label="SIP Trunks e recursos relacionados" selected={tab}
    onSelect={setTab} items={[
      { id: "trunks", label: "SIP Trunks", content: <Trunks key={revision.id} revision={revision} applied={applied}
        access={access} canEdit={canEdit} deployment={deployment} /> },
      { id: "listeners", label: "SIP Listeners", content: <Listeners profile={revision.profile} /> },
      { id: "groups", label: "IP Groups", content: <Groups profile={revision.profile} /> },
      { id: "media", label: "Perfis de mídia", content: <MediaProfiles profile={revision.profile} /> },
    ]} />}</Data>;
}

export function Configuration({ access, refresh, canEdit }: Context & { canEdit: boolean }) {
  const deployment = useRouteDeployment(access, canEdit);
  const state = useResource<DeploymentRead>(access, "/config/deployments", refresh);
  const active = deployment.active?.revision_id ?? (state && "data" in state ? state.data.active?.revision_id : undefined);
  const versions = useResource<Revision[]>(access, state && "data" in state && !active ? "/config/versions" : null, refresh);
  const latest = deployment.operation ?? (state && "data" in state ? state.data.latest : null);
  const status = latest?.status === "pending" || latest?.status === "applying" ? "Aplicação de configuração em andamento." :
    latest?.status === "failed" ? "A última aplicação de configuração falhou." :
    latest?.status === "recovery_required" ? "A última aplicação de configuração exige recuperação." : undefined;
  const shared = { access, refresh, canEdit, deployment };

  return <>
    {status && <p role="status">{status}</p>}
    <Data resource={state}>{() => active
      ? <ConfigurationProfile {...shared} id={active} applied />
      : <Data resource={versions}>{(items) => items[0]
        ? <ConfigurationProfile {...shared} id={items[0].id} applied={false} />
        : <Panel title="Trunks cadastrados"><ResourceState state="empty"
          message="Crie o perfil inicial em Configuração inicial para cadastrar trunks." /></Panel>}</Data>}</Data>
  </>;
}

export function Routing({ access, refresh, canEdit }: Context & { canEdit: boolean }) {
  const [tab, setTab] = useState<"manager" | "diagram">("manager");
  return <Tabs label="Roteamento" selected={tab} onSelect={setTab} items={[
    { id: "manager", label: "Editor e simulação V2", keepMounted: true,
      content: <div className="v2-shared stack"><RoutingManager access={access} canEdit={canEdit} projectArtifact={projectArtifact} /></div> },
    { id: "diagram", label: "Catálogo da revisão", content: <div className="stack"><ProfilePicker access={access} refresh={refresh}>
      {({ profile, id }) => <RoutingCatalog key={id} profile={profile} />}</ProfilePicker></div> },
  ]} />;
}
