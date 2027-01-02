import { useEffect, useState } from "react";
import type { Profile } from "../../../src/routing-v2-model";
import { useResource, type Access } from "../../../src/resources";
import { Button, Check, Field } from "../design/controls";
import { allowedPeerIPv4, record } from "./profile";

type EndpointValue = { address: string; port: string };
export type ProxyPoolValue = { enabled: boolean; interval: string; endpoints: EndpointValue[] };
export type EgressProxyPool = { interval: number; endpoints: { address: string; port: number }[] };
type ProxyState = "up" | "down" | "pending" | "unknown";
type PoolHealth = {
  revision_id: number;
  observed_at?: string;
  pools: { trunk: string; endpoints: (EgressProxyPool["endpoints"][number] & { state: ProxyState })[] }[];
};
const stateLabel = { up: "Disponível", down: "Indisponível", pending: "Aguardando sonda", unknown: "Sem observação" };
const emptyEndpoint = { address: "", port: "5060" };

export function proxyPoolValue(pool: unknown): ProxyPoolValue {
  const value = record(pool);
  const endpoints = Array.isArray(value.endpoints) ? value.endpoints.map((item: unknown) => {
    const endpoint = record(item);
    return { address: String(endpoint.address ?? ""), port: String(endpoint.port ?? "") };
  }) : [{ ...emptyEndpoint }, { ...emptyEndpoint }];
  return { enabled: pool !== undefined, interval: String(value.interval ?? 10), endpoints };
}

export function validateProxyPool(
  value: ProxyPoolValue, allowPublic: boolean, peer: string, local: ReadonlySet<unknown>, others: number,
): EgressProxyPool {
  const interval = Number(value.interval);
  if (!Number.isInteger(interval) || interval < 1 || interval > 60) {
    throw new Error("Informe um intervalo de sondagem do pool de 1 a 60 segundos.");
  }
  if (value.endpoints.length < 2 || value.endpoints.length > 8) {
    throw new Error("Cadastre entre 2 e 8 proxies por pool.");
  }
  if (others + value.endpoints.length > 32) throw new Error("O perfil aceita até 32 endereços de proxy no total.");
  const seen = new Set<string>();
  const endpoints = value.endpoints.map(({ address: raw, port: rawPort }) => {
    const address = raw.trim();
    if (!allowedPeerIPv4(address, allowPublic)) {
      throw new Error(allowPublic ? "Informe um IPv4 unicast para cada proxy." : "Informe um IPv4 privado para cada proxy.");
    }
    if (address === peer || local.has(address)) {
      throw new Error("Use endereços de proxy diferentes do peer e dos endereços locais do SBC.");
    }
    const port = Number(rawPort);
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      throw new Error("Informe uma porta entre 1024 e 65535 para cada proxy.");
    }
    const key = address + ":" + port;
    if (seen.has(key)) throw new Error("Cadastre endereços e portas de proxy distintos.");
    seen.add(key);
    return { address, port };
  });
  return { interval, endpoints };
}

export function incompatibleProxyRouteGroup(profile: Profile, trunk?: string): string | undefined {
  if (!trunk) return;
  const active = new Set(profile.routes?.map((route) => route.route_group).filter(Boolean));
  for (const route of profile.routing_v2?.routes ?? []) {
    if (route.enabled && "group" in route.target) active.add(route.target.group);
  }
  return Object.entries(profile.route_groups ?? {}).find(([name, group]) => {
    if (!active.has(name)) return false;
    const members = group.members.filter((member) => member.enabled !== false);
    const supported = group.strategy === "priority" && group.availability === "probe" &&
      !members.some((member) => member.tariffs?.length);
    return !supported && members.some((member) => member.trunk === trunk);
  })?.[0];
}

export function EgressProxyFields({ access, revisionID, trunk, value, onChange, supported, observed, activeGroup }: {
  access: Access; revisionID: number; trunk?: string; value: ProxyPoolValue;
  onChange: (value: ProxyPoolValue) => void; supported: boolean; observed: boolean; activeGroup?: string;
}) {
  const [refresh, setRefresh] = useState(0);
  const path = observed && value.enabled && trunk ? "/config/egress-proxy-health" : null;
  const health = useResource<PoolHealth>(access, path, refresh);
  useEffect(() => {
    if (!path) return;
    const timer = setInterval(() => setRefresh((previous) => previous + 1), 30_000);
    return () => clearInterval(timer);
  }, [path]);
  const sample = health && "data" in health && health.data.revision_id === revisionID ? health.data : undefined;
  const current = sample?.pools.find((pool) => pool.trunk === trunk)?.endpoints;
  const sampleTime = current && sample?.observed_at ? Date.parse(sample.observed_at) : NaN;
  function update(index: number, patch: Partial<EndpointValue>) {
    onChange({ ...value, endpoints: value.endpoints.map((item, position) => position === index ? { ...item, ...patch } : item) });
  }
  return <div className="stack">
    <Check label="Balancear chamadas entre proxies disponíveis" checked={value.enabled}
      disabled={(!supported || activeGroup !== undefined) && !value.enabled} onChange={(event) => onChange({ ...value, enabled: event.target.checked })} />
    {activeGroup && <p className="muted" role="status">A perna de saída pertence ao grupo de rotas ativo {activeGroup}. Use uma rota direta ou um grupo prioritário com sondas SIP e sem tarifas por prefixo.</p>}
    {value.enabled && <>
      <p className="muted">O pool usa rotas diretas UDP ou TCP. Grupos de rotas ainda exigem trunks sem pool.
        Autorize os endereços dos proxies no firewall SIP para receber as respostas das sondas.</p>
      {!supported && <p className="muted" role="status">Desative o pool para usar transporte TLS ou uma NAP sem saída.</p>}
      <Field label="Intervalo de sondagem do pool (segundos)" type="number" min={1} max={60}
        value={value.interval} onChange={(event) => onChange({ ...value, interval: event.target.value })} />
      {observed && <p className="muted">As sondas mostram os endereços observados na revisão aplicada. Alterações no rascunho só terão estado após a aplicação.</p>}
      {Number.isFinite(sampleTime) && <p className="muted">Observado em <time dateTime={sample?.observed_at}>
        {new Date(sampleTime).toLocaleString("pt-BR")}</time>.</p>}
      {value.endpoints.map((item, index) => {
        const state = current?.find((entry) => entry.address === item.address.trim() && entry.port === Number(item.port))?.state;
        return <div key={index} className="stack">
          <Field label={`Endereço IPv4 do proxy ${index + 1}`} maxLength={15} value={item.address}
            onChange={(event) => update(index, { address: event.target.value })} />
          <Field label={`Porta SIP do proxy ${index + 1}`} type="number" min={1024} max={65535}
            value={item.port} onChange={(event) => update(index, { port: event.target.value })} />
          {observed && <p className="muted">Sonda do proxy {index + 1} · {stateLabel[state ?? "unknown"]}</p>}
          <Button disabled={value.endpoints.length <= 2} onClick={() =>
            onChange({ ...value, endpoints: value.endpoints.filter((_, position) => position !== index) })}>
            Remover proxy {index + 1}
          </Button>
        </div>;
      })}
      <div className="inline">
        <Button disabled={value.endpoints.length >= 8} onClick={() =>
          onChange({ ...value, endpoints: [...value.endpoints, { ...emptyEndpoint }] })}>Adicionar proxy</Button>
        {observed && <Button onClick={() => setRefresh((previous) => previous + 1)}>Atualizar sondas dos proxies</Button>}
      </div>
    </>}
  </div>;
}
