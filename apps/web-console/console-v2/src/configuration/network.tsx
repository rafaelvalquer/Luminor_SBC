import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { APIError, request, type NetworkInventory } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import { Button, Check, Field, Modal, Select } from "../design/controls";
import { DataTable, Notice, Panel, ResourceState, Status, type Tone } from "../design/operations";
import "./network.css";

const endpoint = "/network/configuration";
const pollInterval = 3000;

type ObservedInterface = NetworkInventory["interfaces"][number] & {
  kind?: string;
  administrative_up?: boolean;
  operational_state?: string;
  vlan_parent?: boolean;
};
type ManagedInterface = {
  name: string;
  kind: "dummy" | "vlan";
  parent?: string;
  vlan_id?: number;
  up: boolean;
  addresses: string[];
};
type Route = { destination: string; interface: string; gateway?: string; metric: number };
type ObservedRoute = Omit<Route, "interface"> & { interface?: string; table?: string | number; protocol?: string; type?: string };
type Configuration = { interfaces: ManagedInterface[]; routes: Route[] };
type OperationState = "applying" | "awaiting_confirmation" | "confirmed" | "rolling_back" | "rolled_back" | "failed" | "unknown";
type Snapshot = {
  inventory: { interfaces: ObservedInterface[]; routes: ObservedRoute[] };
  writable: boolean;
  reason?: string;
  revision: string;
  configuration: Configuration;
  proposal?: Configuration;
  operation?: { id: string; status: OperationState; deadline?: string; error?: string };
};
type Draft = { revision: string; configuration: Configuration };
type Editor =
  | { type: "interface"; original?: ManagedInterface }
  | { type: "route"; gateway: boolean; index?: number; original?: Route };

const operationLabels: Record<OperationState, { text: string; tone: Tone }> = {
  applying: { text: "Aplicação em andamento", tone: "info" },
  awaiting_confirmation: { text: "Aplicada · aguarda confirmação", tone: "warning" },
  confirmed: { text: "Alteração confirmada", tone: "success" },
  rolling_back: { text: "Retorno automático em andamento", tone: "warning" },
  rolled_back: { text: "Retorno automático concluído", tone: "success" },
  failed: { text: "Falha na operação", tone: "danger" },
  unknown: { text: "Resultado desconhecido", tone: "warning" },
};

function isDefault(route: Pick<Route, "destination">) {
  return route.destination === "0.0.0.0/0" || route.destination === "::/0" || route.destination === "default";
}

function interfaceKind(kind?: string) {
  if (kind === "vlan") return "VLAN";
  if (kind === "dummy") return "Virtual (dummy)";
  if (kind === "physical" || kind === "ether") return "Ethernet";
  if (kind === "loopback") return "Loopback";
  if (kind === "wireguard") return "WireGuard";
  return kind ? "Virtual (" + kind + ")" : "Tipo desconhecido";
}

const observedStates: Record<string, string> = {
  UP: "Operacional", DOWN: "Inoperante", LOWERLAYERDOWN: "Camada inferior inoperante",
  DORMANT: "Dormente", TESTING: "Em teste", NOTPRESENT: "Ausente", UNKNOWN: "Desconhecido",
};

function routeText(route: Route | ObservedRoute) {
  return route.destination + " · " + (route.gateway || "diretamente conectada") + " · " + (route.interface ?? "—") + " · métrica " + route.metric;
}

function interfaceText(item: ManagedInterface) {
  return interfaceKind(item.kind) + (item.kind === "vlan" ? " " + item.vlan_id + " sobre " + item.parent : "") +
    " · " + (item.up ? "Habilitada" : "Desabilitada") +
    " · " + (item.addresses.length ? item.addresses.join(", ") : "Sem endereços");
}

function differences(before: Configuration, after: Configuration) {
  const priorInterfaces = new Map(before.interfaces.map((item) => [item.name, interfaceText(item)]));
  const nextInterfaces = new Map(after.interfaces.map((item) => [item.name, interfaceText(item)]));
  const interfaces = [...new Set([...priorInterfaces.keys(), ...nextInterfaces.keys()])].flatMap((key) => {
    const from = priorInterfaces.get(key);
    const to = nextInterfaces.get(key);
    return from === to ? [] : [{ title: key, from, to }];
  });
  const routeList = (configuration: Configuration) => new Set(configuration.routes.map(routeText));
  const priorRoutes = routeList(before);
  const nextRoutes = routeList(after);
  const routes = [...new Set([...priorRoutes, ...nextRoutes])].flatMap((key) => {
    const from = priorRoutes.has(key) ? key : undefined;
    const to = nextRoutes.has(key) ? key : undefined;
    return from === to ? [] : [{ title: "Rota IP", from, to }];
  });
  return [...interfaces, ...routes];
}

function useSnapshot({ token, expire }: Access, refresh: number) {
  const [snapshot, setSnapshot] = useState<Snapshot>();
  const [readError, setReadError] = useState("");
  const [syncing, setSyncing] = useState(false);
  useEffect(() => {
    const controller = new AbortController();
    let timer: number;
    async function load() {
      try {
        const data = await request<Snapshot>(endpoint, { token, signal: controller.signal });
        if (controller.signal.aborted) return;
        setSnapshot(data);
        setReadError("");
        setSyncing(false);
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof APIError && error.status === 401) {
          expire();
          return;
        }
        setReadError(errorMessage(error));
        setSyncing(false);
      }
      if (!controller.signal.aborted) timer = window.setTimeout(load, pollInterval);
    }
    void load();
    return () => { controller.abort(); window.clearTimeout(timer); };
  }, [token, expire, refresh]);
  return { snapshot, readError, setReadError, syncing, setSyncing };
}

function ConfirmationDeadline({ deadline, children }: { deadline?: string; children: (expired: boolean) => ReactNode }) {
  const [now, setNow] = useState(Date.now);
  const end = Date.parse(deadline ?? "");
  useEffect(() => {
    if (!Number.isFinite(end)) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [end]);
  const seconds = Number.isFinite(end) ? Math.max(0, Math.ceil((end - now) / 1000)) : undefined;
  return <>
    {seconds === undefined ? <p className="muted">Prazo de confirmação indisponível. Consulte o estado da operação.</p> :
      seconds === 0 ? <p className="muted">Prazo encerrado. Aguardando verificação do retorno pelo SBC.</p> :
      <p>Confirme em <output>{Math.floor(seconds / 60)}:{String(seconds % 60).padStart(2, "0")}</output> após verificar o acesso.</p>}
    {children(seconds === undefined || seconds === 0)}
  </>;
}

function Operation({ operation, live, canConfirm, confirming, confirm }: {
  operation: NonNullable<Snapshot["operation"]>; live: boolean; canConfirm: boolean;
  confirming: boolean; confirm: () => void;
}) {
  const label = live ? operationLabels[operation.status] ?? operationLabels.unknown : operationLabels.unknown;
  return <Panel title="Aplicação da rede" actions={<Status tone={label.tone}>{label.text}</Status>}>
    <p className="muted">Operação <code>{operation.id}</code></p>
    {live && operation.error && <Notice tone="danger">{operation.error}</Notice>}
    {live && operation.status === "awaiting_confirmation" &&
      <ConfirmationDeadline deadline={operation.deadline}>{(expired) =>
        <Button tone="primary" disabled={!canConfirm || expired} busy={confirming} onClick={confirm}>
          Confirmar e manter alteração
        </Button>}
      </ConfirmationDeadline>}
  </Panel>;
}

function InterfaceEditor({ original, parents, save }: {
  original?: ManagedInterface; parents: ObservedInterface[]; save: (item: ManagedInterface) => void;
}) {
  const [name, setName] = useState(original?.name ?? "lum-");
  const [kind, setKind] = useState<ManagedInterface["kind"]>(original?.kind ?? "dummy");
  const [up, setUp] = useState(original?.up ?? true);
  const [parent, setParent] = useState(original?.parent ?? "");
  const [vlan, setVlan] = useState(original?.vlan_id?.toString() ?? "");
  const [addresses, setAddresses] = useState(original?.addresses ?? []);
  const canVlan = parents.length > 0 || kind === "vlan";
  const parentOptions = [...new Set([...parents.map((item) => item.name), ...(parent ? [parent] : [])])];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save({ name, kind, up, addresses: addresses.map((value) => value.trim()),
      ...(kind === "vlan" ? { parent, vlan_id: Number(vlan) } : {}) });
  }
  return <form className="stack" onSubmit={submit}>
    <Field label="Nome da interface" hint="Use o prefixo lum- e até 15 caracteres." value={name} required
      disabled={!!original} pattern="lum-[a-z0-9][a-z0-9\-]{0,10}" maxLength={15} onChange={(event) => setName(event.target.value)} />
    <Select label="Tipo de interface" value={kind} onChange={setKind} disabled={!!original} options={canVlan ?
      [{ value: "dummy", label: "Virtual (dummy)" }, { value: "vlan", label: "VLAN" }] : [{ value: "dummy", label: "Virtual (dummy)" }]} />
    {kind === "vlan" && <div className="v2-network-fields">
      <Select label="Interface pai" value={parent} onChange={setParent}
        options={[{ value: "", label: "Selecione" }, ...parentOptions.map((value) => ({ value, label: value }))]} />
      <Field label="VLAN ID" type="number" min={1} max={4094} required value={vlan} onChange={(event) => setVlan(event.target.value)} />
    </div>}
    <Check label="Interface habilitada" checked={up} onChange={(event) => setUp(event.target.checked)} toggle />
    <fieldset className="v2-network-addresses">
      <legend>Endereços IP</legend>
      {addresses.map((address, index) => <div className="v2-network-address" key={index}>
        <Field label={"Endereço CIDR " + (index + 1)} placeholder="192.0.2.10/24 ou 2001:db8::10/64" required
          pattern="[^/\s]+/[0-9]{1,3}" maxLength={53} value={address} onChange={(event) =>
            setAddresses((items) => items.map((item, position) => position === index ? event.target.value : item))} />
        <Button onClick={() => setAddresses((items) => items.filter((_, position) => index !== position))}>
          Remover endereço {index + 1}
        </Button>
      </div>)}
      <Button onClick={() => setAddresses((items) => [...items, ""])}>Adicionar endereço IP</Button>
    </fieldset>
    <Button tone="primary" type="submit" disabled={kind === "vlan" && !parent}>Salvar no rascunho</Button>
  </form>;
}

function RouteEditor({ gateway, original, interfaces, save }: {
  gateway: boolean; original?: Route; interfaces: ManagedInterface[]; save: (route: Route) => void;
}) {
  const [destination, setDestination] = useState(original?.destination ?? "");
  const [family, setFamily] = useState(original?.destination === "::/0" ? "IPv6" : "IPv4");
  const [device, setDevice] = useState(original?.interface ?? "");
  const [nextHop, setNextHop] = useState(original?.gateway ?? "");
  const [metric, setMetric] = useState(original?.metric.toString() ?? "");
  const outputs = [...new Set([...interfaces.filter((item) => item.up).map((item) => item.name), ...(device ? [device] : [])])];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save({ destination: gateway ? (family === "IPv4" ? "0.0.0.0/0" : "::/0") : destination.trim(), interface: device,
      ...(nextHop.trim() ? { gateway: nextHop.trim() } : {}), metric: Number(metric) });
  }
  return <form className="stack" onSubmit={submit}>
    {gateway ? <Select label="Família IP" value={family} onChange={setFamily}
      options={[{ value: "IPv4", label: "IPv4" }, { value: "IPv6", label: "IPv6" }]} /> :
      <Field label="Destino CIDR" hint="Informe a rede com o prefixo, como 198.51.100.0/24." required
        pattern="[^/\s]+/[0-9]{1,3}" maxLength={53} value={destination} onChange={(event) => setDestination(event.target.value)} />}
    <Select label="Interface de saída" value={device} onChange={setDevice}
      options={[{ value: "", label: "Selecione uma interface gerenciada" }, ...outputs.map((value) => ({ value, label: value }))]} />
    <Field label="Gateway" hint={gateway ? "Endereço IP do próximo salto." : "Deixe em branco para uma rota diretamente conectada."}
      required={gateway} value={nextHop} maxLength={45} onChange={(event) => setNextHop(event.target.value)} />
    <Field label="Métrica" type="number" min={1} max={4294967295} step={1} required value={metric}
      onChange={(event) => setMetric(event.target.value)} />
    <Button tone="primary" type="submit" disabled={!device}>Salvar no rascunho</Button>
  </form>;
}

function ObservedRoutes({ routes, label }: { routes: ObservedRoute[]; label: string }) {
  return <DataTable label={label} rows={routes}
    rowKey={(route) => [routeText(route), route.table, route.protocol].join("|")} columns={[
      { id: "destination", label: "Destino observado", cell: (item) => <code>{item.destination}</code> },
      { id: "path", label: "Próximo salto", cell: (item) => <>{item.gateway ?? (item.interface ? "Diretamente conectada" : "—")}<br />
        {item.interface && <code>{item.interface}</code>}</> },
      { id: "metric", label: "Métrica", cell: (item) => item.metric },
      { id: "origin", label: "Origem", cell: (item) => <>{item.protocol ?? "Linux"}{item.table && " · tabela " + item.table}
        {item.type && item.type !== "unicast" && " · tipo " + item.type}</> },
    ]} />;
}

const emptyConfiguration: Configuration = { interfaces: [], routes: [] };

export function Network({ access, refresh, canEdit }: { access: Access; refresh: number; canEdit: boolean }) {
  const [epoch, setEpoch] = useState(0);
  const { snapshot, readError, setReadError, syncing, setSyncing } = useSnapshot(access, refresh + epoch);
  const [draft, setDraft] = useState<Draft>();
  const [editor, setEditor] = useState<Editor>();
  const [review, setReview] = useState(false);
  const [query, setQuery] = useState("");
  const [action, setAction] = useState<"validate" | "apply" | "confirm">();
  const [writeError, setWriteError] = useState("");
  const operation = snapshot?.operation;
  const running = !!operation && ["applying", "awaiting_confirmation", "rolling_back", "unknown"].includes(operation.status);
  const editable = canEdit && snapshot?.writable === true && !readError && !syncing && !running && !action;
  const staleDraft = !!draft && draft.revision !== snapshot?.revision;
  const writableDraft = editable && !staleDraft;
  const applied = snapshot?.configuration ?? emptyConfiguration;
  const temporary = running ? snapshot?.proposal : undefined;
  const proposed = draft?.configuration ?? temporary ?? applied;
  const proposedLabel = draft ? "Em rascunho" : operation?.status === "awaiting_confirmation" ? "Temporária" : "Em transição";
  const diff = draft ? differences(applied, proposed) : [];
  const inventory = snapshot?.inventory.interfaces ?? [];
  const observedRoutes = snapshot?.inventory.routes ?? [];

  function update(configuration: Configuration) {
    if (!writableDraft || !snapshot) return;
    setDraft({ revision: draft?.revision ?? snapshot.revision, configuration });
    setReview(false);
    setEditor(undefined);
    setWriteError("");
  }
  function discard() {
    setDraft(undefined);
    setEditor(undefined);
    setReview(false);
    setWriteError("");
  }
  async function submit(next: NonNullable<typeof action>) {
    const body = next === "confirm" && operation ? { id: operation.id } : draft;
    if (action || !body || readError || syncing) return;
    setAction(next);
    setWriteError("");
    try {
      await request(endpoint + "/" + next, { token: access.token, method: "POST", body, includeErrorReason: true });
      if (next === "validate") setReview(true);
      else {
        setSyncing(true);
        if (next === "apply") discard();
      }
    } catch (error) {
      if (error instanceof APIError && error.status === 401) access.expire();
      else if ((next === "apply" || next === "confirm") &&
        (!(error instanceof APIError) || error.status >= 500)) {
        setReadError("Resultado desconhecido. Aguarde a próxima consulta ao SBC antes de tentar novamente." +
          (error instanceof APIError && error.details.length ? " " + error.details.join(" ") : ""));
      } else {
        setWriteError(error instanceof APIError && error.details.length ? error.details.join(" ") : errorMessage(error));
      }
    } finally {
      setAction(undefined);
      setEpoch((value) => value + 1);
    }
  }

  const byName = new Map(inventory.map((item) => [item.name, item]));
  const after = new Map(proposed.interfaces.map((item) => [item.name, item]));
  const before = new Map(applied.interfaces.map((item) => [item.name, item]));
  const filter = query.trim().toLowerCase();
  const interfaceNames = [...new Set([...byName.keys(), ...before.keys(), ...after.keys()])].sort().filter((name) => {
    const existing = byName.get(name);
    return [name, existing?.hardware_address, existing?.vlan?.parent, after.get(name)?.parent,
      ...(existing?.addresses ?? []).map((item) => item.address), ...(after.get(name)?.addresses ?? [])]
      .some((value) => value?.toLowerCase().includes(filter));
  });

  function configuredRoutes(gateway: boolean) {
    return <DataTable label={gateway ? "Gateways gerenciados pelo Luminor" : "Rotas estáticas gerenciadas pelo Luminor"}
      rows={proposed.routes.flatMap((item, index) => isDefault(item) === gateway ? [{ item, index }] : [])}
      rowKey={({ item, index }) => routeText(item) + "|" + index} columns={[
        { id: "destination", label: gateway ? "Rota padrão" : "Destino CIDR", cell: ({ item }) => <code>{item.destination}</code> },
        { id: "gateway", label: "Gateway", cell: ({ item }) => item.gateway ?? "Diretamente conectada" },
        { id: "interface", label: "Interface", cell: ({ item }) => <code>{item.interface}</code> },
        { id: "metric", label: "Métrica", cell: ({ item }) => item.metric },
        { id: "state", label: "Configuração", cell: ({ item }) => {
          if (!applied.routes.some((route) => routeText(route) === routeText(item))) return <Status tone="info">{proposedLabel}</Status>;
          return observedRoutes.some((route) => routeText(route) === routeText(item))
            ? "Aplicada e observada" : "Configurada · não observada";
        } },
        ...(writableDraft ? [{ id: "actions", label: "Ações", cell: ({ item, index }: { item: Route; index: number }) =>
          <div className="v2-network-actions"><Button aria-label={"Editar " + routeText(item)} onClick={() =>
            setEditor({ type: "route", gateway, index, original: item })}>Editar</Button>
          <Button aria-label={"Remover " + routeText(item)} onClick={() =>
            update({ ...proposed, routes: proposed.routes.filter((_, position) => position !== index) })}>Remover</Button></div> }] : []),
      ]} />;
  }

  return <div className="stack v2-network">
    <p className="muted">Interfaces e rotas IP do Linux. <a href="#/configuration">Abrir configuração SIP</a> para encaminhar chamadas.</p>
    {readError && <Notice tone="danger">{snapshot ? "Inventário exibido da última consulta. " : ""}{readError}</Notice>}
    {syncing && <Notice>Aguardando estado observado após a operação.</Notice>}
    {!snapshot && !readError && <ResourceState state="loading" />}
    {writeError && !editor && <Notice tone="danger">{writeError}</Notice>}
    {snapshot && <>
      {(!snapshot.writable || !canEdit) && <Notice tone="info">{canEdit ? snapshot.reason || "Configuração disponível somente para leitura neste nó." :
        "Seu papel permite consultar a rede. Somente administradores podem aplicar alterações."}</Notice>}
      {operation && <Operation operation={operation} live={!readError} canConfirm={canEdit && snapshot.writable && !action && !syncing}
        confirming={action === "confirm"} confirm={() => void submit("confirm")} />}
      {draft && diff.length > 0 && <Panel title="Rascunho de rede" actions={<Status tone="info">{diff.length} alteração(ões)</Status>}>
        {staleDraft && <Notice tone="warning">A configuração aplicada mudou. Descarte o rascunho para trabalhar com a revisão atual.</Notice>}
        <div className="v2-network-actions">
          <Button onClick={discard} disabled={!!action}>Descartar rascunho</Button>
          <Button tone="primary" onClick={() => void submit("validate")} disabled={!writableDraft} busy={action === "validate"}>Revisar alterações</Button>
        </div>
      </Panel>}
      <Panel title="Interfaces" actions={writableDraft && <Button onClick={() => setEditor({ type: "interface" })}>Nova interface</Button>}>
        <Field label="Pesquisar interface" hint="Nome, endereço IP, MAC ou interface pai" type="search"
          value={query} onChange={(event) => setQuery(event.target.value)} />
        <p className="muted" role="status">{filter && interfaceNames.length === 0 ? "Nenhuma interface corresponde à busca." :
          interfaceNames.length + " de " + new Set([...byName.keys(), ...before.keys(), ...after.keys()]).size + " interfaces na lista."}</p>
        <DataTable label="Interfaces de rede" rows={interfaceNames} rowKey={(name) => name} columns={[
          { id: "identity", label: "Interface e tipo", cell: (name) => {
            const observed = byName.get(name);
            const configured = after.get(name) ?? before.get(name);
            const vlan = configured?.kind === "vlan" ? { id: configured.vlan_id, parent: configured.parent } : observed?.vlan;
            return <><strong>{name}</strong><br />{vlan ? <>VLAN {vlan.id}{vlan.parent && <> sobre <code>{vlan.parent}</code></>}</> :
              interfaceKind(configured?.kind ?? observed?.kind)}</>;
          } },
          { id: "state", label: "Estado Linux", cell: (name) => {
            const item = byName.get(name);
            const up = item?.administrative_up ?? item?.flags?.some((flag) => flag.toLowerCase() === "up");
            return item ? <>{up === undefined ? "Estado administrativo desconhecido" : up ? "Habilitada" : "Desabilitada"}<br />
              <span className="muted">{observedStates[item.operational_state?.toUpperCase() ?? ""] ?? "Desconhecido"}</span></> : "Ainda não observada";
          } },
          { id: "addresses", label: "Endereços CIDR", cell: (name) => {
            const addresses = byName.get(name)?.addresses ?? [];
            const item = after.get(name);
            const changed = item && interfaceText(item) !== (before.has(name) ? interfaceText(before.get(name)!) : "");
            return <>{addresses.length ? <ul className="v2-addresses">{addresses.map((ip) => (
              <li key={ip.address + "/" + ip.prefix_length}><code>{ip.address}/{ip.prefix_length}</code></li>
            ))}</ul> : "—"}{changed && <div className="muted">{draft ? "Rascunho" : "Proposta"}: {item.addresses.join(", ") || "Sem endereços"}</div>}</>;
          } },
          { id: "gateway", label: "Gateways padrão", cell: (name) => {
            const routes = observedRoutes.filter((route) => isDefault(route) && route.interface === name);
            return routes.length ? <ul className="v2-addresses">{routes.map((route, index) => <li key={index}>
              {route.gateway ?? "Direta"} · métrica {route.metric}</li>)}</ul> : "—";
          } },
          { id: "owner", label: "Configuração", cell: (name) => {
            const active = before.get(name);
            const pending = after.get(name);
            if (active && !pending) return <Status tone="warning">{draft ? "Remoção em rascunho" : "Remoção proposta"}</Status>;
            if (pending && (!active || interfaceText(active) !== interfaceText(pending))) return <Status tone="info">{proposedLabel}</Status>;
            if (active) return byName.has(name) ? "Gerenciada e observada" : "Gerenciada · não observada";
            return <span title="O Linux ou outro gerenciador controla esta interface">Somente leitura · externa</span>;
          } },
          { id: "actions", label: "Ações", cell: (name) => {
            const item = after.get(name);
            return writableDraft && item ? <div className="v2-network-actions">
              <Button aria-label={"Editar " + name} onClick={() => setEditor({ type: "interface", original: item })}>Editar</Button>
              <Button aria-label={"Remover " + name} onClick={() =>
                update({ ...proposed, interfaces: proposed.interfaces.filter((value) => value.name !== name) })}>Remover</Button>
            </div> : "—";
          } },
        ]} />
        <p className="muted">Interfaces e endereços externos são protegidos. A edição afeta apenas interfaces e rotas gerenciadas pelo Luminor.</p>
      </Panel>
      <Panel title="Gateways" actions={writableDraft && <Button disabled={!proposed.interfaces.some((item) => item.up)} onClick={() =>
        setEditor({ type: "route", gateway: true })}>Nova rota padrão</Button>}>
        <p className="muted">Rotas padrão observadas, com suas métricas e tabelas. O Linux pode manter mais de uma por família.</p>
        <ObservedRoutes label="Rotas padrão observadas" routes={observedRoutes.filter(isDefault)} />
        <h3>Rotas padrão gerenciadas</h3>
        {configuredRoutes(true)}
      </Panel>
      <Panel title="Rotas estáticas" actions={writableDraft && <Button disabled={!proposed.interfaces.some((item) => item.up)} onClick={() =>
        setEditor({ type: "route", gateway: false })}>Nova rota estática</Button>}>
        {configuredRoutes(false)}
        <h3>Demais rotas observadas</h3>
        <ObservedRoutes label="Rotas IP observadas no Linux" routes={observedRoutes.filter((item) => !isDefault(item))} />
      </Panel>
    </>}
    {editor?.type === "interface" && <Modal drawer title={editor.original ? "Editar interface" : "Nova interface"} close={() => setEditor(undefined)}>
      <InterfaceEditor original={editor.original} parents={inventory.filter((item) => item.vlan_parent)} save={(item) => {
        if (!editor.original && (byName.has(item.name) || after.has(item.name))) return setWriteError("Já existe uma interface com este nome.");
        update({ ...proposed, interfaces: [...proposed.interfaces.filter((value) => value.name !== item.name), item] });
      }} />
      {writeError && <Notice tone="danger">{writeError}</Notice>}
    </Modal>}
    {editor?.type === "route" && <Modal drawer title={editor.original ? "Editar rota IP" : editor.gateway ? "Nova rota padrão" : "Nova rota estática"}
      close={() => setEditor(undefined)}>
      <RouteEditor gateway={editor.gateway} original={editor.original} interfaces={proposed.interfaces} save={(item) => {
        if (!editor.gateway && isDefault(item)) return setWriteError("Configure rotas padrão na seção Gateways.");
        if (proposed.routes.some((route, index) => index !== editor.index && routeText(route) === routeText(item))) {
          return setWriteError("Já existe uma rota igual no rascunho.");
        }
        const routes = [...proposed.routes];
        if (editor.index === undefined) routes.push(item);
        else routes[editor.index] = item;
        update({ ...proposed, routes });
      }} />
      {writeError && <Notice tone="danger">{writeError}</Notice>}
    </Modal>}
    {review && draft && <Modal drawer title="Revisar alterações de rede" close={() => setReview(false)}>
      <DataTable label="Comparação antes e depois" rows={diff} rowKey={(item) => [item.title, item.from, item.to].join("|")} columns={[
        { id: "item", label: "Item", cell: (item) => item.title },
        { id: "before", label: "Aplicado", cell: (item) => item.from ?? "—" },
        { id: "after", label: "Proposto", cell: (item) => item.to ?? "—" },
      ]} />
      <Notice tone="warning">A aplicação é temporária até a confirmação. Se perder o acesso ou não confirmar a tempo, o SBC tentará restaurar a configuração anterior.</Notice>
      {writeError && <Notice tone="danger">{writeError}</Notice>}
      <div className="v2-network-actions"><Button onClick={() => setReview(false)}>Voltar ao rascunho</Button>
        <Button tone="primary" disabled={!writableDraft} busy={action === "apply"} onClick={() => void submit("apply")}>Aplicar temporariamente</Button></div>
    </Modal>}
  </div>;
}

