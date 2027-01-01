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
  route_target?: boolean;
  base_target?: boolean;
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
type DefaultRoute = Route & { gateway: string };
type BaseAddress = { interface: string; address: string; replaces?: string };
type BaseConfiguration = { addresses: BaseAddress[]; defaults: DefaultRoute[]; removed_defaults: DefaultRoute[] };
type DNSConfiguration = { mode: "automatic" | "manual"; servers: string[] };
type DNSStatus = { writable: boolean; reason?: string; servers?: string[] };
type Configuration = { interfaces: ManagedInterface[]; routes: Route[]; base?: BaseConfiguration; dns?: DNSConfiguration };
type OperationState = "applying" | "awaiting_confirmation" | "confirmed" | "rolling_back" | "rolled_back" | "failed" | "unknown";
type Snapshot = {
  inventory: { interfaces: ObservedInterface[]; routes: ObservedRoute[] };
  writable: boolean;
  reason?: string;
  base_writable?: boolean;
  base_reason?: string;
  base_interfaces?: string[];
  dns?: DNSStatus;
  revision: string;
  configuration: Configuration;
  proposal?: Configuration;
  operation?: { id: string; status: OperationState; deadline?: string; error?: string; confirmation_url?: string };
};
type Draft = { revision: string; configuration: Configuration };
type Editor =
  | { type: "interface"; original?: ManagedInterface }
  | { type: "base-address"; device: string; selection?: string }
  | { type: "dns" }
  | { type: "route"; gateway: boolean; index?: number; original?: Route; device?: string; family?: Family; base?: boolean };

type Family = "IPv4" | "IPv6";
const families: Family[] = ["IPv4", "IPv6"];
const automaticDNS: DNSConfiguration = { mode: "automatic", servers: [] };
const emptyBase: BaseConfiguration = { addresses: [], defaults: [], removed_defaults: [] };
const familyOf = (value: string): Family => value.includes(":") ? "IPv6" : "IPv4";
const familyDefault = (family: Family) => family === "IPv4" ? "0.0.0.0/0" : "::/0";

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

function externalRouteTarget(link: ObservedInterface) {
  return link.administrative_up === true && link.route_target !== false &&
    (link.route_target === true || ["physical", "ether", "veth", "wireguard"].includes(link.kind ?? ""));
}

function baseTarget(link: ObservedInterface) {
  return link.base_target !== false && (link.base_target === true || ["physical", "ether", "veth"].includes(link.kind ?? ""));
}

function isMainTable(route: ObservedRoute) {
  return ["main", "254", ""].includes(String(route.table ?? ""));
}

function defaultFromObserved(route: ObservedRoute): DefaultRoute | undefined {
  if (!route.interface || !route.gateway || !isMainTable(route)) return undefined;
  return { destination: route.destination, interface: route.interface, gateway: route.gateway, metric: route.metric };
}

function nextConsoleURL(configuration?: Configuration) {
  if (window.location.protocol !== "https:") return undefined;
  const oldHost = window.location.hostname.replace(/^\[|\]$/g, "");
  const replacement = configuration?.base?.addresses.find((entry) => entry.replaces?.split("/")[0] === oldHost);
  const ip = replacement?.address.split("/")[0];
  if (!ip || !/^[\da-f:.]+$/i.test(ip)) return undefined;
  const host = familyOf(ip) === "IPv6" ? "[" + ip + "]" : ip;
  try {
    return new URL("/#/network", "https://" + host + (window.location.port ? ":" + window.location.port : "")).href;
  } catch {
    return undefined;
  }
}

function routeKey(route: Route | ObservedRoute) {
  return [route.destination, route.interface, route.gateway ?? "", route.metric].join("|");
}

function effectiveDefaults(configuration: Configuration, observed: ObservedRoute[], managed: Route[]) {
  const base = configuration.base ?? emptyBase;
  const edited = new Set([...managed, ...base.removed_defaults].map(routeKey));
  return [...observed.filter(isDefault).filter((item) => !edited.has(routeKey(item))).flatMap((item) => {
    if (!item.interface || !isMainTable(item)) return [];
    return [{ destination: item.destination, interface: item.interface, metric: item.metric, gateway: item.gateway }];
  }), ...configuration.routes.filter(isDefault), ...base.defaults];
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
  const routeList = (configuration: Configuration) => new Set([
    ...configuration.routes, ...(configuration.base?.defaults ?? []),
  ].map(routeText));
  const priorRoutes = routeList(before);
  const nextRoutes = routeList(after);
  const routes = [...new Set([...priorRoutes, ...nextRoutes])].flatMap((key) => {
    const from = priorRoutes.has(key) ? key : undefined;
    const to = nextRoutes.has(key) ? key : undefined;
    return from === to ? [] : [{ title: "Rota IP", from, to }];
  });
  const oldBase = before.base ?? emptyBase;
  const newBase = after.base ?? emptyBase;
  const indexAddresses = (base: BaseConfiguration) => new Map(base.addresses.map((item) =>
    [item.interface + "|" + (item.replaces ?? item.address), item]));
  const oldAddresses = indexAddresses(oldBase);
  const newAddresses = indexAddresses(newBase);
  const baseAddresses = [...new Set([...oldAddresses.keys(), ...newAddresses.keys()])].flatMap((key) => {
    const old = oldAddresses.get(key);
    const next = newAddresses.get(key);
    return old?.address === next?.address ? [] : [{ title: "Endereço IP · " + (next ?? old)!.interface,
      from: old?.address ?? next?.replaces, to: next?.address ?? old?.replaces }];
  });
  const changedDefaults = newBase.removed_defaults.filter((item) => !oldBase.removed_defaults.some((old) => routeKey(old) === routeKey(item))).map((item) =>
    ({ title: "Gateway padrão retirado", from: routeText(item), to: undefined }));
  const dns = (configuration: Configuration) => configuration.dns?.mode === "manual"
    ? "Manual · " + configuration.dns.servers.join(", ") : "Automático";
  const dnsChange = dns(before) === dns(after) ? [] : [{ title: "DNS da máquina", from: dns(before), to: dns(after) }];
  return [...interfaces, ...routes, ...baseAddresses, ...changedDefaults, ...dnsChange];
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
  let newAccess: URL | undefined;
  if (operation.confirmation_url) {
    try {
      const url = new URL(operation.confirmation_url);
      if (url.protocol === "https:" && !url.username && !url.password && url.origin !== window.location.origin) {
        newAccess = new URL("/#/network", url);
      }
    } catch {
      // The executor remains authoritative when the new access URL is invalid or absent.
    }
  }
  return <Panel title="Aplicação da rede" actions={<Status tone={label.tone}>{label.text}</Status>}>
    <p className="muted">Operação <code>{operation.id}</code></p>
    {live && operation.error && <Notice tone="danger">{operation.error}</Notice>}
    {live && operation.status === "awaiting_confirmation" &&
      <ConfirmationDeadline deadline={operation.deadline}>{(expired) => <>
        {newAccess && !expired && <p><a href={newAccess.href}>Acessar o novo endereço para confirmar</a></p>}
        <Button tone="primary" disabled={!canConfirm || expired || !!newAccess} busy={confirming} onClick={confirm}>
          Confirmar e manter alteração
        </Button>
      </>}</ConfirmationDeadline>}
  </Panel>;
}

type AddressFieldsValue = { ip: string; mask: string; gateway: string; useDefault: boolean };

function addressFields(cidr = "", route?: Route, setDefault = !!route?.gateway): AddressFieldsValue {
  const [ip, mask = ""] = cidr.split("/");
  return { ip, mask, gateway: route?.gateway ?? "", useDefault: setDefault };
}

function addressCIDR({ ip, mask }: AddressFieldsValue) {
  const value = ip.trim();
  let prefix = mask.trim().replace(/^\//, "");
  if (!value || /[\s/]/.test(value)) return undefined;
  if (prefix.includes(".") && familyOf(value) === "IPv4") {
    const octets = prefix.split(".");
    if (octets.length !== 4 || octets.some((octet) => !/^\d{1,3}$/.test(octet) || Number(octet) > 255)) return undefined;
    const bits = octets.map((octet) => Number(octet).toString(2).padStart(8, "0")).join("");
    if (!/^1*0*$/.test(bits)) return undefined;
    prefix = String(bits.replace(/0/g, "").length);
  }
  if (!/^\d{1,3}$/.test(prefix) || Number(prefix) > (familyOf(value) === "IPv4" ? 32 : 128)) return undefined;
  return value + "/" + Number(prefix);
}

function AddressFields({ value, onChange, index, gatewayProtected }: {
  value: AddressFieldsValue; onChange: (value: AddressFieldsValue) => void; index?: number; gatewayProtected?: boolean;
}) {
  const suffix = index === undefined ? "" : " " + index;
  return <>
    <div className="v2-network-fields">
      <Field label={"Endereço IP" + suffix} placeholder="192.0.2.10 ou 2001:db8::10" required
        value={value.ip} maxLength={45} onChange={(event) => onChange({ ...value, ip: event.target.value })} />
      <Field label={"Máscara ou prefixo" + suffix} placeholder="255.255.255.0, 24 ou 64" required
        value={value.mask} maxLength={15} onChange={(event) => onChange({ ...value, mask: event.target.value })} />
      <Field label={"Gateway" + suffix} placeholder="Próximo salto" required={value.useDefault && !gatewayProtected} disabled={gatewayProtected}
        value={value.gateway} maxLength={45} onChange={(event) => onChange({ ...value, gateway: event.target.value })} />
    </div>
    <Check label={"Usar como gateway padrão" + suffix} checked={value.useDefault} disabled={gatewayProtected}
      onChange={(event) => onChange({ ...value, useDefault: event.target.checked })} />
  </>;
}

function defaultForAddress(device: string, address: string, value: AddressFieldsValue, previous?: Route) {
  if (!value.useDefault || !value.gateway.trim()) return undefined;
  return { interface: device, destination: familyDefault(familyOf(address)), gateway: value.gateway.trim(),
    metric: previous?.metric ? previous.metric : 1000 };
}

function InterfaceEditor({ original, parents, defaults, save }: {
  original?: ManagedInterface; parents: ObservedInterface[]; defaults: Route[];
  save: (item: ManagedInterface, routeDefaults: DefaultRoute[]) => void;
}) {
  const [name, setName] = useState(original?.name ?? "lum-");
  const [kind, setKind] = useState<ManagedInterface["kind"]>(original?.kind ?? "dummy");
  const [up, setUp] = useState(original?.up ?? true);
  const [parent, setParent] = useState(original?.parent ?? "");
  const [vlan, setVlan] = useState(original?.vlan_id?.toString() ?? "");
  const [addresses, setAddresses] = useState(() => (original?.addresses ?? []).map((value, index, initial) =>
    addressFields(value, initial.findIndex((item) => familyOf(item) === familyOf(value)) === index ?
      defaults.find((item) => familyOf(item.destination) === familyOf(value)) : undefined)));
  const [inputError, setInputError] = useState("");
  const canVlan = parents.length > 0 || kind === "vlan";
  const parentOptions = [...new Set([...parents.map((item) => item.name), ...(parent ? [parent] : [])])];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const normalized = addresses.map(addressCIDR);
    if (normalized.some((item) => item === undefined)) {
      setInputError("Informe um endereço IP com máscara contígua ou prefixo válido.");
      return;
    }
    const routeDefaults = addresses.flatMap((value, index) => {
      const cidr = normalized[index]!;
      const route = defaultForAddress(name, cidr, value, defaults.find((item) => familyOf(item.destination) === familyOf(cidr)));
      return route ? [route] : [];
    });
    if (new Set(routeDefaults.map((route) => route.destination)).size !== routeDefaults.length) {
      setInputError("Escolha um gateway padrão por família de IP nesta interface.");
      return;
    }
    save({ name, kind, up, addresses: normalized as string[],
      ...(kind === "vlan" ? { parent, vlan_id: Number(vlan) } : {}) }, routeDefaults);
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
        <AddressFields index={index + 1} value={address} onChange={(value) =>
          setAddresses((items) => items.map((item, position) => position === index ? value : item))} />
        <Button onClick={() => setAddresses((items) => items.filter((_, position) => index !== position))}>
          Remover endereço {index + 1}
        </Button>
      </div>)}
      <Button onClick={() => setAddresses((items) => [...items, addressFields()])}>Adicionar endereço IP</Button>
    </fieldset>
    {inputError && <Notice tone="danger">{inputError}</Notice>}
    <Button tone="primary" type="submit" disabled={kind === "vlan" && !parent}>Salvar no rascunho</Button>
  </form>;
}

function BaseAddressEditor({ original, defaults, device, gatewayProtected, save }: {
  original?: BaseAddress; defaults: Route[]; device: string; gatewayProtected: boolean;
  save: (address: string, changeDefault: boolean, route?: DefaultRoute) => void;
}) {
  const currentDefault = original && defaults.find((item) => familyOf(item.destination) === familyOf(original.address));
  const [initial] = useState(() => addressFields(original?.address, currentDefault));
  const [value, setValue] = useState(initial);
  const [inputError, setInputError] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const address = addressCIDR(value);
    if (!address) {
      setInputError("Informe um endereço IP com máscara contígua ou prefixo válido.");
      return;
    }
    if (original && familyOf(original.address) !== familyOf(address)) {
      setInputError("Informe IP e máscara válidos da mesma família do endereço em edição.");
      return;
    }
    const changeDefault = !gatewayProtected &&
      (value.useDefault !== initial.useDefault || (value.useDefault && value.gateway.trim() !== initial.gateway));
    save(address, changeDefault, defaultForAddress(device, address, value, currentDefault));
  }
  return <form className="stack" onSubmit={submit}>
    <AddressFields value={value} onChange={setValue} gatewayProtected={gatewayProtected} />
    {gatewayProtected && <p className="muted">O gateway atual é gerenciado pelo Linux ou pelo provedor.</p>}
    {inputError && <Notice tone="danger">{inputError}</Notice>}
    <Button tone="primary" type="submit">Salvar no rascunho</Button>
  </form>;
}

function normalizedDNSServer(value: string) {
  const ip = value.trim();
  if (/^(0|[1-9]\d{0,2})(\.(0|[1-9]\d{0,2})){3}$/.test(ip) &&
    ip.split(".").every((part) => Number(part) <= 255)) return ip;
  if (!ip.includes(":") || !/^[\da-f:.]+$/i.test(ip)) return undefined;
  try {
    return new URL("http://[" + ip + "]").hostname.slice(1, -1);
  } catch {
    return undefined;
  }
}

function DNSEditor({ configuration, save }: { configuration: DNSConfiguration; save: (value: DNSConfiguration) => void }) {
  const [mode, setMode] = useState(configuration.mode);
  const [servers, setServers] = useState(configuration.servers.length ? configuration.servers : [""]);
  const [inputError, setInputError] = useState("");
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (mode === "automatic") {
      save(automaticDNS);
      return;
    }
    const normalized = servers.map(normalizedDNSServer);
    if (!normalized.length || normalized.some((server) => !server)) {
      setInputError("Informe ao menos um endereço IPv4 ou IPv6 válido.");
      return;
    }
    if (new Set(normalized).size !== normalized.length) {
      setInputError("Cada servidor DNS deve aparecer uma única vez.");
      return;
    }
    save({ mode, servers: normalized as string[] });
  }
  function move(index: number, offset: number) {
    setServers((items) => {
      const next = [...items];
      [next[index], next[index + offset]] = [next[index + offset]!, next[index]!];
      return next;
    });
  }
  return <form className="stack" onSubmit={submit}>
    <Select label="Modo de DNS" value={mode} onChange={(value) => { setMode(value); setInputError(""); }}
      options={[{ value: "automatic", label: "Automático" }, { value: "manual", label: "Manual" }]} />
    {mode === "manual" && <fieldset className="v2-network-addresses">
      <legend>Servidores DNS em ordem de preferência</legend>
      {servers.map((server, index) => <div className="v2-network-address" key={index}>
        <Field label={"Servidor DNS " + (index + 1)} value={server} maxLength={45}
          onChange={(event) => setServers((items) => items.map((item, position) => position === index ? event.target.value : item))} />
        <div className="v2-network-actions">
          <Button aria-label={"Subir servidor DNS " + (index + 1)} disabled={index === 0} onClick={() => move(index, -1)}>Subir</Button>
          <Button aria-label={"Descer servidor DNS " + (index + 1)} disabled={index === servers.length - 1} onClick={() => move(index, 1)}>Descer</Button>
          <Button aria-label={"Excluir servidor DNS " + (index + 1)} onClick={() =>
            setServers((items) => items.filter((_, position) => index !== position))}>Excluir</Button>
        </div>
      </div>)}
      <Button disabled={servers.length >= 3} onClick={() => setServers((items) => [...items, ""])}>Adicionar servidor DNS</Button>
      <small>Até três servidores IPv4 ou IPv6.</small>
    </fieldset>}
    {inputError && <Notice tone="danger">{inputError}</Notice>}
    <Button tone="primary" type="submit">Salvar no rascunho</Button>
  </form>;
}

function RouteEditor({ gateway, original, interfaces, initialDevice, initialFamily, save }: {
  gateway: boolean; original?: Route; interfaces: string[]; initialDevice?: string; initialFamily?: Family;
  save: (route: Route) => void;
}) {
  const [destination, setDestination] = useState(original?.destination ?? "");
  const [family, setFamily] = useState<Family>(initialFamily ?? familyOf(original?.destination ?? ""));
  const [device, setDevice] = useState(original?.interface ?? initialDevice ?? "");
  const [nextHop, setNextHop] = useState(original?.gateway ?? "");
  const [metric, setMetric] = useState(original?.metric.toString() ?? "");
  const outputs = [...new Set([...interfaces, ...(device ? [device] : [])])];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save({ destination: gateway ? familyDefault(family) : destination.trim(), interface: device,
      ...(nextHop.trim() ? { gateway: nextHop.trim() } : {}), metric: Number(metric) });
  }
  return <form className="stack" onSubmit={submit}>
    {gateway ? <Select label="Família IP" value={family} onChange={setFamily}
      options={[{ value: "IPv4", label: "IPv4" }, { value: "IPv6", label: "IPv6" }]} /> :
      <Field label="Endereço IP" hint="Informe a rede com o prefixo, como 198.51.100.0/24." required
        pattern="[^/\s]+/[0-9]{1,3}" maxLength={53} value={destination} onChange={(event) => setDestination(event.target.value)} />}
    <Select label="Interface de saída" value={device} onChange={setDevice}
      options={[{ value: "", label: "Selecione uma interface" }, ...outputs.map((value) => ({ value, label: value }))]} />
    <Field label="Gateway" hint={gateway ? "Endereço IP do próximo salto." : "Deixe em branco para uma rota diretamente conectada."}
      required={gateway} value={nextHop} maxLength={45} onChange={(event) => setNextHop(event.target.value)} />
    <Field label="Métrica" type="number" min={1} max={4294967295} step={1} required value={metric}
      onChange={(event) => setMetric(event.target.value)} />
    <Button tone="primary" type="submit" disabled={!device}>Salvar no rascunho</Button>
  </form>;
}

function ObservedRoutes({ routes, label, destinationLabel = "Destino observado" }: { routes: ObservedRoute[]; label: string; destinationLabel?: string }) {
  return <DataTable label={label} rows={routes}
    rowKey={(route) => [routeText(route), route.table, route.protocol].join("|")} columns={[
      { id: "destination", label: destinationLabel, cell: (item) => <code>{item.destination}</code> },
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

  const [action, setAction] = useState<"validate" | "apply" | "confirm">();
  const [writeError, setWriteError] = useState("");
  const [pendingAccess, setPendingAccess] = useState<{ url: string; previousID?: string }>();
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
  const baseWritable = snapshot?.base_writable === true;
  const eligibleBase = (link: ObservedInterface) => baseTarget(link) &&
    (!snapshot?.base_interfaces || snapshot.base_interfaces.includes(link.name));
  const managedOutputs = proposed.interfaces.filter((item) => item.up).map((item) => item.name);
  const staticOutputs = [...managedOutputs, ...inventory.filter(externalRouteTarget).map((item) => item.name)];
  const gatewayOutputs = [...managedOutputs, ...(baseWritable ?
    inventory.filter((item) => eligibleBase(item) && item.administrative_up === true).map((item) => item.name) : [])];
  const knownDefaults = [...applied.routes.filter(isDefault), ...(applied.base?.defaults ?? [])];
  const activeDefaults = effectiveDefaults(applied, observedRoutes, knownDefaults);
  const pendingDefaults = effectiveDefaults(proposed, observedRoutes, knownDefaults);
  const withdrawnFamilies = families.filter((family) =>
    activeDefaults.some((route) => familyOf(route.destination) === family) &&
    !pendingDefaults.some((route) => familyOf(route.destination) === family));

  function editBaseAddress(device: string, original: BaseAddress | undefined, address: string, changeDefault: boolean, nextDefault?: DefaultRoute) {
    const base = proposed.base ?? emptyBase;
    const replaced = original?.replaces;
    const addresses = base.addresses.filter((entry) => entry.interface !== device ||
      (entry.address !== original?.address && (!replaced || entry.replaces !== replaced)));
    if (address !== replaced) addresses.push({ interface: device, address, ...(replaced && { replaces: replaced }) });
    if (!changeDefault) {
      update({ ...proposed, base: { ...base, addresses } });
      return;
    }
    const destination = familyDefault(familyOf(address));
    const same = (route: Route | ObservedRoute) => route.destination === destination && route.interface === device;
    const occupied = new Set(activeDefaults.filter((route) => route.destination === destination).map((route) => route.metric));
    let metric = 1;
    while (occupied.has(metric)) metric++;
    const affected = (route: Route | ObservedRoute) => same(route) ||
      (!!nextDefault && route.destination === destination && route.metric <= metric);
    const controlled = new Set(knownDefaults.map(routeKey));
    const observed = observedRoutes.filter((route) => isMainTable(route) && affected(route) && !controlled.has(routeKey(route)) &&
      !base.removed_defaults.some((item) => routeKey(item) === routeKey(route)));
    const removals: DefaultRoute[] = [];
    for (const route of observed) {
      const entry = defaultFromObserved(route);
      if (route.protocol !== "static" || !entry || !inventory.some((link) => link.name === entry.interface && eligibleBase(link))) {
        setWriteError("O gateway atual é protegido. Revise sua configuração antes de alterar o gateway padrão.");
        return;
      }
      removals.push(entry);
    }
    const defaults = base.defaults.filter((route) => !affected(route));
    if (nextDefault) defaults.push({ ...nextDefault, metric });
    update({ ...proposed, routes: proposed.routes.filter((route) => !affected(route)),
      base: { addresses, defaults, removed_defaults: [...base.removed_defaults, ...removals] } });
  }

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
    if (action || !body || readError || syncing || (next !== "confirm" && withdrawnFamilies.length > 0)) return;
    if (next === "apply") {
      const url = nextConsoleURL(draft?.configuration);
      setPendingAccess(url ? { url, previousID: operation?.id } : undefined);
    }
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
        if (next === "apply") setPendingAccess(undefined);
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
  const interfaceNames = [...new Set([...byName.keys(), ...before.keys(), ...after.keys()])].sort();

  const baseDevice = editor?.type === "base-address" ? editor.device : undefined;
  const baseAddressOptions = new Map<string, BaseAddress>();
  if (baseDevice) {
    const changes = (proposed.base?.addresses ?? []).filter((entry) => entry.interface === baseDevice);
    for (const ip of byName.get(baseDevice)?.addresses ?? []) {
      const cidr = ip.address + "/" + ip.prefix_length;
      const configured = changes.find((entry) => entry.replaces === cidr || entry.address === cidr);
      baseAddressOptions.set(configured?.replaces ?? cidr, configured ?? { interface: baseDevice, address: cidr, replaces: cidr });
    }
    for (const entry of changes) baseAddressOptions.set(entry.replaces ?? entry.address, entry);
  }
  const baseSelection = editor?.type === "base-address" ?
    editor.selection ?? baseAddressOptions.keys().next().value ?? "" : "";
  const baseGatewayProtected = !!baseSelection && observedRoutes.some((route) =>
    isDefault(route) && isMainTable(route) && route.interface === baseDevice && familyOf(route.destination) === familyOf(baseSelection) &&
    route.protocol !== "static" && !knownDefaults.some((item) => routeKey(item) === routeKey(route)));

  function configuredRoutes(gateway: boolean) {
    const rows = proposed.routes.flatMap((item, index) => isDefault(item) === gateway ? [{ item, index, base: false }] : []);
    if (gateway) (proposed.base?.defaults ?? []).forEach((item, index) => rows.push({ item, index, base: true }));
    return <DataTable label={gateway ? "Gateways gerenciados pelo Luminor" : "Rotas estáticas gerenciadas pelo Luminor"}
      rows={rows}
      rowKey={({ item, index, base }) => routeText(item) + "|" + index + "|" + base} columns={[
        { id: "destination", label: gateway ? "Rota padrão" : "Endereço IP", cell: ({ item }) => <code>{item.destination}</code> },
        { id: "gateway", label: "Gateway", cell: ({ item }) => item.gateway ?? "Diretamente conectada" },
        { id: "interface", label: "Interface", cell: ({ item }) => <code>{item.interface}</code> },
        { id: "metric", label: "Métrica", cell: ({ item }) => item.metric },
        { id: "state", label: "Configuração", cell: ({ item, base }) => {
          if (!(base ? applied.base?.defaults ?? [] : applied.routes).some((route) => routeKey(route) === routeKey(item))) {
            return <Status tone="info">{proposedLabel}</Status>;
          }
          return observedRoutes.some((route) => routeText(route) === routeText(item))
            ? "Aplicada e observada" : "Configurada · não observada";
        } },
        ...(writableDraft ? [{ id: "actions", label: "Ações", cell: ({ item, index, base }: typeof rows[number]) =>
          base && !baseWritable ? "Protegida" :
          <div className="v2-network-actions"><Button aria-label={"Editar " + routeText(item)} onClick={() =>
            setEditor({ type: "route", gateway, index, original: item, base })}>Editar</Button>
          <Button aria-label={(gateway ? "Remover " : "Excluir ") + routeText(item)} onClick={() => {
            if (base && proposed.base) update({ ...proposed, base: { ...proposed.base,
              defaults: proposed.base.defaults.filter((_, position) => position !== index) } });
            else update({ ...proposed, routes: proposed.routes.filter((_, position) => position !== index) });
          }}>{gateway ? "Remover" : "Excluir"}</Button></div> }] : []),
      ]} />;
  }

  return <div className="stack v2-network">
    <p className="muted">Interfaces e rotas IP do Linux. <a href="#/configuration">Abrir configuração SIP</a> para encaminhar chamadas.</p>
    {readError && <Notice tone="danger">{snapshot ? "Inventário exibido da última consulta. " : ""}{readError}</Notice>}
    {pendingAccess && (running || !operation || operation.id === pendingAccess.previousID) && !operation?.confirmation_url &&
      <Notice tone="warning">Se perder o acesso, <a href={pendingAccess.url}>acesse o endereço proposto</a> após a aplicação.</Notice>}
    {syncing && <Notice>Aguardando estado observado após a operação.</Notice>}
    {!snapshot && !readError && <ResourceState state="loading" />}
    {writeError && !editor && <Notice tone="danger">{writeError}</Notice>}
    {snapshot && <>
      {(!snapshot.writable || !canEdit) && <Notice tone="info">{canEdit ? snapshot.reason || "Configuração disponível somente para leitura neste nó." :
        "Seu papel permite consultar a rede. Somente administradores podem aplicar alterações."}</Notice>}
      {snapshot.writable && canEdit && !baseWritable && <Notice tone="info">{snapshot.base_reason ||
        "Os endereços e gateways do provedor permanecem protegidos neste nó. Rotas estáticas gerenciadas podem usar as interfaces elegíveis."}</Notice>}
      {operation && <Operation operation={operation} live={!readError} canConfirm={canEdit && snapshot.writable && !action && !syncing}
        confirming={action === "confirm"} confirm={() => void submit("confirm")} />}
      {draft && diff.length > 0 && <Panel title="Rascunho de rede" actions={<Status tone="info">{diff.length} alteração(ões)</Status>}>
        {staleDraft && <Notice tone="warning">A configuração aplicada mudou. Descarte o rascunho para trabalhar com a revisão atual.</Notice>}
        {withdrawnFamilies.length > 0 && <Notice tone="warning">Adicione outra rota padrão {withdrawnFamilies.join(" e ")} neste rascunho antes de revisar.</Notice>}
        <div className="v2-network-actions">
          <Button onClick={discard} disabled={!!action}>Descartar rascunho</Button>
          <Button tone="primary" onClick={() => void submit("validate")} disabled={!writableDraft || withdrawnFamilies.length > 0} busy={action === "validate"}>Revisar alterações</Button>
        </div>
      </Panel>}
      <Panel title="Interfaces" actions={writableDraft && <Button onClick={() => setEditor({ type: "interface" })}>Nova interface</Button>}>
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
            const link = byName.get(name);
            const addresses = link?.addresses ?? [];
            const item = after.get(name);
            const changed = item && interfaceText(item) !== (before.has(name) ? interfaceText(before.get(name)!) : "");
            const changes = proposed.base?.addresses.filter((entry) => entry.interface === name) ?? [];
            return <>{addresses.length ? <ul className="v2-addresses">{addresses.map((ip) => {
              const cidr = ip.address + "/" + ip.prefix_length;
              const pending = changes.find((entry) => entry.replaces === cidr || entry.address === cidr);
              return <li key={cidr}><code>{cidr}</code>{pending && pending.address !== cidr &&
                <span className="muted"> → <code>{pending.address}</code></span>}</li>;
            })}</ul> : "—"}
              {changed && <div className="muted">{draft ? "Rascunho" : "Proposta"} · {item.addresses.join(", ") || "Sem endereços"}</div>}
              {changes.filter((entry) => !entry.replaces &&
                !addresses.some((ip) => ip.address + "/" + ip.prefix_length === entry.address)).map((entry) =>
                <div key={entry.address} className="muted"><code>{entry.address}</code>{draft ? " · Rascunho" : ""}</div>)}
            </>;
          } },
          { id: "gateway", label: "Gateways padrão", cell: (name) => {
            const routes = observedRoutes.filter((route) => isDefault(route) && route.interface === name);
            return <>
              {routes.length ? <ul className="v2-addresses">{routes.map((route, index) => <li key={index}>
                {route.gateway ?? "Direta"} · métrica {route.metric}</li>)}</ul> : "—"}
            </>;
          } },
          { id: "owner", label: "Configuração", cell: (name) => {
            const active = before.get(name);
            const pending = after.get(name);
            if (active && !pending) return <Status tone="warning">{draft ? "Remoção em rascunho" : "Remoção proposta"}</Status>;
            if (pending && (!active || interfaceText(active) !== interfaceText(pending))) return <Status tone="info">{proposedLabel}</Status>;
            if (active) return byName.has(name) ? "Gerenciada e observada" : "Gerenciada · não observada";
            const observed = byName.get(name);
            if (baseWritable && observed && eligibleBase(observed)) return "Interface externa · endereços editáveis";
            return <span title="O Linux ou outro gerenciador controla esta interface">Somente leitura · externa</span>;
          } },
          { id: "actions", label: "Ações", cell: (name) => {
            const item = after.get(name);
            const observed = byName.get(name);
            if (writableDraft && baseWritable && observed && eligibleBase(observed)) {
              return <Button aria-label={"Editar " + name} onClick={() =>
                setEditor({ type: "base-address", device: name })}>Editar</Button>;
            }
            return writableDraft && item ? <div className="v2-network-actions">
              <Button aria-label={"Editar " + name} onClick={() => setEditor({ type: "interface", original: item })}>Editar</Button>
              <Button aria-label={"Remover " + name} onClick={() =>
                update({ ...proposed, interfaces: proposed.interfaces.filter((value) => value.name !== name) })}>Remover</Button>
            </div> : "—";
          } },
        ]} />
        <p className="muted">Rotas estáticas gerenciadas podem usar interfaces externas elegíveis.</p>
      </Panel>
      <Panel title="DNS da máquina" actions={writableDraft && snapshot.dns?.writable &&
        <Button onClick={() => setEditor({ type: "dns" })}>Editar DNS</Button>}>
        <p>Modo {proposed.dns?.mode === "manual" ? "Manual" : "Automático"} {draft && diff.some((item) => item.title === "DNS da máquina") &&
          <Status tone="info">Em rascunho</Status>}</p>
        <h3>Servidores efetivos</h3>
        {snapshot.dns?.servers?.length ? <ol className="v2-addresses">{snapshot.dns.servers.map((server) =>
          <li key={server}><code>{server}</code></li>)}</ol> : <p className="muted">Nenhum servidor informado na consulta.</p>}
        {!snapshot.dns?.writable && <p className="muted">{snapshot.dns?.reason || "A edição de DNS está indisponível neste nó."}</p>}
      </Panel>
      <Panel title="Gateways" actions={writableDraft && <Button disabled={!gatewayOutputs.length} onClick={() =>
        setEditor({ type: "route", gateway: true })}>Nova rota padrão</Button>}>
        <p className="muted">Rotas padrão observadas, com suas métricas e tabelas. O Linux pode manter mais de uma por família.</p>
        <ObservedRoutes label="Rotas padrão observadas" routes={observedRoutes.filter(isDefault)} />
        <h3>Rotas padrão gerenciadas</h3>
        {configuredRoutes(true)}
      </Panel>
      <Panel title="Rotas estáticas" actions={writableDraft && <Button disabled={!staticOutputs.length} onClick={() =>
        setEditor({ type: "route", gateway: false })}>Nova rota estática</Button>}>
        {configuredRoutes(false)}
        <h3>Demais rotas observadas</h3>
        <ObservedRoutes label="Rotas IP observadas no Linux" destinationLabel="Endereço IP" routes={observedRoutes.filter((item) => !isDefault(item))} />
      </Panel>
    </>}
    {editor?.type === "interface" && <Modal drawer title={editor.original ? "Editar interface" : "Nova interface"} close={() => setEditor(undefined)}>
      <InterfaceEditor original={editor.original} parents={inventory.filter((item) => item.vlan_parent)}
        defaults={proposed.routes.filter((route) => isDefault(route) && route.interface === editor.original?.name)} save={(item, defaults) => {
        if (!editor.original && (byName.has(item.name) || after.has(item.name))) return setWriteError("Já existe uma interface com este nome.");
        const routes = proposed.routes.filter((route) => !isDefault(route) || route.interface !== item.name);
        update({ ...proposed, interfaces: [...proposed.interfaces.filter((value) => value.name !== item.name), item], routes: [...routes, ...defaults] });
      }} />
      {writeError && <Notice tone="danger">{writeError}</Notice>}
    </Modal>}
    {editor?.type === "base-address" && <Modal drawer title={"Editar interface " + editor.device} close={() => setEditor(undefined)}>
      <Select label="Endereço a editar" value={baseSelection} options={[
        ...[...baseAddressOptions].map(([value, item]) => ({ value, label: item.address })),
        { value: "", label: "Adicionar endereço IP" },
      ]} onChange={(selection) => { setWriteError(""); setEditor({ ...editor, selection }); }} />
      <BaseAddressEditor key={editor.device + "|" + baseSelection} original={baseAddressOptions.get(baseSelection)}
        device={editor.device} defaults={pendingDefaults.filter((route) => route.interface === editor.device).sort((a, b) => a.metric - b.metric)}
        gatewayProtected={baseGatewayProtected} save={(address, changeDefault, nextDefault) =>
          editBaseAddress(editor.device, baseAddressOptions.get(baseSelection), address, changeDefault, nextDefault)} />
      {writeError && <Notice tone="danger">{writeError}</Notice>}
    </Modal>}
    {editor?.type === "dns" && <Modal drawer title="Editar DNS da máquina" close={() => setEditor(undefined)}>
      <DNSEditor configuration={proposed.dns ?? automaticDNS} save={(dns) => update({ ...proposed, dns })} />
    </Modal>}
    {editor?.type === "route" && <Modal drawer title={editor.original ? "Editar rota IP" : editor.gateway ? "Nova rota padrão" : "Nova rota estática"}
      close={() => setEditor(undefined)}>
      <RouteEditor gateway={editor.gateway} original={editor.original} interfaces={editor.gateway ? gatewayOutputs : staticOutputs}
        initialDevice={editor.device} initialFamily={editor.family} save={(item) => {
        if (!editor.gateway && isDefault(item)) return setWriteError("Configure rotas padrão na seção Gateways.");
        const base = proposed.base ?? emptyBase;
        const targetBase = editor.gateway && !managedOutputs.includes(item.interface);
        if (targetBase && (!baseWritable || !item.gateway)) return setWriteError("O gateway externo não pode ser alterado neste nó.");
        if ((targetBase ? base.defaults : proposed.routes).some((route, index) =>
          (index !== editor.index || !!editor.base !== targetBase) && routeKey(route) === routeKey(item))) {
          return setWriteError("Já existe uma rota igual no rascunho.");
        }
        const routes = proposed.routes.filter((_, index) => editor.base || index !== editor.index);
        const defaults = base.defaults.filter((_, index) => !editor.base || index !== editor.index);
        if (targetBase) defaults.push({ ...item, gateway: item.gateway! });
        else routes.push(item);
        update({ ...proposed, routes, ...((targetBase || editor.base) && { base: { ...base, defaults } }) });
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
      {nextConsoleURL(draft.configuration) && <p>Novo endereço para confirmar a operação <code>{nextConsoleURL(draft.configuration)}</code></p>}
      {writeError && <Notice tone="danger">{writeError}</Notice>}
      <div className="v2-network-actions"><Button onClick={() => setReview(false)}>Voltar ao rascunho</Button>
        <Button tone="primary" disabled={!writableDraft || withdrawnFamilies.length > 0} busy={action === "apply"} onClick={() => void submit("apply")}>Aplicar temporariamente</Button></div>
    </Modal>}
  </div>;
}

