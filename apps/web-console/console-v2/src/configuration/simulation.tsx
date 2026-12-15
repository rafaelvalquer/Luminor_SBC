import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type HeaderSimulation, type Simulation } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import { Button, Field, Select } from "../design/controls";
import { DataTable, Notice, Panel, SIPMessage } from "../design/operations";
import "./shared.css";

type Mode = "legacy" | "invite" | "response";
const modes = [{ value: "legacy", label: "Seleção de rota legada" }, { value: "invite", label: "HMR de INVITE" },
  { value: "response", label: "HMR de resposta" }] as const;
const sensitiveHeader = /^(authorization|proxy-authorization|www-authenticate|proxy-authenticate)$/i;

export function SimulationPage({ access }: { access: Access }) {
  const [mode, setMode] = useState<Mode>("legacy");
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<{ route: Simulation } | { headers: HeaderSimulation } | null>(null);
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
      const next = mode === "legacy" ? { route: await request<Simulation>("/routing/simulate", { ...options, body: { ...common, number } }) } :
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
    {result && "route" in result && <Panel title={`Decisão simulada · Revisão #${result.route.revision_id}`}>
      <dl className="v2-details"><div><dt>Entrada</dt><dd>{result.route.decision.original_number}</dd></div>
        <div><dt>Número normalizado</dt><dd>{result.route.decision.normalized_number}</dd></div>
        <div><dt>Destino selecionado</dt><dd>{result.route.decision.selected?.outbound ?? "Nenhum"}</dd></div>
        {result.route.decision.selected?.uri && <div><dt>URI resultante</dt><dd><code>{result.route.decision.selected.uri}</code></dd></div>}</dl>
      <DataTable label="Rotas descartadas" rows={result.route.decision.discarded} rowKey={(row) => `${row.outbound}-${row.reason}`} columns={[
        { id: "target", label: "Destino descartado", cell: (row) => row.outbound }, { id: "reason", label: "Motivo", cell: (row) => row.reason },
      ]} />
    </Panel>}
    {result && "headers" in result && <HeaderComparison result={result.headers} />}
  </div>;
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
