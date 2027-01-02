import type { ReactNode } from "react";
import type { NetworkInventory } from "../../../src/api";
import { useResource, type Access } from "../../../src/resources";
import { targetName, transcodingEngineLabels, type MediaProfile, type Profile } from "../../../src/routing-v2-model";
import { DataTable } from "../design/operations";
import { record, scalar } from "./profile";
import { RelayInventory } from "./relay-inventory";

type Trunk = Profile["trunks"][number];

export function usesNamedListener(trunk: Trunk, listener: string) {
  const item = record(trunk);
  return item.listener === listener || item.additional_ingress_listener === listener;
}

export type Listener = {
  name: string; address: unknown; port: unknown; transport: unknown; announcedIP: unknown; announcedPort: unknown;
};

export function trunkListeners(profile: Profile, transport: string): Listener[] {
  const named = Object.entries(record(profile.sip_listeners));
  if (named.length) return named.filter(([, value]) => record(value).transport === transport).map(([name, value]) => {
    const item = record(value);
    return { name, address: item.bind, port: item.port, transport: item.transport,
      announcedIP: item.advertised_ip, announcedPort: item.advertised_port };
  });
  const port = transport === "tls" ? 5061 : 5060;
  return typeof profile.listener === "string" ? [{ name: "Automático", address: profile.listener, port, transport,
    announcedIP: profile.advertised_ip, announcedPort: profile.advertised_ip ? port : undefined }] : [];
}

export function ListenerContext({ access, profile, listeners, editedIDs }: {
  access: Access; profile: Profile; listeners: Listener[]; editedIDs: ReadonlySet<string>;
}) {
  const inventory = useResource<NetworkInventory>(access, "/network/interfaces", 0);
  const interfaces = inventory && "data" in inventory ? inventory.data.interfaces : undefined;
  return <div className="stack">
    <DataTable label="Listeners compatíveis" rows={listeners} rowKey={(item) => item.name} columns={[
      { id: "name", label: "Listener", cell: (item) => item.name },
      { id: "if", label: "Interface observada", cell: (item) =>
        interfaces?.filter((nic) => nic.addresses.some(({ address }) => address === item.address)).map(({ name }) => name).join(", ")
          || (interfaces ? "Endereço ausente no inventário" : "Inventário indisponível") },
      { id: "bind", label: "Bind SIP", cell: (item) => `${scalar(item.address)}:${scalar(item.port)} · ${scalar(item.transport).toUpperCase()}` },
      { id: "announce", label: "Endereço anunciado", cell: (item) =>
        item.announcedIP ? `${scalar(item.announcedIP)}:${scalar(item.announcedPort)}` : "Endereço local" },
      { id: "uses", label: "Outros trunks", cell: (item) => profile.trunks.filter((trunk) =>
        !editedIDs.has(trunk.id) && (item.name === "Automático" ? (trunk.transport ?? "udp") === item.transport :
          usesNamedListener(trunk, item.name))).map(({ id }) => id).join(", ") || "—" },
    ]} />
    <p className="muted">O listener controla o socket local de ingresso e saída. A rota do Linux determina a interface de saída.
      Consulte <a href="#/network">Rede</a> para conferir endereços e rotas do nó.</p>
  </div>;
}

export function TrunkSourceContext({ profile, editedIDs, trunk }: {
  profile: Profile; editedIDs: ReadonlySet<string>; trunk?: Trunk;
}) {
  const fields = record(trunk);
  const endpoints = record(profile.resolved_endpoints);
  const source = scalar(fields.address);
  const group = typeof fields.source_group === "string" ? fields.source_group : "";
  const networks = record(profile.network_groups);
  const otherTrunks = group ? profile.trunks.filter((item) => !editedIDs.has(item.id) && record(item).source_group === group) : [];
  const quotas = Object.entries(record(profile.ip_groups)).filter(([, value]) =>
    Array.isArray(record(value).members) && (record(value).members as unknown[]).some((id) => typeof id === "string" && editedIDs.has(id)));
  return <div className="stack">
    {trunk?.direction === "inbound" && <dl className="v2-details">
      <div><dt>Origem principal aplicada no perfil</dt><dd>{source}{typeof endpoints[source] === "string" && " → " + endpoints[source]}</dd></div>
      <div><dt>Autorização</dt><dd>{fields.digest ? "ACL e Digest SHA-256" : fields.transport === "tls" ? "ACL e TLS mútuo" : "ACL de origem"}</dd></div>
      {group && <div><dt>Grupo de origens</dt><dd>{group} · {strings(networks[group])}</dd></div>}
      {otherTrunks.length > 0 && <div><dt>Grupo compartilhado com</dt><dd>{otherTrunks.map(({ id }) => id).join(", ")}</dd></div>}
    </dl>}
    {quotas.length > 0 && <DataTable label="Grupos IP de admissão" rows={quotas} rowKey={([name]) => name} columns={[
      { id: "name", label: "Grupo", cell: ([name]) => name },
      { id: "members", label: "Trunks de ingresso", cell: ([, value]) => strings(record(value).members) },
      { id: "quota", label: "Limite compartilhado", cell: ([, value]) => `${scalar(record(value).max_sessions)} sessões` },
    ]} />}
  </div>;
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

export type MediaAssignment = {
  key: string; route: string; inbound: string; outbound: string; media: string; override: boolean; active: boolean;
  routeIndex: number; modern: boolean; group?: string;
};

export function mediaAssignments(profile: Profile): MediaAssignment[] {
  const items: MediaAssignment[] = [];
  function include(routeIndex: number, modern: boolean, route: string, inbound: string, outbound: unknown, group: unknown,
    media: unknown, active: boolean) {
    const key = `${modern ? "v2" : "legacy"}:${routeIndex}`;
    const fallback = typeof media === "string" ? media : "";
    if (typeof group === "string" && profile.route_groups?.[group]) {
      for (const member of profile.route_groups[group].members) {
        const override = record(member).media_profile;
        const replaces = typeof override === "string" && override !== "";
        items.push({ key: `${key}:${member.trunk}`, route, inbound, outbound: member.trunk,
          media: replaces ? override : fallback, override: replaces, group, routeIndex, modern,
          active: active && member.enabled !== false });
      }
    } else if (typeof outbound === "string") {
      items.push({ key, route, inbound, outbound, media: fallback, override: false, active, routeIndex, modern });
    }
  }
  (profile.routing_v2?.routes ?? []).forEach((route, index) => {
    const group = "group" in route.target ? targetName(route.target) : undefined;
    include(index, true, route.name || route.id, route.inbound, "trunk" in route.target ? route.target.trunk : undefined,
      group, route.media_profile, route.enabled);
  });
  (profile.routes ?? []).forEach((route, index) => {
    const fields = record(route);
    include(index, false, `Rota legada ${index + 1}`, route.inbound, fields.outbound, fields.route_group, fields.media_profile, true);
  });
  return items;
}

export function TrunkMediaContext({ access, profile, editedIDs, selector }: {
  access: Access; profile: Profile; editedIDs: ReadonlySet<string>; selector?: (names: string[]) => ReactNode;
}) {
  const all = mediaAssignments(profile);
  const related = all.filter(({ inbound, outbound }) => editedIDs.has(inbound) || editedIDs.has(outbound));
  const media = Object.entries(profile.media_profiles ?? {});
  return <div className="stack">
    <section className="stack" aria-label="Interfaces do relay de mídia">
      <RelayInventory access={access} refresh={0} selector={selector} />
      <p className="muted">As interfaces e faixas observadas pertencem às instâncias do SBC. A interface usada pela chamada depende do relay selecionado.</p>
    </section>
    <p className="muted">A rota seleciona o perfil de mídia. Em um grupo de saída, o perfil do membro pode prevalecer.
      Uma chamada pode usar outro perfil ao mudar de rota ou de tentativa.</p>
    {related.length > 0 ? <DataTable label="Mídia por rota e tentativa" rows={related} rowKey={(item) => item.key} columns={[
      { id: "route", label: "Rota", cell: ({ route, active }) => route + (active ? "" : " (desativada)") },
      { id: "legs", label: "Entrada → saída", cell: ({ inbound, outbound, group }) => `${inbound} → ${outbound}${group ? " (" + group + ")" : ""}` },
      { id: "profile", label: "Perfil configurado", cell: ({ media, override }) =>
        (media || "Sem perfil explícito") + (override ? " · sobrescrita do membro" : "") },
    ]} /> : <p>Nenhuma rota referencia este trunk na revisão.</p>}
    {media.length > 0 && <details open={related.some(({ media }) => Boolean(media))}>
      <summary>Ver perfis de mídia da revisão</summary>
      <DataTable label="Perfis de mídia da revisão" rows={media} rowKey={([name]) => name} columns={[
        { id: "name", label: "Perfil", cell: ([name]) => name },
        { id: "usage", label: "Referência", cell: ([name]) => {
          const routes = all.filter(({ media }) => media === name).length;
          const legs = profile.trunks.filter((trunk) => record(trunk).voip_profile === name).length;
          if (!routes && !legs) return "Sem referência";
          const summary = `${routes} ${routes === 1 ? "destino de rota" : "destinos de rota"} · ${legs} ${legs === 1 ? "perna de NAP" : "pernas de NAP"}`;
          return routes + legs > 1 ? "Compartilhado em " + summary : summary;
        } },
        { id: "caller", label: "Origem", cell: ([, item]) => item.caller.toUpperCase() },
        { id: "callee", label: "Destino", cell: ([, item]) => item.callee.toUpperCase() },
        { id: "codecs", label: "Codecs permitidos", cell: ([, item]) => strings(record(item).allowed_codecs) },
        { id: "order", label: "Ordem de preferência", cell: ([, item]) => strings(record(item).preferred_codecs) },
        { id: "dtmf", label: "DTMF", cell: ([, item]) => dtmfLabel(item) },
        { id: "target", label: "Codec alvo", cell: ([, item]) => scalar(record(item).transcode_to) },
        { id: "engine", label: "Engine solicitada", cell: ([, item]) => item.transcoding_engine ?
          transcodingEngineLabels[item.transcoding_engine] ?? "Indisponível" : "Padrão do compilador (Standard)" },
      ]} />
    </details>}
  </div>;
}
