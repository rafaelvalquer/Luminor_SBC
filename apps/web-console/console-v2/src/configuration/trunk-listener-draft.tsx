import type { NetworkInventory } from "../../../src/api";
import { useResource, type Access } from "../../../src/resources";
import type { Profile } from "../../../src/routing-v2-model";
import { Check, Field, Select } from "../design/controls";
import { allowedPeerIPv4, record } from "./profile";
import { ListenerContext, trunkListeners, usesNamedListener } from "./trunk-resources";

export type ListenerChange = { name: string; bind: string; port: number; transport: string; advertised_ip?: string; advertised_port?: number };

export const newListenerValue = "__new";
const localSIPPorts: Record<string, number> = { udp: 5060, tcp: 5060, tls: 5061 };

function port(data: FormData, key: string) {
  const value = Number(data.get(key));
  if (!Number.isInteger(value) || value < 1024 || value > 65535) throw new Error("Informe uma porta SIP local ou anunciada entre 1024 e 65535.");
  return value;
}

export function readListenerChange(data: FormData, transport: string, existing: Record<string, unknown>, original?: string): ListenerChange {
  const name = original || String(data.get("napListenerName") ?? "").trim();
  if (!/^[a-z][a-z0-9_-]{0,31}$/.test(name) || (!original && Object.hasOwn(existing, name))) {
    throw new Error("Informe um nome único para o listener, com até 32 caracteres minúsculos.");
  }
  const bind = String(data.get("napListenerBind") ?? "");
  if (!allowedPeerIPv4(bind, true)) throw new Error("Selecione um endereço IPv4 observado em uma interface local.");
  const local = port(data, "napListenerPort");
  const ip = String(data.get("napAdvertisedIP") ?? "").trim();
  const advertisedPort = ip ? port(data, "napAdvertisedPort") : undefined;
  if (ip && !allowedPeerIPv4(ip, true)) throw new Error("Informe um endereço IPv4 unicast para o anúncio SIP.");
  const endpoints = new Set([bind + ":" + local, ...(ip ? [ip + ":" + advertisedPort] : [])]);
  const conflicts = Object.entries(existing).some(([key, value]) => {
    const other = record(value);
    return key !== name && other.transport === transport &&
      [String(other.bind) + ":" + String(other.port), String(other.advertised_ip) + ":" + String(other.advertised_port)].some((endpoint) => endpoints.has(endpoint));
  });
  if (conflicts) throw new Error("Já existe um listener deste transporte com o mesmo endereço e porta de bind ou de anúncio.");
  return { name, bind, port: local, transport, ...(ip ? { advertised_ip: ip, advertised_port: advertisedPort } : {}) };
}

export function ListenerPortFields({ form, fields, transport, announce, changeAnnounce }: {
  form?: string; fields: Record<string, unknown>; transport: string;
  announce: boolean; changeAnnounce: (value: boolean) => void;
}) {
  const defaultPort = String(fields.port ?? localSIPPorts[transport]);
  return <>
    <Field label="Porta local de escuta SIP" name="napListenerPort" form={form} type="number"
      min={1024} max={65535} defaultValue={defaultPort} required />
    <Check label="Anunciar endereço e porta SIP" checked={announce} onChange={(event) => changeAnnounce(event.target.checked)} />
    {announce && <>
      <Field label="Endereço SIP anunciado" name="napAdvertisedIP" form={form} defaultValue={String(fields.advertised_ip ?? "")}
        maxLength={15} required />
      <Field label="Porta SIP anunciada" name="napAdvertisedPort" form={form} type="number"
        min={1024} max={65535} defaultValue={String(fields.advertised_port ?? defaultPort)} required />
    </>}
  </>;
}

export function ListenerDraftControl({ access, profile, form, transport, listener, editedIDs, original, change,
  edit, changeEdit, bind, changeBind, announce, changeAnnounce }: {
  access: Access; profile: Profile; form: string; transport: string; listener: string; editedIDs: ReadonlySet<string>; original?: string;
  change: (value: string) => void; edit: boolean; changeEdit: (value: boolean) => void; bind: string; changeBind: (value: string) => void;
  announce: boolean; changeAnnounce: (value: boolean) => void;
}) {
  const names = record(profile.sip_listeners);
  const listed = trunkListeners(profile, transport);
  const named = Object.keys(names).length > 0;
  const selected = names[listener];
  const fields = record(selected);
  const existing = original === listener && selected !== undefined;
  const canEditExisting = existing && !profile.trunks.some((item) => !editedIDs.has(item.id) && usesNamedListener(item, listener));
  const inUseByOthers = original && profile.trunks.some((item) => !editedIDs.has(item.id) && usesNamedListener(item, original));
  const inventory = useResource<NetworkInventory>(access, named ? "/network/interfaces" : null, 0);
  const interfaces = inventory && "data" in inventory ? inventory.data.interfaces : [];
  const addresses = new Map<string, string>();
  for (const item of interfaces) {
    for (const { address } of item.addresses) {
      if (allowedPeerIPv4(address, true)) addresses.set(address, item.name + " · " + address);
    }
  }
  const editing = listener === newListenerValue || (canEditExisting && edit);
  return <>
    {named ? <>
      <Select label="Listener SIP" value={listener} onChange={(value) => {
        change(value);
        changeEdit(false);
        const item = record(names[value]);
        changeBind(typeof item.bind === "string" ? item.bind : "");
        changeAnnounce(typeof item.advertised_ip === "string");
      }} options={[{ value: "", label: "Selecione" }, ...listed.map(({ name, address, port }) =>
        ({ value: name, label: `${name} · ${String(address)}:${String(port)}` })),
        ...(((!original || inUseByOthers) && addresses.size && transport !== "tls") || listener === newListenerValue ?
          [{ value: newListenerValue, label: "Criar listener" }] : [])]} />
      {canEditExisting && <Check label="Editar o listener deste trunk" checked={edit} disabled={!addresses.size}
        onChange={(event) => changeEdit(event.target.checked)} />}
      {existing && !canEditExisting && <p className="muted">Este listener é compartilhado. O editor preserva os parâmetros usados pelos outros trunks.</p>}
      {editing && <div className="v2-trunk-grid">
        {listener === newListenerValue && <Field label="Nome do listener" name="napListenerName" form={form} maxLength={32} required />}
        <Select label="Interface e endereço IP de sinalização" value={bind} onChange={changeBind}
          options={[{ value: "", label: "Selecione um IPv4 observado" }, ...Array.from(addresses, ([value, label]) => ({ value, label }))]} />
        <input type="hidden" name="napListenerBind" value={addresses.has(bind) ? bind : ""} form={form} />
        <ListenerPortFields form={form} fields={fields} transport={transport}
          announce={announce} changeAnnounce={changeAnnounce} />
      </div>}
    </> : <p>Listener automático do perfil legado. A alteração do bind exige uma migração coordenada dos trunks deste perfil.</p>}
    <ListenerContext access={access} profile={profile} listeners={listed} editedIDs={editedIDs} />
  </>;
}
