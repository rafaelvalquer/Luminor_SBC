import { useState } from "react";
import type { NetworkInventory } from "../../../src/api";
import { Data, useResource, type Access } from "../../../src/resources";
import { RoutingManager } from "../../../src/routing-v2-manager";
import { targetKind, targetName, transcodingEngineLabels, type MediaProfile, type Profile } from "../../../src/routing-v2-model";
import { Button, Field, Modal, Select, Tabs } from "../design/controls";
import { DataTable, Panel, ResourceState, Status } from "../design/operations";
import { ProfilePicker, record, scalar, type ProfileRevision } from "./profile";
import { TrunkDraft } from "./trunk-draft";
import { projectArtifact } from "./artifact";
import "./shared.css";

type Context = { access: Access; refresh: number };
type Filter = "all" | "inbound" | "outbound";
type Sort = "name" | "address";
type RevisionTab = "trunks" | "listeners" | "groups" | "media";

export function Network({ access, refresh }: Context) {
  const inventory = useResource<NetworkInventory>(access, "/network/interfaces", refresh);
  return <Panel title="Interfaces observadas">
    <Data resource={inventory}>{({ interfaces }) => <DataTable label="Interfaces do Node Agent" rows={interfaces}
      rowKey={(entry) => String(entry.index)} columns={[
        { id: "name", label: "Interface", cell: (entry) => <>
          <code>{entry.name}</code>
          {entry.vlan && <div className="muted">VLAN {entry.vlan.id}{entry.vlan.parent && <> sobre <code>{entry.vlan.parent}</code></>}</div>}
        </> },
        { id: "mtu", label: "MTU", cell: (entry) => entry.mtu },
        { id: "mac", label: "MAC", cell: (entry) => entry.hardware_address ?? "—" },
        { id: "addresses", label: "Endereços", cell: (entry) => entry.addresses.length ? <ul className="v2-addresses">
          {entry.addresses.map((ip) => <li key={`${ip.address}/${ip.prefix_length}`}>
            <code>{ip.address}/{ip.prefix_length}</code> <span className="muted">{ip.family}</span></li>)}
        </ul> : "—" },
        { id: "state", label: "Flags", cell: (entry) => entry.flags.join(", ") || "—" },
      ]} />}</Data>
    <p className="muted">Inventário observado no namespace do Node Agent. Listeners configurados estão nas revisões.</p>
  </Panel>;
}

type Trunk = Profile["trunks"][number];
const filters = [{ value: "all", label: "Todos" }, { value: "inbound", label: "Ingresso" }, { value: "outbound", label: "Egresso" }] as const;
const sorts = [{ value: "name", label: "Nome" }, { value: "address", label: "Endereço" }] as const;

function Trunks({ revision, access, canEdit }: { revision: ProfileRevision; access: Access; canEdit: boolean }) {
  const { profile } = revision;
  const [direction, setDirection] = useState<Filter>("all");
  const [sort, setSort] = useState<Sort>("name");
  const [query, setQuery] = useState("");
  const [current, setCurrent] = useState<Trunk | null>(null);
  const normalized = query.trim().toLocaleLowerCase("pt-BR");
  const entries = profile.trunks.filter((entry) => (direction === "all" || entry.direction === direction) &&
    [entry.id, scalar(record(entry).address)].some((search) => search.toLocaleLowerCase("pt-BR").includes(normalized)))
    .sort((a, b) => (sort === "name" ? a.id.localeCompare(b.id) : scalar(record(a).address).localeCompare(scalar(record(b).address))));
  const currentValues = record(current);
  const approvedAddress = record(profile.resolved_endpoints)[scalar(currentValues.address)];
  return <Panel title="SIP trunks configurados">
    <div className="v2-filter-row"><Field label="Pesquisar trunk" type="search" value={query} onChange={(event) => setQuery(event.target.value)} />
      <Select label="Direção" value={direction} options={filters} onChange={setDirection} />
      <Select label="Ordenar por" value={sort} options={sorts} onChange={setSort} /></div>
    <DataTable label="Trunks da revisão" rows={entries} rowKey={(entry) => entry.id} columns={[
      { id: "id", label: "Trunk", cell: (entry) => <Button onClick={() => setCurrent(entry)}>{entry.id}</Button> },
      { id: "dir", label: "Direção", cell: (entry) => entry.direction === "inbound" ? "Ingresso" : "Egresso" },
      { id: "addr", label: "Endereço", cell: (entry) => <code>{scalar(record(entry).address)}</code> },
      { id: "port", label: "Porta", cell: (entry) => scalar(record(entry).port) },
      { id: "transport", label: "Transporte", cell: (entry) => (entry.transport ?? "udp").toUpperCase() },
      { id: "auth", label: "Autenticação", cell: (entry) => authentication(record(entry)) },
    ]} />
    <p className="muted">As revisões descrevem a configuração. O estado e a utilização por trunk dependem de outra fonte.</p>
    {current && <Modal title={`Trunk ${current.id}`} close={() => setCurrent(null)} drawer>
      <dl className="v2-details">
        <div><dt>Endereço</dt><dd>{scalar(currentValues.address)}</dd></div>
        {typeof approvedAddress === "string" && <div><dt>IPv4 aprovado</dt><dd>{approvedAddress}</dd></div>}
        <div><dt>Porta</dt><dd>{scalar(currentValues.port)}</dd></div>
        <div><dt>Transporte</dt><dd>{(current.transport ?? "udp").toUpperCase()}</dd></div>
        {typeof currentValues.listener === "string" && <div><dt>Listener SIP</dt><dd>{currentValues.listener}</dd></div>}
        {typeof currentValues.source_group === "string" && <div><dt>Grupo de origens</dt><dd>{currentValues.source_group}</dd></div>}
        <div><dt>Autenticação</dt><dd>{authentication(currentValues)}</dd></div>
        <div><dt>NAT</dt><dd>{currentValues.reuse_tls_flow === true ? "Reutilização do fluxo TLS" : "—"}</dd></div>
        <div><dt>Limite de sessões</dt><dd>{scalar(currentValues.max_sessions)}</dd></div>
        <div><dt>Limite de CPS</dt><dd>{scalar(currentValues.max_caps)}</dd></div>
      </dl>
      {canEdit && <TrunkDraft access={access} revision={revision} trunk={current} />}
    </Modal>}
  </Panel>;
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
    {configured.length ? <DataTable label="Listeners da revisão" rows={configured} rowKey={(item) => item.name}
      columns={[
        { id: "name", label: "Listener", cell: (item) => item.name },
        { id: "address", label: "Endereço", cell: (item) => scalar(item.address) },
        { id: "port", label: "Porta", cell: (item) => scalar(item.port) },
        { id: "transport", label: "Transporte", cell: (item) => scalar(item.transport) },
        { id: "announcement", label: "Endereço anunciado", cell: (item) => item.announcement },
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
        { id: "engine", label: "Engine solicitada", cell: ([, item]) => item.transcoding_engine ?
          transcodingEngineLabels[item.transcoding_engine] ?? "—" : "—" },
      ]} />
    <p className="muted">O diagnóstico de execução é consultado em Monitoramento.</p>
  </Panel>;
}

export function Configuration({ access, refresh, canEdit }: Context & { canEdit: boolean }) {
  const [tab, setTab] = useState<RevisionTab>("trunks");
  return <ProfilePicker access={access} refresh={refresh}>{(revision) => <Tabs label="Configuração SIP" selected={tab}
    onSelect={setTab} items={[
      { id: "trunks", label: "SIP Trunks", content: <Trunks key={revision.id} revision={revision} access={access} canEdit={canEdit} /> },
      { id: "listeners", label: "SIP Listeners", content: <Listeners profile={revision.profile} /> },
      { id: "groups", label: "IP Groups", content: <Groups profile={revision.profile} /> },
      { id: "media", label: "Perfis de mídia", content: <MediaProfiles profile={revision.profile} /> },
    ]} />}</ProfilePicker>;
}

function RoutingDiagram({ profile }: { profile: Profile }) {
  const rows = profile.routing_v2?.routes ?? [];
  const [selected, setSelected] = useState(rows[0]?.id ?? "");
  const route = rows.find((item) => item.id === selected) ?? rows[0];
  if (!route) return <ResourceState state="empty" message="A revisão não contém rotas V2." />;
  const kind = targetKind(route.target);
  const group = kind === "group" ? profile.route_groups?.[targetName(route.target)] : undefined;
  return <>
    <Select label="Rota da revisão" value={route.id} options={rows.map((item) => ({ value: item.id, label: item.name || item.id }))} onChange={setSelected} />
    <ol className="v2-diagram" aria-label="Estrutura configurada da rota">
      <li><strong>Ingresso</strong><span>{route.inbound}</span></li>
      <li><strong>Condições A / B</strong><span>{route.a.filter.kind} / {route.b.filter.kind}</span></li>
      <li><strong>Manipulação A / B</strong><span>{route.a.manipulation.kind} / {route.b.manipulation.kind}</span></li>
      <li><strong>{kind === "group" ? "Grupo de destinos" : "Trunk de destino"}</strong><span>{targetName(route.target)}</span>
        {group && <span>{group.members.filter((item) => item.enabled !== false).map((item) => item.trunk).join(", ")}</span>}</li>
    </ol>
    <div className="inline"><Status tone={route.enabled ? "success" : "unknown"}>{route.enabled ? "Habilitada" : "Desabilitada"}</Status>
      <span>Prioridade {route.priority}</span><span>Perfil {route.media_profile}</span></div>
  </>;
}

export function Routing({ access, refresh, canEdit }: Context & { canEdit: boolean }) {
  const [tab, setTab] = useState<"manager" | "diagram">("manager");
  return <Tabs label="Roteamento" selected={tab} onSelect={setTab} items={[
    { id: "manager", label: "Editor e simulação V2", keepMounted: true,
      content: <div className="v2-shared stack"><RoutingManager access={access} canEdit={canEdit} projectArtifact={projectArtifact} /></div> },
    { id: "diagram", label: "Diagrama da revisão", content: <div className="stack"><ProfilePicker access={access} refresh={refresh}>
      {({ profile, id }) => <Panel title="Estrutura da rota configurada"><RoutingDiagram key={id} profile={profile} /></Panel>}</ProfilePicker></div> },
  ]} />;
}
