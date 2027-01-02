import { useState, type FormEvent } from "react";
import type { CompilerDiagnostic } from "./api";
import { DiagnosticContext, NumberFilterFields, NumberManipulationFields, RegexExamples, RouteField } from "./routing-v2-fields";
import { RouteDestinations } from "./routing-v2-route-form";
import {
  containsRegex, equivalentFilter, equivalentManipulation, newRoute,
  type NumberPolicy, type Profile, type RoutingRoute,
} from "./routing-v2-model";

const sides = ["b", "a"] as const;
type Side = typeof sides[number];
type Section = keyof NumberPolicy;
type Numbering = Pick<RoutingRoute, Side>;

function startEasy(initial: RoutingRoute): Numbering {
  function easy({ filter, manipulation }: NumberPolicy): NumberPolicy {
    return {
      filter: filter.kind === "regex" ? { source: filter.source, kind: "any" } : filter,
      manipulation: manipulation.kind === "regex" ? { source: manipulation.source, kind: "keep" } : manipulation,
    };
  }
  return { a: easy(initial.a), b: easy(initial.b) };
}

function startRegex(easy: Numbering): Numbering {
  function regex({ filter, manipulation }: NumberPolicy): NumberPolicy {
    return {
      filter: filter.kind === "any" ? filter : { source: filter.source, kind: "regex", pattern: equivalentFilter(filter) },
      manipulation: manipulation.kind === "keep" ? manipulation : {
        source: manipulation.source, kind: "regex", expression: equivalentManipulation(manipulation) ?? "",
      },
    };
  }
  return { a: regex(easy.a), b: regex(easy.b) };
}

function RegexField({ side, section, policy, update }: {
  side: Side; section: Section; policy: NumberPolicy; update: (policy: NumberPolicy) => void;
}) {
  const filter = section === "filter";
  const rule = policy[section];
  const field = `${side}.${section}`;
  const text = rule.kind === "regex" ? ("pattern" in rule ? rule.pattern : rule.expression) : "";
  const retained = rule.kind !== "regex" && rule.kind !== "any" && rule.kind !== "keep";
  const label = filter ? `Número ${side.toUpperCase()}` : `Alterar número de ${side.toUpperCase()}`;
  const fallback = filter ? "Aceitar qualquer número" : "Manter número";

  function edit(value: string, retain: boolean) {
    const source = rule.source;
    update(filter
      ? { ...policy, filter: value ? { source, kind: "regex", pattern: value } :
        retain ? policy.filter : { source, kind: "any" } }
      : { ...policy, manipulation: value ? { source, kind: "regex", expression: value } :
        retain ? policy.manipulation : { source, kind: "keep" } });
  }

  return <fieldset className="route-number-fields">
    <legend>{label}</legend>
    <RouteField name={`${field}.source`} label="Representação">
      <select value={rule.source} onChange={(event) => {
        const source = event.currentTarget.value === "normalized" ? "normalized" : "original";
        update(filter ? { ...policy, filter: { ...policy.filter, source } }
          : { ...policy, manipulation: { ...policy.manipulation, source } });
      }}>
        <option value="original">Original</option>
        <option value="normalized">Normalizado</option>
      </select>
    </RouteField>
    <RouteField name={`${field}.${filter ? "pattern" : "expression"}`} label={filter ? "Expressão de correspondência" : "Expressão de substituição"}>
      <input autoComplete="off" spellCheck={false} className="route-expression" value={text}
        required={rule.kind === "regex" && !text} maxLength={filter ? 128 : 259}
        placeholder={filter ? "^[0-9]{8}$" : "/^([0-9]{8})$/11$1/"}
        onChange={(event) => edit(event.currentTarget.value, false)} />
    </RouteField>
    {retained ? <p className="muted">
      Regra histórica preservada até informar uma expressão ou escolher outra opção.
      {" "}<code>{filter ? equivalentFilter(policy.filter) : equivalentManipulation(policy.manipulation) ??
        (policy.manipulation.kind === "affix" ? `${policy.manipulation.strip} dígitos removidos · prefixo ${policy.manipulation.prepend || "vazio"} · sufixo ${policy.manipulation.append || "vazio"}` : "")}</code>
    </p> : <p className="muted">{rule.kind === "regex" && !text
      ? "Informe uma expressão para substituir a operação fácil ou escolha manter o número."
      : `Campo vazio: ${fallback.toLowerCase()}.`}</p>}
    {(retained || (rule.kind === "regex" && !text)) &&
      <button type="button" onClick={() => edit("", false)}>{fallback}</button>}
  </fieldset>;
}

export function SimpleRouteForm({ initial, profile, diagnostics, readOnly, usedIds, close, save }: {
  initial: RoutingRoute; profile: Profile; diagnostics: CompilerDiagnostic[];
  readOnly: boolean; usedIds: Set<string>; close: () => void; save: (route: RoutingRoute) => void;
}) {
  const [route, setRoute] = useState(initial);
  const [advanced, setAdvanced] = useState(() => containsRegex(initial));
  const [easy, setEasy] = useState(() => startEasy(initial));
  const [regex, setRegex] = useState<Numbering | null>(() => containsRegex(initial) ? { a: initial.a, b: initial.b } : null);
  const [regexChanged, setRegexChanged] = useState(false);
  const [visitedRegex, setVisitedRegex] = useState(() => containsRegex(initial));
  const [changed, setChanged] = useState(false);
  const [error, setError] = useState("");
  const historicalPriority = Boolean(initial.id) && initial.priority > 99 && route.priority === initial.priority;
  const numbers = advanced && regex ? regex : easy;

  function update(fields: Partial<RoutingRoute>) {
    setRoute((previous) => ({ ...previous, ...fields }));
    setChanged(true);
    setError("");
  }

  function updateNumbers(side: Side, policy: NumberPolicy) {
    if (advanced) {
      setRegex({ ...numbers, [side]: policy });
      setRegexChanged(true);
    } else setEasy({ ...easy, [side]: policy });
    setChanged(true);
    setError("");
  }

  function switchMode(next: boolean) {
    if (next && !regex) setRegex(startRegex(easy));
    if (next) setVisitedRegex(true);
    setAdvanced(next);
    setChanged(true);
    setError("");
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (readOnly) return;
    const name = route.name.trim();
    if (!name || /[\p{C}\p{Zl}\p{Zp}]/u.test(name)) {
      setError("Informe um nome com caracteres imprimíveis.");
      return;
    }
    if (!historicalPriority && (!Number.isInteger(route.priority) || route.priority < 0 || route.priority > 99)) {
      setError("Informe uma prioridade inteira de 0 a 99.");
      return;
    }
    let id = initial.id;
    if (!id) {
      const stem = name.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().replace(/[^a-z0-9]+/g, "-")
        .replace(/^[^a-z]+|-$/g, "") || "rota";
      id = stem.slice(0, 32);
      for (let index = 2; usedIds.has(id); index += 1) {
        const suffix = `-${index}`;
        id = stem.slice(0, 32 - suffix.length) + suffix;
      }
    }
    save({ ...route, ...numbers, id, name });
  }

  return <DiagnosticContext.Provider value={changed ? [] : diagnostics}>
    <form className="route-form" onSubmit={submit}>
      <fieldset className="route-form" disabled={readOnly}>
        <fieldset className="route-number-fields">
          <legend>Configurações gerais</legend>
          <div className="route-metadata">
            <RouteField name="name" label="Nome">
              <input required maxLength={80} value={route.name} onChange={(event) => update({ name: event.currentTarget.value })} />
            </RouteField>
            <RouteField name="priority" label="Prioridade">
              <input type="number" required min={0} max={historicalPriority ? initial.priority : 99} step={1}
                value={Number.isNaN(route.priority) ? "" : route.priority}
                onChange={(event) => update({ priority: event.currentTarget.valueAsNumber })} />
            </RouteField>
            <label className="route-checkbox">
              <input type="checkbox" checked={route.enabled} onChange={(event) => update({ enabled: event.currentTarget.checked })} /> Ativo
            </label>
          </div>
          <p className="muted">Prioridade 0 é a mais alta e 99 é a mais baixa para novos valores.
            {historicalPriority && " A prioridade histórica será mantida se você conservar o valor atual."}</p>
        </fieldset>
        <label className="route-mode">Modo de numeração
          <select value={advanced ? "regex" : "easy"} onChange={(event) => switchMode(event.currentTarget.value === "regex")}>
            <option value="easy">Fácil</option>
            <option value="regex">Expressão regular</option>
          </select>
        </label>
        {!advanced && visitedRegex && (regexChanged || containsRegex(initial)) &&
          <p className="notice" role="status">{containsRegex(initial)
            ? "Os campos que usavam expressão regular começam sem filtro ou manipulação no modo Fácil."
            : "Os valores anteriores do modo Fácil foram restaurados."} Ao salvar em Fácil, as expressões regulares não serão aplicadas.</p>}
        {advanced && <><RegexExamples compact />
          {!containsRegex(initial) && <p className="muted">Filtros convertidos para expressão regular passam a usar a precedência desse tipo de filtro no desempate.</p>}
        </>}
        <RouteDestinations compact profile={profile} route={route} update={update}
          originFields={<>
            <p className="muted">A vem da identidade de origem validada e B da URI chamada. Use Original para a entrada efetiva ou Normalizado para o resultado do normalizador do trunk.</p>
            <p className="muted">Para ativar uma rota V2, o trunk de origem precisa autorizar Caller IDs e usar a identidade recebida sem substituição legada.</p>
            {sides.map((side) => advanced
              ? <RegexField key={side} side={side} section="filter" policy={numbers[side]} update={(policy) => updateNumbers(side, policy)} />
              : <NumberFilterFields key={side} compact side={side} filter={numbers[side].filter} advanced={false}
                onChange={(filter) => updateNumbers(side, { ...numbers[side], filter })} />)}
          </>}
          destinationFields={<>
            <p className="muted">A alteração de B compõe a Request-URI. A alteração de A alimenta o From de saída, sujeito à autorização de Caller ID e às políticas aplicáveis do trunk.</p>
            {sides.map((side) => advanced
              ? <RegexField key={side} side={side} section="manipulation" policy={numbers[side]} update={(policy) => updateNumbers(side, policy)} />
              : <NumberManipulationFields key={side} compact side={side} manipulation={numbers[side].manipulation} advanced={false}
                onChange={(manipulation) => updateNumbers(side, { ...numbers[side], manipulation })} />)}
          </>} />
      </fieldset>
      {error && <p role="alert" className="error">{error}</p>}
      <div className="route-actions">
        {!readOnly && <button type="submit" className="primary">Salvar no rascunho</button>}
        <button type="button" onClick={close}>{readOnly ? "Fechar rota" : "Cancelar edição"}</button>
      </div>
    </form>
  </DiagnosticContext.Provider>;
}

export function newSimpleRoute() {
  return { ...newRoute(), priority: 50 };
}
