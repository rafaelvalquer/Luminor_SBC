import { useRef, useState } from "react";
import { targetName, type NumberFilter, type NumberManipulation, type Profile, type RoutingRoute } from "../../../src/routing-v2-model";
import { Button, Field } from "../design/controls";
import { DataTable, Panel, ResourceState, Status } from "../design/operations";
import { record, scalar } from "./profile";

function sourceLabel(source: NumberFilter["source"]) {
  return source === "normalized" ? "Sobre o número normalizado" : "Sobre o número recebido";
}

function filterLabel(filter: NumberFilter) {
  switch (filter.kind) {
    case "any": return "Qualquer número";
    case "exact": return `Exato: ${filter.value}`;
    case "prefix": return `Prefixo: ${filter.value}`;
    case "length": return `Comprimento: ${filter.minimum} a ${filter.maximum} caracteres`;
    case "regex": return `Expressão: ${filter.pattern}`;
  }
}

function manipulationLabel(rule: NumberManipulation) {
  switch (rule.kind) {
    case "keep": return "Manter";
    case "affix": return [
      rule.strip > 0 && `Remover ${rule.strip} caractere(s) iniciais`,
      rule.prepend && `Antepor ${rule.prepend}`,
      rule.append && `Acrescentar ${rule.append}`,
    ].filter(Boolean).join(" · ") || "Manter";
    case "replace_prefix": return `Trocar prefixo ${rule.prefix} por ${rule.value || "(vazio)"}`;
    case "replace": return `Substituir por ${rule.value}`;
    case "regex": return `Expressão: ${rule.expression}`;
  }
}

const strategyLabels = { priority: "Prioridade", least_cost: "Menor custo", weighted: "Distribuição ponderada" };

function failoverLabel(policy: unknown) {
  const { retries, responses } = record(policy);
  if (typeof retries !== "number" || !Array.isArray(responses)) return "Sem retentativas configuradas";
  return `${retries} retentativa(s) · respostas SIP ${responses.join(", ")}`;
}

function RouteDetail({ route, profile }: { route: RoutingRoute; profile: Profile }) {
  const target = targetName(route.target);
  const group = "group" in route.target ? profile.route_groups?.[target] : undefined;
  return <>
    <div className="inline">
      <Status tone={route.enabled ? "info" : "unknown"}>{route.enabled ? "Habilitada na revisão" : "Desabilitada na revisão"}</Status>
      <span>Prioridade {route.priority}</span><span>Perfil {route.media_profile}</span>
      {(route.period.starts_at || route.period.ends_at) && <span>
        Janela UTC · {route.period.starts_at ?? "Sem início definido"} → {route.period.ends_at ?? "Sem fim definido"}
      </span>}
    </div>
    {route.description && <p>{route.description}</p>}
    <ol className="v2-diagram" aria-label="Estrutura configurada da rota">
      <li><strong>Ingresso</strong><code>{route.inbound}</code></li>
      {(["a", "b"] as const).map((side) => <li key={side}>
        <strong>Número {side.toUpperCase()}</strong>
        <span>{sourceLabel(route[side].filter.source)} · {filterLabel(route[side].filter)}</span>
        <span>{sourceLabel(route[side].manipulation.source)} · {manipulationLabel(route[side].manipulation)}</span>
      </li>)}
      <li><strong>{"group" in route.target ? "Grupo de destinos" : "Trunk de destino"}</strong>
        <code>{target}</code>{group && <span>{strategyLabels[group.strategy]}</span>}</li>
    </ol>
    {group && <DataTable label="Destinos configurados do grupo" rows={group.members} rowKey={(member) => member.trunk} columns={[
      { id: "trunk", label: "Trunk", cell: (member) => member.trunk },
      { id: "priority", label: "Prioridade", cell: (member) => scalar(record(member).priority) },
      { id: "weight", label: "Peso", cell: (member) => scalar(record(member).weight) },
      { id: "media", label: "Perfil específico", cell: (member) => scalar(record(member).media_profile) },
      { id: "state", label: "Configuração", cell: (member) => member.enabled === false ? "Desabilitado" : "Habilitado" },
    ]} />}
    <p><strong>Fallback configurado</strong> · {route.failover?.mode === "disabled" ? "Desativado na rota" :
      route.failover?.mode === "override" ? failoverLabel(route.failover) :
      group ? `Herdado do grupo · ${failoverLabel(record(group).failover)}` : "Sem grupo de destinos"}</p>
    <p className="muted">Use a simulação V2 em Editor e simulação V2 para avaliar números A e B e ver os destinos previstos para um ingresso e horário.</p>
  </>;
}

function LegacyRoutes({ routes }: { routes: NonNullable<Profile["routes"]> }) {
  return <DataTable label="Rotas legadas da revisão" rows={routes} rowKey={(route) => JSON.stringify(route)} columns={[
    { id: "ingress", label: "Ingresso", cell: (route) => <code>{route.inbound}</code> },
    { id: "condition", label: "Condição", cell: (route) => {
      const fields = record(route);
      if (typeof fields.prefix === "string") return <>Prefixo <code>{fields.prefix}</code></>;
      if (typeof fields.number_regex === "string") return <>Expressão <code>{fields.number_regex}</code></>;
      return <>Número <code>{scalar(fields.number)}</code></>;
    } },
    { id: "target", label: "Destino", cell: (route) => {
      const fields = record(route);
      return typeof fields.route_group === "string" ? <>Grupo <code>{fields.route_group}</code></> : <code>{scalar(fields.outbound)}</code>;
    } },
    { id: "number", label: "Perfil de número", cell: (route) => scalar(record(route).number_profile) },
    { id: "media", label: "Perfil de mídia", cell: (route) => scalar(record(route).media_profile) },
  ]} />;
}

export function RoutingCatalog({ profile }: { profile: Profile }) {
  const [search, setSearch] = useState("");
  const [selection, setSelection] = useState<string | null>(null);
  const detail = useRef<HTMLDivElement>(null);
  const query = search.trim().toLocaleLowerCase("pt-BR");
  const routes = profile.routing_v2?.routes ?? [];
  const legacy = profile.routes ?? [];
  function matches(fields: unknown[]) {
    return fields.some((value) => typeof value === "string" && value.toLocaleLowerCase("pt-BR").includes(query));
  }
  const rows = routes.filter((route) => matches([route.id, route.name, route.inbound, targetName(route.target), route.media_profile]))
    .sort((left, right) => left.priority - right.priority || left.id.localeCompare(right.id));
  const legacyRows = legacy.filter((route) => {
    const fields = record(route);
    return matches([route.inbound, fields.outbound, fields.route_group, fields.media_profile, fields.number_profile]);
  });
  const selected = rows.find((route) => route.id === selection) ?? rows[0];
  return <div className="stack">
    <Panel title="Rotas configuradas">
      <Field label="Pesquisar rota" type="search" hint="Nome, identificador, ingresso, destino ou perfil"
        value={search} onChange={(event) => setSearch(event.target.value)} />
      <p className="muted" role="status">{rows.length + legacyRows.length} de {routes.length + legacy.length} rotas na revisão.</p>
      {!rows.length && !legacyRows.length && <ResourceState state="empty" message={query ?
        "Nenhuma rota corresponde à busca." : "A revisão não contém rotas."} />}
      {rows.length > 0 && <DataTable label="Rotas V2 da revisão" rows={rows} rowKey={(route) => route.id} columns={[
        { id: "route", label: "Rota V2", cell: (route) => <Button aria-pressed={selected?.id === route.id}
          onClick={() => { setSelection(route.id); detail.current?.focus(); }}>{route.name || route.id}</Button> },
        { id: "priority", label: "Prioridade", cell: (route) => route.priority },
        { id: "ingress", label: "Ingresso", cell: (route) => <code>{route.inbound}</code> },
        { id: "target", label: "Destino", cell: (route) => <>{"group" in route.target && "Grupo "}<code>{targetName(route.target)}</code></> },
        { id: "profile", label: "Perfil", cell: (route) => route.media_profile },
        { id: "state", label: "Configuração", cell: (route) => route.enabled ? "Habilitada" : "Desabilitada" },
      ]} />}
      {legacyRows.length > 0 && <LegacyRoutes routes={legacyRows} />}
    </Panel>
    {selected && <div ref={detail} tabIndex={-1}>
      <Panel title={`Estrutura da rota · ${selected.name || selected.id}`}><RouteDetail route={selected} profile={profile} /></Panel>
    </div>}
  </div>;
}
