import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type HeaderSimulation, type Simulation } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import type { EffectiveVoip } from "../../../src/routing-v2-model";
import { Button, Field, Select } from "../design/controls";
import { DataTable, Notice, Panel, SIPMessage } from "../design/operations";
import "./shared.css";

type Mode = "legacy" | "invite" | "response";
type LegacySelection = NonNullable<Simulation["decision"]["selected"]>;
type LegacyDecision = Omit<Simulation["decision"], "selected"> & {
  selected: (Omit<LegacySelection, "manipulation"> & {
    media_profile?: string | null;
    effective_voip?: EffectiveVoip;
    number_profile?: string | null;
    next_hop?: string;
    manipulation?: NonNullable<LegacySelection["manipulation"]> & { strip?: number; prepend?: string };
    group?: {
      id: string;
      alternatives: string[];
      failover?: { trunks: string[]; responses: number[]; retries: number };
    };
  }) | null;
};
type LegacySimulation = { revision_id: number; decision: LegacyDecision };
const modes = [{ value: "legacy", label: "Seleção de rota legada" }, { value: "invite", label: "HMR de INVITE" },
  { value: "response", label: "HMR de resposta" }] as const;
const sensitiveHeader = /^(authorization|proxy-authorization|www-authenticate|proxy-authenticate)$/i;
const rejectionLabels: Record<string, string> = {
  inbound_mismatch: "Outro ingresso",
  number_mismatch: "Número fora da condição da rota",
  number_length_mismatch: "Comprimento fora da condição da rota",
  lower_precedence: "Menor precedência",
};

export function SimulationPage({ access }: { access: Access }) {
  const [mode, setMode] = useState<Mode>("legacy");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{ route: LegacySimulation } | { headers: HeaderSimulation } | null>(null);
  const pasted = useRef<string | null>(null);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    const input = new FormData(event.currentTarget);
    const revision = Number(input.get("revision"));
    if (revision < 1 || !Number.isSafeInteger(revision)) { setError("Informe uma revisão válida."); return; }
    const editor = String(input.get("message") ?? "");
    const message = pasted.current?.replace(/\r\n?/g, "\n") === editor ? pasted.current : editor;
    if (mode !== "legacy" && new TextEncoder().encode(message).length > 65535) {
      setError("A mensagem SIP excede o limite de 65.535 bytes em UTF-8."); return;
    }
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError("");
    setResult(null);
    const common = { revision_id: revision, inbound: String(input.get("inbound") ?? "") };
    const number = String(input.get("number") ?? "");
    const numberA = String(input.get("number_a") ?? "");
    const callID = String(input.get("call_id") ?? "");
    const options = { token: access.token, method: "POST" as const, signal: controller.signal };
    try {
      const next = mode === "legacy" ? { route: await request<LegacySimulation>("/routing/simulate", { ...options, body: { ...common, number } }) } :
        { headers: await request<HeaderSimulation>("/routing/simulate-headers", { ...options, body: {
          ...common, message, ...(mode === "response" ? { number } : {}), ...(numberA ? { number_a: numberA } : {}),
          ...(callID ? { call_id: callID } : {}),
        } }) };
      if (!controller.signal.aborted) setResult(next);
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) access.expire();
      else setError(errorMessage(failure));
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return <div className="stack">
    <Panel title="Simulação por revisão">
      <p className="muted">{mode === "legacy" ?
        "A seleção aplica as regras da revisão. Disponibilidade e capacidade em tempo real exigem consulta às engines." :
        "A prévia aplica à mensagem as regras de cabeçalhos da revisão."}</p>
      <form className="stack" onSubmit={submit} aria-busy={pending}>
        <fieldset className="v2-simulation-fields" disabled={pending}>
          <Select label="Tipo de simulação" value={mode} options={modes} onChange={(next) => {
            setMode(next); setResult(null); setError(""); pasted.current = null;
          }} />
          <Field label="Revisão" name="revision" type="number" min={1} required />
          <Field label="Trunk de ingresso" name="inbound" maxLength={32} required />
          {mode !== "invite" && <Field label="Número recebido" name="number" inputMode="tel" maxLength={40} required />}
          {mode === "response" && <>
            <Field label="Número A original" name="number_a" inputMode="tel" maxLength={40} />
            <Field label="Call-ID de ingresso" name="call_id" maxLength={255} />
          </>}
          {mode !== "legacy" && <label key={mode} className="v2-field v2-simulation-message">Mensagem SIP
            <textarea name="message" className="v2-code" rows={7} required spellCheck={false} autoCapitalize="off"
              onPaste={(event) => {
                const textarea = event.currentTarget;
                pasted.current = textarea.selectionStart === 0 && textarea.selectionEnd === textarea.value.length ?
                  event.clipboardData.getData("text/plain") : null;
              }} /></label>}
          <Button type="submit" tone="primary" busy={pending}>{pending ? "Simulando…" : "Simular"}</Button>
        </fieldset>
      </form>
      {error && <Notice tone="danger">{error}</Notice>}
    </Panel>
    {result && "route" in result && <LegacyResult result={result.route} />}
    {result && "headers" in result && <HeaderComparison result={result.headers} />}
  </div>;
}

function LegacyResult({ result }: { result: LegacySimulation }) {
  const { original_number, ingress_normalization, normalized_number, selected, discarded } = result.decision;
  const manipulation = selected?.manipulation;
  const failover = selected?.group?.failover;
  return <Panel title={`Decisão simulada · Revisão #${result.revision_id}`}>
    <p role="status"><strong>{selected ? <>Destino selecionado: <code>{selected.outbound}</code></> : "Nenhuma rota selecionada"}</strong></p>
    <dl className="v2-details">
      <div><dt>Número original</dt><dd><code>{original_number}</code></dd></div>
      {ingress_normalization && <div><dt>Normalização no ingresso</dt><dd><code>{ingress_normalization.number}</code></dd></div>}
      {ingress_normalization?.e164 && <div><dt>Formato E.164</dt><dd><code>{ingress_normalization.e164}</code></dd></div>}
      <div><dt>Número resultante</dt><dd><code>{normalized_number}</code></dd></div>
      {selected?.number_profile && <div><dt>Perfil de número</dt><dd>{selected.number_profile}</dd></div>}
      {manipulation?.replace_prefix && <div><dt>Substituição de prefixo {manipulation.applied === false && "(sem correspondência)"}</dt>
        <dd><code>{manipulation.replace_prefix.from} → {manipulation.replace_prefix.to || "(vazio)"}</code></dd></div>}
      {manipulation?.regex_replace && <div><dt>Expressão de substituição {manipulation.applied === false && "(sem correspondência)"}</dt>
        <dd><code>{manipulation.regex_replace.pattern} → {manipulation.regex_replace.replacement || "(vazio)"}</code></dd></div>}
      {!!manipulation?.strip && <div><dt>Caracteres iniciais removidos</dt><dd>{manipulation.strip}</dd></div>}
      {manipulation?.prepend && <div><dt>Prefixo acrescentado</dt><dd><code>{manipulation.prepend}</code></dd></div>}
      {selected?.media_profile && <div><dt>Perfil de mídia</dt><dd>{selected.media_profile}</dd></div>}
      {selected?.effective_voip && <div><dt>Codecs efetivos</dt>
        <dd>{selected.effective_voip.allowed_codecs.join(", ") || "Negociação sem filtro adicional"}
          {selected.effective_voip.transcode_to ? " → " + selected.effective_voip.transcode_to : ""}</dd></div>}
      {!!selected?.effective_voip?.automatic_fallbacks?.length && <div><dt>Se faltar codec comum na oferta</dt>
        <dd>{selected.effective_voip.automatic_fallbacks.map(({ source, target }) =>
          source + " → " + target).join(", ")} · RTPengine W2</dd></div>}
      {selected?.group && <div><dt>Grupo selecionado</dt><dd>{selected.group.id}</dd></div>}
      {selected?.uri && <div><dt>URI resultante</dt><dd><code>{selected.uri}</code></dd></div>}
      {selected?.next_hop && <div><dt>Próximo salto</dt><dd><code>{selected.next_hop}</code></dd></div>}
    </dl>
    {failover && <div>
      <h3>Retentativas previstas</h3>
      <p className="muted">Até {failover.retries} retentativa(s) após respostas SIP {failover.responses.join(", ")}.</p>
      {failover.trunks.length > 0 && <ol>{failover.trunks.map((trunk) => <li key={trunk}><code>{trunk}</code></li>)}</ol>}
    </div>}
    {!!selected?.group?.alternatives.length && <p><strong>Alternativas retornadas</strong> · {selected.group.alternatives.join(", ")}</p>}
    {discarded.length > 0 && <DataTable label="Rotas descartadas"
      rows={discarded.map((route, index) => ({ ...route, index }))} rowKey={(row) => String(row.index)} columns={[
        { id: "target", label: "Destino descartado", cell: (row) => row.outbound },
        { id: "reason", label: "Motivo", cell: (row) => rejectionLabels[row.reason] ?? row.reason },
      ]} />}
  </Panel>;
}

function HeaderComparison({ result }: { result: HeaderSimulation }) {
  const { decision } = result;
  const changes = [["Adicionado", decision.added], ["Alterado", decision.changed], ["Removido", decision.removed]] as const;
  const rows = changes.flatMap(([action, entries]) => entries.map((entry) => ({ ...entry, action })));
  return <Panel title={`Prévia HMR · Revisão #${result.revision_id}`}>
    <div className="v2-diff"><SIPMessage label="Mensagem original" message={decision.original} />
      <SIPMessage label="Mensagem resultante" message={decision.result} /></div>
    <DataTable label="Alterações nos cabeçalhos" rows={rows} rowKey={(row) => `${row.action}-${row.header}`} columns={[
      { id: "name", label: "Cabeçalho", cell: (row) => row.header },
      { id: "action", label: "Ação", cell: (row) => row.action },
      { id: "before", label: "Antes", cell: (row) => sensitiveHeader.test(row.header) ? "[oculto]" : row.before.join(", ") || "—" },
      { id: "after", label: "Depois", cell: (row) => sensitiveHeader.test(row.header) ? "[oculto]" : row.after.join(", ") || "—" },
      { id: "rule", label: "Regra", cell: (row) => row.rule ?? "—" },
    ]} />
    <dl className="v2-details"><div><dt>SHA-256 do perfil</dt><dd><code>{decision.profile_sha256}</code></dd></div>
      <div><dt>SHA-256 do OpenSIPS</dt><dd><code>{decision.artifact_sha256}</code></dd></div>
      {decision.status_mapping && <div><dt>Código SIP</dt><dd>{decision.status_mapping.before} → {decision.status_mapping.after}</dd></div>}
    </dl>
  </Panel>;
}
