import { useState, type FormEvent, type ReactNode } from "react";
import type { CompilerDiagnostic } from "./api";
import { DiagnosticContext, NumberPolicyFields, RegexExamples, RouteField } from "./routing-v2-fields";
import {
  asUTC, containsRegex, getRouteOptions, retryableResponses, targetKind, targetName,
  type Profile, type RoutingRoute,
} from "./routing-v2-model";

export function RouteDestinations({ profile, route, update, compact = false, originFields, destinationFields }: {
  profile: Profile; route: RoutingRoute; update: (fields: Partial<RoutingRoute>) => void;
  compact?: boolean; originFields?: ReactNode; destinationFields?: ReactNode;
}) {
  const { egresses, groups, media } = getRouteOptions(profile, route.inbound);
  const kind = targetKind(route.target);
  const target = targetName(route.target);
  const options = kind === "trunk" ? egresses.map(({ id }) => id) : groups.map(([id]) => id);
  const group = kind === "group" ? groups.find(([id]) => id === target)?.[1] : undefined;
  const enabledMembers = group?.members.filter(({ enabled }) => enabled !== false) ?? [];
  const canOverride = group && group.strategy !== "weighted" &&
    enabledMembers.length > 1 && enabledMembers.every(({ tariffs }) => !tariffs?.length);

  return (
    <div className="route-columns">
      <fieldset className="route-number-fields">
        <legend>{compact ? "Chamada de origem" : "Origem"}</legend>
        <RouteField name="inbound" label={compact ? "SIP Trunk de origem" : "NAP Origem"}>
          <select required value={route.inbound} onChange={(event) => {
            const inbound = event.currentTarget.value;
            const compatible = getRouteOptions(profile, inbound);
            const ids = kind === "trunk" ? compatible.egresses.map(({ id }) => id) : compatible.groups.map(([id]) => id);
            const nextTarget = ids.includes(target) ? target : "";
            update({
              inbound, target: kind === "trunk" ? { trunk: nextTarget } : { group: nextTarget },
              media_profile: compatible.media.some(([id]) => id === route.media_profile) ? route.media_profile :
                (compact && !route.media_profile && compatible.media.length === 1 ? compatible.media[0][0] : ""),
              ...(!compact && !nextTarget && route.failover?.mode === "override" ? { failover: { mode: "inherit" as const } } : {}),

            });
          }}>
            <option value="">Selecione um ingresso</option>
            {profile.trunks.filter(({ direction }) => direction === "inbound").map(({ id }) =>
              <option key={id}>{id}</option>)}
          </select>
        </RouteField>
        {originFields}
      </fieldset>
      <fieldset className="route-number-fields">
        <legend>{compact ? "Chamada de destino" : "Destino"}</legend>
        <RouteField name="target" label="Tipo de destino">
          <select value={kind} onChange={(event) => update({
            target: event.currentTarget.value === "trunk" ? { trunk: "" } : { group: "" },
            ...(!compact && route.failover?.mode === "override" ? { failover: { mode: "inherit" as const } } : {}),
          })}>
            <option value="trunk">{compact ? "SIP Trunk" : "NAP Destino"}</option>
            <option value="group">{compact ? "Grupo de rotas" : "Route Group"}</option>
          </select>
        </RouteField>
        <RouteField name={`target.${kind}`} label={kind === "trunk" ? (compact ? "SIP Trunk de destino" : "NAP Destino") : (compact ? "Grupo de rotas" : "Route Group")}>
          <select required value={target} disabled={!route.inbound} onChange={(event) => {
            const value = event.currentTarget.value;
            update({
              target: kind === "trunk" ? { trunk: value } : { group: value },
              ...(!compact && route.failover?.mode === "override" ? { failover: { mode: "inherit" as const } } : {}),
            });
          }}>
            <option value="">Selecione um destino</option>
            {options.map((id) => <option key={id}>{id}</option>)}
          </select>
        </RouteField>
        <RouteField name="media_profile" label="Perfil de mídia">
          <select required value={route.media_profile} disabled={!route.inbound}
            onChange={(event) => update({ media_profile: event.currentTarget.value })}>
            <option value="">Selecione um perfil</option>
            {media.map(([id]) => <option key={id}>{id}</option>)}
          </select>
        </RouteField>
        <RouteField name="failover.mode" label="Política de failover">
          <select value={route.failover?.mode ?? "inherit"} onChange={(event) => {
            const mode = event.currentTarget.value as "inherit" | "disabled" | "override";
            update({ failover: mode === "override" ? { mode, retries: 1, responses: [] } : { mode } });
          }}>
            <option value="inherit">Herdar do destino</option>
            <option value="disabled">Desativar</option>
            {(canOverride || route.failover?.mode === "override") && <option value="override">Substituir política do grupo</option>}
          </select>
        </RouteField>
        {compact && route.failover?.mode === "override" && !canOverride &&
          <p role="status">O destino selecionado exige outra política de failover.</p>}
        {route.failover?.mode === "override" && <>
          <RouteField name="failover.retries" label="Tentativas adicionais">
            <input type="number" required min={1} max={Math.max(1, enabledMembers.length - 1)}
              value={Number.isNaN(route.failover.retries) ? "" : route.failover.retries} onChange={(event) => {
                if (route.failover?.mode === "override") {
                  update({ failover: { ...route.failover, retries: event.currentTarget.valueAsNumber } });
                }
              }} />
          </RouteField>
          <RouteField name="failover.responses" label="Respostas SIP que permitem nova tentativa">
            <select multiple required value={route.failover.responses.map(String)} onChange={(event) => {
              if (route.failover?.mode === "override") {
                const responses = Array.from(event.currentTarget.selectedOptions, (option) => Number(option.value));
                update({ failover: { ...route.failover, responses } });
              }
            }}>
              {retryableResponses.map((code) => <option key={code} value={code}>{code}</option>)}
            </select>
          </RouteField>
        </>}
        {destinationFields}
      </fieldset>
    </div>
  );
}

const utcRange = { min: "1970-01-01T00:00:00", max: "2038-01-19T03:14:07" };

export function RouteForm({ initial, profile, diagnostics, readOnly, usedIds, close, save }: {
  initial: RoutingRoute; profile: Profile; diagnostics: CompilerDiagnostic[];
  readOnly: boolean; usedIds: Set<string>; close: () => void; save: (route: RoutingRoute) => void;
}) {
  const [route, setRoute] = useState(initial);
  const [advanced, setAdvanced] = useState(() => containsRegex(initial));
  const [error, setError] = useState("");
  const [changed, setChanged] = useState(false);
  const hasRegex = containsRegex(route);

  function update(fields: Partial<RoutingRoute>) {
    setRoute((previous) => ({ ...previous, ...fields }));
    setChanged(true);
    setError("");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (readOnly) return;
    if (usedIds.has(route.id)) {
      setError("Já existe uma rota com este identificador.");
      return;
    }
    if ((route.period.starts_at ?? "") >= (route.period.ends_at ?? "") && route.period.ends_at) {
      setError("O fim de funcionamento deve ser posterior ao início.");
      return;
    }
    save(route);
  }

  return (
    <DiagnosticContext.Provider value={changed ? [] : diagnostics}>
      <form className="route-form" onSubmit={submit}>
        <fieldset className="route-form" disabled={readOnly}>
          <div className="route-metadata">
            <RouteField name="id" label="Identificador">
              <input value={route.id} required readOnly={Boolean(initial.id)} maxLength={32} spellCheck={false}
                pattern={"[a-z][a-z0-9_\\-]*"} title="Letra minúscula seguida de letras minúsculas, dígitos, hífen ou sublinhado."
                onChange={(event) => update({ id: event.currentTarget.value })} />
            </RouteField>
            <RouteField name="name" label="Nome">
              <input required value={route.name} maxLength={80} onChange={(event) => update({ name: event.currentTarget.value })} />
            </RouteField>
            <div className="route-form-wide">
              <RouteField name="description" label="Descrição">
                <input value={route.description} maxLength={500} onChange={(event) => update({ description: event.currentTarget.value })} />
              </RouteField>
            </div>
            <RouteField name="priority" label="Prioridade">
              <input type="number" required min={0} max={65535} value={Number.isNaN(route.priority) ? "" : route.priority}
                onChange={(event) => update({ priority: event.currentTarget.valueAsNumber })} />
            </RouteField>
            <RouteField name="direction" label="Direção comercial">
              <select value={route.direction} onChange={(event) => update({ direction: event.currentTarget.value as RoutingRoute["direction"] })}>
                <option value="inbound">Entrada</option>
                <option value="outbound">Saída</option>
              </select>
            </RouteField>
            <RouteField name="period.starts_at" label="Início do funcionamento (UTC)">
              <input type="datetime-local" step={1} {...utcRange} value={route.period.starts_at?.slice(0, -1) ?? ""}
                onChange={(event) => update({ period: { ...route.period, starts_at: asUTC(event.currentTarget.value) } })} />
            </RouteField>
            <RouteField name="period.ends_at" label="Fim do funcionamento (UTC)">
              <input type="datetime-local" step={1} {...utcRange} value={route.period.ends_at?.slice(0, -1) ?? ""}
                onChange={(event) => update({ period: { ...route.period, ends_at: asUTC(event.currentTarget.value) } })} />
            </RouteField>
            <label className="route-checkbox">
              <input type="checkbox" checked={route.enabled} onChange={(event) => update({ enabled: event.currentTarget.checked })} /> Ativo na revisão
            </label>
          </div>
          <RouteDestinations profile={profile} route={route} update={update} />
          <label className="route-mode">
            Modo de numeração
            <select value={advanced ? "regex" : "easy"} onChange={(event) => setAdvanced(event.currentTarget.value === "regex")}>
              <option value="easy" disabled={hasRegex}>Modo Fácil</option>
              <option value="regex">Modo Expressão Regular</option>
            </select>
          </label>
          {hasRegex && !readOnly && <p className="muted">As expressões atuais ficam no modo avançado. Escolha filtros e manipulações fáceis para habilitar o Modo Fácil.</p>}
          {advanced && <RegexExamples />}
          <div className="route-columns">
            <NumberPolicyFields side="a" policy={route.a} advanced={advanced} onChange={(a) => update({ a })} />
            <NumberPolicyFields side="b" policy={route.b} advanced={advanced} onChange={(b) => update({ b })} />
          </div>
        </fieldset>
        {error && <p role="alert" className="error">{error}</p>}
        <div className="route-actions">
          {!readOnly && <button type="submit" className="primary">Aplicar ao rascunho</button>}
          <button type="button" onClick={close}>{readOnly ? "Fechar rota" : "Cancelar edição"}</button>
        </div>
      </form>
    </DiagnosticContext.Provider>
  );
}
