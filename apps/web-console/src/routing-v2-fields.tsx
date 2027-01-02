import { cloneElement, createContext, useContext, useId, type ReactElement } from "react";
import type { CompilerDiagnostic } from "./api";
import {
  equivalentFilter, equivalentManipulation, maxLength,
  type NumberFilter, type NumberManipulation, type NumberPolicy,
} from "./routing-v2-model";

export const DiagnosticContext = createContext<CompilerDiagnostic[]>([]);

export function RouteField({ name, label, children, diagnosticAlias }: {
  name: string; label: string; diagnosticAlias?: string;
  children: ReactElement<{ id?: string; "aria-invalid"?: true; "aria-describedby"?: string }>;
}) {
  const id = useId();
  const diagnostics = useContext(DiagnosticContext);
  const messages = diagnostics.filter(({ field }) => field === name || field === diagnosticAlias || field.startsWith(`${name}[`));
  const invalid = messages.length > 0;
  return (
    <div className="route-field">
      <label htmlFor={id}>{label}</label>
      {cloneElement(children, { id, "aria-invalid": invalid ? true : undefined, "aria-describedby": invalid ? `${id}-error` : undefined })}
      {invalid && <span id={`${id}-error`} className="route-field-error">
        {messages.map(({ code, message }, index) => <span key={`${code}-${index}`}>{message}</span>)}
      </span>}
    </div>
  );
}

function initFilter(kind: NumberFilter["kind"], source: NumberFilter["source"]): NumberFilter {
  switch (kind) {
    case "exact":
    case "prefix": return { source, kind, value: "" };
    case "length": return { source, kind, minimum: 1, maximum: maxLength(source) };
    case "regex": return { source, kind, pattern: "" };
    case "any": return { source, kind };
  }
}

function initManipulation(kind: NumberManipulation["kind"], source: NumberManipulation["source"]): NumberManipulation {
  switch (kind) {
    case "affix": return { source, kind, strip: 0, prepend: "", append: "" };
    case "replace_prefix": return { source, kind, prefix: "", value: "" };
    case "replace": return { source, kind, value: "" };
    case "regex": return { source, kind, expression: "" };
    case "keep": return { source, kind };
  }
}

export function NumberFilterFields({ side, filter, onChange, advanced, compact = false }: {
  side: "a" | "b"; filter: NumberFilter; onChange: (value: NumberFilter) => void; advanced: boolean; compact?: boolean;
}) {
  const name = `${side}.filter`;
  return (
    <fieldset className="route-number-fields">
      <legend>{compact ? "Número" : "Filtro do número"} {side.toUpperCase()}</legend>
      <RouteField name={`${name}.source`} label="Representação do filtro">
        <select value={filter.source} onChange={(event) =>
          onChange({ ...filter, source: event.currentTarget.value as NumberFilter["source"] })}>
          <option value="original">Original</option>
          <option value="normalized">Normalizado</option>
        </select>
      </RouteField>
      <RouteField name={`${name}.kind`} label="Tipo de filtro">
        <select value={filter.kind} onChange={(event) =>
          onChange(initFilter(event.currentTarget.value as NumberFilter["kind"], filter.source))}>
          <option value="any">Qualquer número</option>
          <option value="exact">Número exato</option>
          <option value="prefix">Prefixo</option>
          <option value="length">Comprimento</option>
          {advanced && <option value="regex">Expressão regular</option>}
        </select>
      </RouteField>
      {(filter.kind === "exact" || filter.kind === "prefix") &&
        <RouteField name={`${name}.value`} label={filter.kind === "exact" ? "Número exato" : "Prefixo do filtro"}>
          <input required maxLength={maxLength(filter.source)} value={filter.value} onChange={(event) =>
            onChange({ ...filter, value: event.currentTarget.value })} />
        </RouteField>}
      {filter.kind === "length" && <>
        <RouteField name={`${name}.minimum`} label="Comprimento mínimo">
          <input type="number" required min={1} max={maxLength(filter.source)}
            value={Number.isNaN(filter.minimum) ? "" : filter.minimum} onChange={(event) =>
            onChange({ ...filter, minimum: event.currentTarget.valueAsNumber })} />
        </RouteField>
        <RouteField name={`${name}.maximum`} label="Comprimento máximo">
          <input type="number" required min={Number.isNaN(filter.minimum) ? 1 : filter.minimum}
            max={maxLength(filter.source)} value={Number.isNaN(filter.maximum) ? "" : filter.maximum} onChange={(event) =>
              onChange({ ...filter, maximum: event.currentTarget.valueAsNumber })} />
        </RouteField>
        <p className="muted">Use o mesmo valor nos dois limites para um comprimento exato.</p>
      </>}
      {filter.kind === "regex" ?
        <RouteField name={`${name}.pattern`} label="Expressão de correspondência">
          <input required maxLength={128} autoComplete="off" spellCheck={false} className="route-expression"
            placeholder="^[0-9]{8}$" value={filter.pattern} onChange={(event) =>
              onChange({ ...filter, pattern: event.currentTarget.value })} />
        </RouteField> :
        !compact && <p className="route-expression-preview">ERE do filtro <code>{equivalentFilter(filter)}</code></p>}
    </fieldset>
  );
}

export function NumberManipulationFields({
  side, manipulation, onChange, advanced, name = `${side}.manipulation`, showSource = true, compact = false,
}: {
  side: "a" | "b"; manipulation: NumberManipulation;
  onChange: (value: NumberManipulation) => void; advanced: boolean; name?: string; showSource?: boolean; compact?: boolean;
}) {
  const equivalent = equivalentManipulation(manipulation);
  return (
    <fieldset className="route-number-fields">
      <legend>{compact ? "Alterar número de" : "Manipulação do número"} {side.toUpperCase()}</legend>
      {showSource && <RouteField name={`${name}.source`} label="Representação da manipulação">
        <select value={manipulation.source} onChange={(event) =>
          onChange({ ...manipulation, source: event.currentTarget.value as NumberManipulation["source"] })}>
          <option value="original">Original</option>
          <option value="normalized">Normalizado</option>
        </select>
      </RouteField>}
      <RouteField name={`${name}.kind`} label="Tipo de manipulação" diagnosticAlias={name}>
        <select value={manipulation.kind} onChange={(event) =>
          onChange(initManipulation(event.currentTarget.value as NumberManipulation["kind"], manipulation.source))}>
          <option value="keep">Manter número</option>
          <option value="affix">{compact ? "Remover ou acrescentar dígitos" : "Strip, prepend e append"}</option>
          <option value="replace_prefix">Substituir prefixo</option>
          <option value="replace">Substituir número completo</option>
          {advanced && <option value="regex">Expressão regular</option>}
        </select>
      </RouteField>
      {manipulation.kind === "affix" && <>
        <RouteField name={`${name}.strip`} label={compact ? "Remover dígitos do início" : "Strip · dígitos iniciais"}>
          <input type="number" required min={0} max={20} value={Number.isNaN(manipulation.strip) ? "" : manipulation.strip} onChange={(event) =>
            onChange({ ...manipulation, strip: event.currentTarget.valueAsNumber })} />
        </RouteField>
        <RouteField name={`${name}.prepend`} label={compact ? "Adicionar no início" : "Prepend · prefixo"}>
          <input maxLength={21} pattern={"\\+?[0-9]{1,20}"} value={manipulation.prepend} onChange={(event) =>
            onChange({ ...manipulation, prepend: event.currentTarget.value })} />
        </RouteField>
        <RouteField name={`${name}.append`} label={compact ? "Adicionar no fim" : "Append · sufixo"}>
          <input maxLength={20} inputMode="numeric" pattern="[0-9]*" value={manipulation.append} onChange={(event) =>
            onChange({ ...manipulation, append: event.currentTarget.value })} />
        </RouteField>
        <p className="muted">Exemplo para 8 dígitos, strip 0 e prepend 11 <code>22040303 → 1122040303</code></p>
      </>}
      {manipulation.kind === "replace_prefix" &&
        <RouteField name={`${name}.prefix`} label="Prefixo a substituir">
          <input required maxLength={maxLength(manipulation.source)} value={manipulation.prefix} onChange={(event) =>
            onChange({ ...manipulation, prefix: event.currentTarget.value })} />
        </RouteField>}
      {(manipulation.kind === "replace" || manipulation.kind === "replace_prefix") &&
        <RouteField name={`${name}.value`} label={manipulation.kind === "replace" ? "Novo número" : "Novo prefixo"}>
          <input required={manipulation.kind === "replace"} maxLength={21} pattern={"\\+?[0-9]{1,20}"}
            value={manipulation.value} onChange={(event) => onChange({ ...manipulation, value: event.currentTarget.value })} />
        </RouteField>}
      {manipulation.kind === "regex" &&
        <RouteField name={`${name}.expression`} label="Expressão de substituição">
          <input required maxLength={258} autoComplete="off" spellCheck={false} className="route-expression"
            placeholder="/^([0-9]{8})$/11$1/" value={manipulation.expression} onChange={(event) =>
              onChange({ ...manipulation, expression: event.currentTarget.value })} />
        </RouteField>}
      {!compact && equivalent && <p className="route-expression-preview">ERE da manipulação <code>{equivalent}</code></p>}
      {manipulation.kind === "affix" && manipulation.strip > 0 &&
        <p className="muted">O strip exige a quantidade indicada de dígitos ASCII no início do número.</p>}
    </fieldset>
  );
}

export function NumberPolicyFields({ side, policy, onChange, advanced }: {
  side: "a" | "b"; policy: NumberPolicy; onChange: (value: NumberPolicy) => void; advanced: boolean;
}) {
  return (
    <div className="route-number">
      <NumberFilterFields side={side} filter={policy.filter} advanced={advanced}
        onChange={(filter) => onChange({ ...policy, filter })} />
      <NumberManipulationFields side={side} manipulation={policy.manipulation} advanced={advanced}
        onChange={(manipulation) => onChange({ ...policy, manipulation })} />
    </div>
  );
}

export function RegexExamples({ compact = false }: { compact?: boolean }) {
  return (
    <details className="route-examples">
      <summary>Exemplos de expressões POSIX ERE</summary>
      <p>Use <code>/expressão/substituição/</code> e referências <code>$1</code> a <code>$9</code>. O compilador valida as expressões ao criar o rascunho.</p>
      {compact && <p>Use âncoras ^ e $, dígitos ASCII, classes como [0-9] e grupos de captura. Limite de 128 caracteres em cada parte. A substituição aceita dígitos, + inicial e referências de captura, sem flags.</p>}
      <dl>
        <div><dt>Adicionar DDD</dt><dd><code>^[0-9]&#123;8&#125;$</code><br /><code>/^([0-9]&#123;8&#125;)$/11$1/</code></dd></div>
        <div><dt>Remover DDI</dt><dd><code>^\+55[0-9]&#123;10&#125;$</code><br /><code>/^\+55([0-9]&#123;10&#125;)$/$1/</code></dd></div>
        <div><dt>Remover prefixo proprietário</dt><dd><code>^10385555[0-9]&#123;8&#125;$</code><br /><code>/^10385555([0-9]&#123;8&#125;)$/$1/</code></dd></div>
      </dl>
    </details>
  );
}
