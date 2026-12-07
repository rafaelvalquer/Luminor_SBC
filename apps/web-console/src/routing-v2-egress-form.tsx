import { useState, type FormEvent } from "react";
import type { CompilerDiagnostic } from "./api";
import { DiagnosticContext, NumberManipulationFields, RouteField } from "./routing-v2-fields";
import type { EgressLegPolicy, EgressNumberPolicy, NumberManipulation } from "./routing-v2-model";

function EgressLegFields({ side, name, policy, onChange }: {
  side: "a" | "b"; name: string; policy: EgressLegPolicy;
  onChange: (policy: EgressLegPolicy) => void;
}) {
  function adjust(mode: EgressLegPolicy["mode"], manipulation?: NumberManipulation) {
    if (mode === "inherit") {
      onChange({ mode });
      return;
    }
    const { source = "original", ...operation } = manipulation ?? { kind: "keep" };
    onChange(mode === "replace" ? { mode, manipulation: { source, ...operation } }
      : { mode, manipulation: operation });
  }

  const manipulation: NumberManipulation | undefined = policy.mode === "inherit" ? undefined
    : policy.mode === "replace" ? policy.manipulation : { ...policy.manipulation, source: "normalized" };
  return (
    <fieldset className="route-number-fields">
      <legend>Número {side.toUpperCase()} no egresso</legend>
      <RouteField name={`${name}.mode`} label="Política do número" diagnosticAlias={name}>
        <select value={policy.mode} onChange={(event) =>
          adjust(event.currentTarget.value as EgressLegPolicy["mode"], manipulation)}>
          <option value="inherit">Herdar manipulação da rota</option>
          <option value="replace">Substituir manipulação da rota</option>
          <option value="compose">Compor sobre o resultado da rota</option>
        </select>
      </RouteField>
      {manipulation && <NumberManipulationFields side={side} name={`${name}.manipulation`}
        manipulation={manipulation} advanced showSource={policy.mode === "replace"}
        onChange={(value) => adjust(policy.mode, value)} />}
    </fieldset>
  );
}

export function EgressPolicyForm({ trunk, initial, diagnostics, readOnly, save, remove, close }: {
  trunk: string; initial?: EgressNumberPolicy; diagnostics: CompilerDiagnostic[]; readOnly: boolean;
  save: (policy: EgressNumberPolicy) => void; remove: () => void; close: () => void;
}) {
  const [policy, setPolicy] = useState(initial ?? {});
  const name = `egress_number_policies.${trunk}`;

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!readOnly && (policy.a || policy.b)) save(policy);
  }

  return (
    <form className="route-form" onSubmit={submit}>
      <DiagnosticContext.Provider value={diagnostics}>
        <fieldset disabled={readOnly} className="route-number">
          <legend>Manipulação por NAP</legend>
          <EgressLegFields side="a" name={`${name}.a`} policy={policy.a ?? { mode: "inherit" }}
            onChange={(a) => setPolicy((current) => ({ ...current, a }))} />
          <EgressLegFields side="b" name={`${name}.b`} policy={policy.b ?? { mode: "inherit" }}
            onChange={(b) => setPolicy((current) => ({ ...current, b }))} />
        </fieldset>
      </DiagnosticContext.Provider>
      <div className="route-actions">
        {!readOnly && <button className="primary" type="submit" disabled={!policy.a && !policy.b}>
          Aplicar política ao rascunho
        </button>}
        {!readOnly && initial && <button type="button" onClick={remove}>Remover política do rascunho</button>}
        <button type="button" onClick={close}>Fechar política</button>
      </div>
    </form>
  );
}
