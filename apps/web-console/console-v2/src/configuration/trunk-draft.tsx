import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type Revision } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import type { Profile } from "../../../src/routing-v2-model";
import { Button, Field, Select } from "../design/controls";
import { Notice } from "../design/operations";
import { allowedPeerIPv4, record, type ProfileRevision } from "./profile";

type Trunk = Profile["trunks"][number];
type Changes = { address: string; port: number; max_sessions?: number; max_caps?: number; listener?: string; source_group?: string | null };

function dnsHostname(value: string): boolean {
  const labels = value.split(".");
  return value.length <= 253 && labels.length > 1 && /[a-z]/.test(labels.at(-1) ?? "") &&
    labels.every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label));
}

export function TrunkDraft({ access, revision, trunk }: { access: Access; revision: ProfileRevision; trunk: Trunk }) {
  const original = record(trunk);
  const originalAddress = String(original.address ?? "");
  const transport = trunk.transport ?? "udp";
  const namedListeners = Object.entries(record(revision.profile.sip_listeners));
  const allowedListeners = namedListeners.filter(([, item]) => record(item).transport === transport);
  const groups = record(revision.profile.network_groups);
  const canSelectGroup = trunk.direction === "inbound" && namedListeners.length > 0 && Object.keys(groups).length > 0 &&
    (transport !== "tls" || original.reuse_tls_flow === true);
  const allowPublic = namedListeners.length > 0 && revision.profile.allow_public_sip_peers === true;
  const ipLabel = allowPublic ? "IPv4" : "IPv4 privado";
  const [address, setAddress] = useState(originalAddress);
  const [approved, setApproved] = useState(String(record(revision.profile.resolved_endpoints)[originalAddress] ?? ""));
  const [listener, setListener] = useState(String(original.listener ?? ""));
  const [group, setGroup] = useState(String(original.source_group ?? ""));
  const [proposed, setProposed] = useState<{ changes: Changes; approved?: string } | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  function usedByGroup(endpoint: string) {
    return Object.values(groups).some((members) => Array.isArray(members) && members.includes(endpoint));
  }

  function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const endpoint = address.trim();
    let approvedIP: string | undefined;
    if (!allowedPeerIPv4(endpoint, allowPublic)) {
      if (!dnsHostname(endpoint)) {
        setError(`Informe um ${ipLabel} ou um FQDN ASCII minúsculo, com ponto interno e sem ponto final.`);
        return;
      }
      if (trunk.transport === "tls") {
        setError(`Trunks TLS exigem ${ipLabel} literal. FQDN está disponível em UDP e TCP.`);
        return;
      }
      approvedIP = approved.trim();
      if (!allowedPeerIPv4(approvedIP, allowPublic)) {
        setError(`Informe o ${ipLabel} aprovado para este FQDN.`);
        return;
      }
      const shared = revision.profile.trunks.some((item) => item.id !== trunk.id && record(item).address === endpoint);
      if (shared && approvedIP !== record(revision.profile.resolved_endpoints)[endpoint]) {
        setError("Este FQDN é usado por outros trunks. Altere a associação em uma revisão que inclua todos eles.");
        return;
      }
      if (usedByGroup(endpoint) && approvedIP !== record(revision.profile.resolved_endpoints)[endpoint]) {
        setError("Este FQDN é usado por um grupo de origens. Atualize a associação em uma revisão do grupo.");
        return;
      }
    }
    const port = Number(data.get("port"));
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      setError("Informe uma porta entre 1024 e 65535.");
      return;
    }
    const changes: Changes = { address: endpoint, port };
    if (namedListeners.length > 0) {
      if (!allowedListeners.some(([name]) => name === listener)) {
        setError("Selecione o listener SIP do trunk.");
        return;
      }
      changes.listener = listener;
    }
    if (canSelectGroup) changes.source_group = group || null;
    if (trunk.direction === "inbound") {
      for (const key of ["max_sessions", "max_caps"] as const) {
        const input = String(data.get(key) ?? "");
        if (!input) continue;
        const value = Number(input);
        if (!Number.isSafeInteger(value) || value < 1 || value > 2147483647) {
          setError("Os limites precisam ser inteiros entre 1 e 2147483647.");
          return;
        }
        changes[key] = value;
      }
    }
    setError("");
    setNotice("");
    setProposed({ changes, approved: approvedIP });
  }

  async function save() {
    if (!proposed || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    const { changes, approved: approvedIP } = proposed;
    const trunks = revision.profile.trunks.map((item) => {
      if (item.id !== trunk.id) return item;
      const { source_group, ...fields } = changes;
      const updated = { ...item, ...fields, ...(source_group !== undefined ? { source_group } : {}) };
      if (source_group === null) delete updated.source_group;
      if (item.direction === "inbound") {
        if (changes.max_sessions === undefined) delete updated.max_sessions;
        if (changes.max_caps === undefined) delete updated.max_caps;
      }
      return updated;
    });
    const { resolved_endpoints, ...otherProfile } = revision.profile;
    const bindings = { ...record(resolved_endpoints) };
    if (originalAddress !== changes.address && !usedByGroup(originalAddress) &&
        !trunks.some((item) => record(item).address === originalAddress)) {
      delete bindings[originalAddress];
    }
    if (approvedIP) bindings[changes.address] = approvedIP;
    const profile = { ...otherProfile, trunks, ...(Object.keys(bindings).length ? { resolved_endpoints: bindings } : {}) };
    try {
      const saved = await request<Revision>("/config/drafts", { token: access.token, method: "POST", signal: controller.signal,
        body: { description: `Trunk ${trunk.id} a partir da revisão #${revision.id}`, profile },
        validationDetails: true });
      if (!controller.signal.aborted) {
        setNotice(`Rascunho #${saved.id} criado.`);
        setProposed(null);
      }
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) access.expire();
      else if (failure instanceof APIError && failure.status === 422) setError("O compilador rejeitou esta combinação. Confira endereço, porta e limites.");
      else setError(errorMessage(failure));
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <div className="stack">
    {notice && <Notice tone="success">{notice}</Notice>}
    {error && <Notice tone="danger">{error}</Notice>}
    {!notice && <form onSubmit={prepare} className="stack" hidden={!!proposed}>
      <Field label={transport === "tls" ? ipLabel : `${ipLabel} ou FQDN`} name="address"
        value={address} maxLength={transport === "tls" ? 15 : 253} onChange={(event) => {
          const next = event.target.value;
          setAddress(next);
          setApproved(String(record(revision.profile.resolved_endpoints)[next.trim()] ?? ""));
        }} required />
      {transport !== "tls" && dnsHostname(address.trim()) &&
        <Field label={`${ipLabel} aprovado`} name="approved_ip" value={approved} maxLength={15}
          onChange={(event) => setApproved(event.target.value)} required />}
      <Field label="Porta configurada" name="port" type="number" min={1024} max={65535}
        defaultValue={String(original.port ?? "")} required />
      {namedListeners.length > 0 && <Select label="Listener SIP" value={listener} onChange={setListener}
        options={[{ value: "", label: "Selecione" }, ...allowedListeners.map(([name]) => ({ value: name, label: name }))]} />}
      {canSelectGroup && <Select label="Grupo de origens adicional" value={group} onChange={setGroup}
        options={[{ value: "", label: "Sem grupo adicional" }, ...Object.keys(groups).sort().map((name) => ({ value: name, label: name }))]} />}
      {trunk.direction === "inbound" && <>
        <Field label="Limite de sessões" name="max_sessions" type="number" min={1} max={2147483647}
          defaultValue={String(original.max_sessions ?? "")} />
        <Field label="Limite de CPS" name="max_caps" type="number" min={1} max={2147483647}
          defaultValue={String(original.max_caps ?? "")} />
      </>}
      <Button type="submit">Revisar alterações</Button>
    </form>}
    {proposed && <div className="stack">
      <p>Revise os valores antes de criar um novo rascunho para o trunk <strong>{trunk.id}</strong>.</p>
      <dl className="v2-details"><div><dt>Endereço e porta</dt><dd>{proposed.changes.address}:{proposed.changes.port}</dd></div>
        {proposed.approved && <div><dt>{ipLabel} aprovado</dt><dd>{proposed.approved}</dd></div>}
        {proposed.changes.listener && <div><dt>Listener SIP</dt><dd>{proposed.changes.listener}</dd></div>}
        {proposed.changes.source_group !== undefined && <div><dt>Grupo de origens adicional</dt>
          <dd>{proposed.changes.source_group ?? "Sem grupo adicional"}</dd></div>}
        {trunk.direction === "inbound" && <>
          <div><dt>Limite de sessões</dt><dd>{proposed.changes.max_sessions ?? "Sem limite configurado"}</dd></div>
          <div><dt>Limite de CPS</dt><dd>{proposed.changes.max_caps ?? "Sem limite configurado"}</dd></div>
        </>}
      </dl>
      <div className="inline"><Button disabled={busy} onClick={() => setProposed(null)}>Voltar</Button>
        <Button tone="primary" busy={busy} onClick={() => void save()}>{busy ? "Salvando…" : "Criar rascunho"}</Button></div>
    </div>}
  </div>;
}
