import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type Revision } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import type { Profile } from "../../../src/routing-v2-model";
import { Button, Check, Field, Select } from "../design/controls";
import { CodeEditor, Notice } from "../design/operations";
import { allowedPeerIPv4, record, type ProfileRevision } from "./profile";
import { logicalTrunks, updateTrunkDirection, type TrunkDirection, type TrunkPair } from "./trunk-pairs";

type Trunk = Profile["trunks"][number];
type Changes = { address: string; port: number; max_sessions?: number; max_caps?: number; listener?: string; transport?: Trunk["transport"] };
type Probe = { enabled: boolean; interval?: number };
type SourceGroup = { name: string; members: string[]; bindings: Record<string, string> };

function dnsHostname(value: string): boolean {
  const labels = value.split(".");
  return value.length <= 253 && labels.length > 1 && /[a-z]/.test(labels.at(-1) ?? "") &&
    labels.every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label));
}

export function TrunkDraft({ access, revision, trunk, logicalID, pair, onSaved, close }: {
  access: Access; revision: ProfileRevision; trunk?: Trunk; logicalID?: string; pair?: TrunkPair; onSaved: (item: Revision) => void; close: () => void;
}) {
  const original = record(trunk);
  const originalAddress = String(original.address ?? "");
  const [name, setName] = useState(logicalID ?? trunk?.id ?? "");
  const [direction, setDirection] = useState<TrunkDirection>(pair ? "bidirectional" : trunk?.direction ?? "outbound");
  const hasIngress = direction !== "outbound";
  const hasEgress = direction !== "inbound";
  const oldEgress = pair?.egress ?? (trunk?.direction === "outbound" ? trunk.id : undefined);
  const editedIDs = new Set(pair ? [pair.ingress, pair.egress] : trunk ? [trunk.id] : []);
  const [transport, setTransport] = useState<NonNullable<Trunk["transport"]>>(trunk?.transport ?? "udp");
  const namedListeners = Object.entries(record(revision.profile.sip_listeners));
  const allowedListeners = namedListeners.filter(([, item]) => record(item).transport === transport);
  const groups = record(revision.profile.network_groups);
  const originalGroup = typeof original.source_group === "string" ? original.source_group : "";
  const canEditGroup = hasIngress && namedListeners.length > 0 &&
    (transport !== "tls" || original.reuse_tls_flow === true);
  const allowPublic = namedListeners.length > 0 && revision.profile.allow_public_sip_peers === true;
  const ipLabel = allowPublic ? "IPv4" : "IPv4 privado";
  const [address, setAddress] = useState(originalAddress);
  const [approved, setApproved] = useState(String(record(revision.profile.resolved_endpoints)[originalAddress] ?? ""));
  const [listener, setListener] = useState(String(original.listener ?? ""));
  const [group, setGroup] = useState(originalGroup);
  const [membersText, setMembersText] = useState(() => {
    const existing = groups[originalGroup];
    return Array.isArray(existing) ? existing.join("\n") : "";
  });
  const probes = record(revision.profile.trunk_probes);
  const previouslyProbed = Array.isArray(probes.trunks)
    ? probes.trunks.filter((value): value is string => typeof value === "string") : [];
  const wasProbed = previouslyProbed.includes(oldEgress ?? "");
  const individualIntervals = record(probes.intervals);
  const previousOverride = individualIntervals[oldEgress ?? ""];
  const sharedInterval = typeof probes.interval === "number" ? probes.interval : 30;
  const legacyLongInterval = wasProbed && previousOverride === undefined && sharedInterval > 60;
  const [probeEnabled, setProbeEnabled] = useState(wasProbed);
  const [channelUnlimited, setChannelUnlimited] = useState(original.max_sessions === undefined);
  const [proposed, setProposed] = useState<{
    id: string; changes: Changes; approved?: string; sourceGroup?: SourceGroup | null; probe?: Probe;
  } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  function usedByGroup(endpoint: string, except?: string) {
    return Object.entries(groups).some(([name, members]) => name !== except && Array.isArray(members) && members.includes(endpoint));
  }

  function readGroup(endpoint: string, approvedIP?: string): SourceGroup | null {
    const name = group.trim();
    const rows = membersText.split(/\r?\n/).map((row) => row.trim()).filter(Boolean);
    if (!name && rows.length === 0) return null;
    if (!/^[a-z][a-z0-9_-]{0,31}$/.test(name) || !rows.length) {
      throw new Error("Informe o identificador do grupo e pelo menos uma origem.");
    }
    if (name !== originalGroup && Object.hasOwn(groups, name)) {
      throw new Error("Esse grupo já pertence a outro trunk de ingresso.");
    }
    const existing = record(revision.profile.resolved_endpoints);
    const members: string[] = [];
    const bindings: Record<string, string> = {};
    for (const row of rows) {
      const [member, pin, extra] = row.split("=").map((part) => part.trim());
      if (members.includes(member) || extra !== undefined) throw new Error("Use uma origem distinta por linha.");
      if (dnsHostname(member)) {
        const approvedValue = pin ?? (member === endpoint ? approvedIP : existing[member]);
        if (typeof approvedValue !== "string" || !allowedPeerIPv4(approvedValue, allowPublic)) {
          throw new Error(`Associe o ${ipLabel} aprovado ao FQDN com o formato nome=IPv4.`);
        }
        const shared = usedByGroup(member, originalGroup) ||
          revision.profile.trunks.some((item) => !editedIDs.has(item.id) && record(item).address === member);
        if ((shared && approvedValue !== existing[member]) || (member === endpoint && approvedValue !== approvedIP)) {
          throw new Error("O FQDN precisa manter o IPv4 já usado pelos demais trunks ou grupos.");
        }
        bindings[member] = approvedValue;
      } else {
        const [ip, prefix, tail] = member.split("/");
        if (pin !== undefined || tail !== undefined || !allowedPeerIPv4(ip, allowPublic) ||
            prefix !== undefined && !/^(?:[1-9]|[12][0-9]|3[012])$/.test(prefix)) {
          throw new Error("Use IPv4, rede CIDR ou FQDN com IPv4 aprovado nas origens do grupo.");
        }
      }
      members.push(member);
    }
    return { name, members, bindings };
  }

  function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const id = name.trim();
    if (!/^[a-z][a-z0-9_-]{0,31}$/.test(id) || (!trunk && (revision.profile.trunks.some((item) => item.id === id) || logicalTrunks(revision.profile).some((item) => item.id === id)))) {
      setError("Use um nome único com 1 a 32 caracteres minúsculos, começando por uma letra.");
      return;
    }
    const endpoint = address.trim();
    let approvedIP: string | undefined;
    if (!allowedPeerIPv4(endpoint, allowPublic)) {
      if (!dnsHostname(endpoint)) {
        setError(`Informe um ${ipLabel} ou um FQDN ASCII minúsculo, com ponto interno e sem ponto final.`);
        return;
      }
      if (transport === "tls") {
        setError(`Trunks TLS exigem ${ipLabel} literal. FQDN está disponível em UDP e TCP.`);
        return;
      }
      approvedIP = approved.trim();
      if (!allowedPeerIPv4(approvedIP, allowPublic)) {
        setError(`Informe o ${ipLabel} aprovado para este FQDN.`);
        return;
      }
      const shared = revision.profile.trunks.some((item) => !editedIDs.has(item.id) && record(item).address === endpoint);
      if (shared && approvedIP !== record(revision.profile.resolved_endpoints)[endpoint]) {
        setError("Este FQDN é usado por outros trunks. Altere a associação em uma revisão que inclua todos eles.");
        return;
      }
      if (usedByGroup(endpoint, originalGroup) && approvedIP !== record(revision.profile.resolved_endpoints)[endpoint]) {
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
    if (!trunk || (trunk.transport ?? "udp") !== transport) changes.transport = transport;
    if (namedListeners.length > 0) {
      if (!allowedListeners.some(([name]) => name === listener)) {
        setError("Selecione o listener SIP do trunk.");
        return;
      }
      if (trunk && listener !== original.listener && !revision.profile.trunks.some((item) =>
        !editedIDs.has(item.id) && record(item).listener === original.listener)) {
        setError("A troca deixaria o listener anterior sem trunks. Faça a alteração em uma revisão conjunta.");
        return;
      }
      changes.listener = listener;
    }
    let sourceGroup: SourceGroup | null | undefined;
    if (!hasIngress && originalGroup) sourceGroup = null;
    if (canEditGroup) {
      try {
        sourceGroup = readGroup(endpoint, approvedIP);
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : "Não foi possível validar o grupo.");
        return;
      }
    }
    if (hasIngress) {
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
    const intervalEntry = String(data.get("probe_interval") ?? "");
    const interval = intervalEntry ? Number(intervalEntry) : undefined;
    if (hasEgress && probeEnabled && (interval === undefined ? !legacyLongInterval
      : !Number.isInteger(interval) || interval < 1 || interval > 60)) {
      setError("Informe um intervalo de 1 a 60 segundos para SIP OPTIONS.");
      return;
    }
    const changedInterval = probeEnabled && interval !== undefined && interval !== (previousOverride ?? sharedInterval);
    const probe = (hasEgress && (probeEnabled !== wasProbed || changedInterval)) || (!hasEgress && wasProbed)
      ? { enabled: hasEgress && probeEnabled, interval: changedInterval ? interval : undefined } : undefined;
    setError("");
    setProposed({ id, changes, approved: approvedIP, sourceGroup, probe });
  }

  async function save() {
    if (!proposed || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    const { id, changes, approved: approvedIP, sourceGroup, probe } = proposed;
    const apply = (item: Trunk): Trunk => {
      const updated = { ...record(item), ...item, ...changes };
      if (pair || direction === "bidirectional") updated.transport = transport;
      if (item.direction === "outbound") {
        for (const key of ["max_sessions", "max_caps", "source_group", "reuse_tls_flow", "digest", "caller_id"]) {
          delete (updated as Record<string, unknown>)[key];
        }
      } else {
        if (sourceGroup !== undefined) {
          if (sourceGroup) (updated as Record<string, unknown>).source_group = sourceGroup.name;
          else delete (updated as Record<string, unknown>).source_group;
        }
        if (changes.max_sessions === undefined) delete updated.max_sessions;
        if (changes.max_caps === undefined) delete updated.max_caps;
      }
      return updated;
    };
    const { trunks, pairs, selected, retained } = updateTrunkDirection(revision.profile, id, direction, apply, trunk, pair);
    const { resolved_endpoints, network_groups, trunk_probes, trunk_pairs: _pairs, ...otherProfile } = revision.profile;
    let updatedProbes = trunk_probes;
    const egress = hasEgress ? selected?.egress ?? retained : undefined;
    const movedProbe = wasProbed && egress !== oldEgress;
    if (probe || movedProbe) {
      const members = previouslyProbed.filter((entry) => entry !== oldEgress && entry !== egress);
      const intervals = { ...individualIntervals };
      if (oldEgress) delete intervals[oldEgress];
      if (egress && (probe?.enabled ?? wasProbed)) {
        members.push(egress);
        const configured = probe?.interval ?? previousOverride;
        if (typeof configured === "number") intervals[egress] = configured;
      }
      const { intervals: _previous, ...settings } = probes;
      updatedProbes = members.length ? { ...settings, trunks: members, interval: sharedInterval,
        ...(Object.keys(intervals).length ? { intervals } : {}) } : undefined;
    }
    const bindings = { ...record(resolved_endpoints) };
    const updatedGroups = { ...record(network_groups) };
    if (sourceGroup !== undefined) {
      if (originalGroup) delete updatedGroups[originalGroup];
      if (sourceGroup) {
        updatedGroups[sourceGroup.name] = sourceGroup.members;
        Object.assign(bindings, sourceGroup.bindings);
      }
    }
    if (approvedIP) bindings[changes.address] = approvedIP;
    for (const name of Object.keys(bindings)) {
      if (!trunks.some((item) => record(item).address === name) &&
          !Object.values(updatedGroups).some((members) => Array.isArray(members) && members.includes(name))) delete bindings[name];
    }
    const profile = { ...otherProfile, trunks, ...(Object.keys(updatedGroups).length ? { network_groups: updatedGroups } : {}),
      ...(Object.keys(bindings).length ? { resolved_endpoints: bindings } : {}),
      ...(updatedProbes !== undefined ? { trunk_probes: updatedProbes } : {}),
      ...(Object.keys(pairs).length ? { trunk_pairs: pairs } : {}) };
    try {
      const saved = await request<Revision>("/config/drafts", { token: access.token, method: "POST", signal: controller.signal,
        body: { description: `Trunk ${id} a partir da revisão #${revision.id}`, profile },
        validationDetails: true });
      if (!controller.signal.aborted) onSaved(saved);
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) access.expire();
      else if (failure instanceof APIError && failure.status === 422) setError("O compilador rejeitou esta combinação. Confira os campos do trunk e as dependências de listeners, origens e rotas.");
      else setError(errorMessage(failure));
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  return <div className="stack">
    {error && <Notice tone="danger">{error}</Notice>}
    <form onSubmit={prepare} className="stack" hidden={!!proposed}>
      <h3>Geral</h3>
      <Field label="Nome" hint={trunk ? "Identificador usado pelas rotas, grupos e políticas SIP." : "Use um identificador único em minúsculas."}
        value={name} maxLength={32} required readOnly={!!trunk} onChange={(event) => setName(event.target.value)} />
      <Select label="Direção" value={direction} onChange={setDirection}
        options={[
          ...(!trunk || (!pair && trunk.direction === "inbound") ? [{ value: "inbound" as const, label: "Entrada" }] : []),
          ...(!trunk || (!pair && trunk.direction === "outbound") ? [{ value: "outbound" as const, label: "Saída" }] : []),
          ...(transport === "tls" ? [] : [{ value: "bidirectional" as const, label: "Bidirecional" }]),
        ]} />
      {trunk && <p className="muted">A direção existente é preservada porque pode estar vinculada a rotas ou ao REGISTER.</p>}
      {direction === "bidirectional" && <p className="muted">Recebe e envia chamadas pelo mesmo ponto SIP. As rotas de entrada e saída são configuradas separadamente.</p>}
      {transport === "tls" && <p className="muted">Para TLS, configure trunks separados para cada direção.</p>}
      <Field label="Domínio" name="address" hint={transport === "tls" ? ipLabel : `${ipLabel} ou FQDN. O FQDN exige um IPv4 aprovado.`}
        value={address} maxLength={transport === "tls" ? 15 : 253} onChange={(event) => {
          const next = event.target.value;
          setAddress(next);
          setApproved(String(record(revision.profile.resolved_endpoints)[next.trim()] ?? ""));
        }} required />
      {transport !== "tls" && dnsHostname(address.trim()) &&
        <Field label={`${ipLabel} aprovado`} name="approved_ip" value={approved} maxLength={15}
          onChange={(event) => setApproved(event.target.value)} required />}
      <Field label={hasEgress ? "Porta do domínio" : "Porta de origem"} name="port"
        type="number" min={1024} max={65535} defaultValue={String(original.port ?? 5060)} required
        hint={transport === "udp" && hasIngress
          ? (hasEgress ? "Identifica a origem UDP e define o destino das chamadas de saída." : "Porta de origem usada para identificar o ingresso UDP.")
          : hasEgress ? "Porta de destino para a saída. O ingresso TCP ou TLS usa IP, transporte e listener."
          : "O ingresso usa IP, transporte e listener. A porta de origem TCP ou TLS pode ser efêmera."} />
      <h3>Transporte</h3>
      <Select label="Tipo de transporte SIP" value={transport} disabled={trunk?.transport === "tls"} onChange={(value) => {
        setTransport(value);
        if (!namedListeners.some(([key, item]) => key === listener && record(item).transport === value)) setListener("");
      }} options={trunk?.transport === "tls" ? [{ value: "tls", label: "TLS" }] :
        [{ value: "udp", label: "UDP" }, { value: "tcp", label: "TCP" }]} />
      <h3>Rede e NAT</h3>
      {namedListeners.length > 0 && <Select label="Listener SIP" value={listener} onChange={setListener}
        options={[{ value: "", label: "Selecione" }, ...allowedListeners.map(([name]) => ({ value: name, label: name }))]} />}
      {canEditGroup && <>
        <Field label="Grupo de origens adicional" value={group} maxLength={32} onChange={(event) => setGroup(event.target.value)} />
        <CodeEditor label="Origens do grupo (IPv4, CIDR ou FQDN=IPv4, uma por linha)" value={membersText} onChange={setMembersText} />
      </>}
      {hasIngress && <>
        <h3>Limites e timeouts</h3>
        <Check label="Ilimitado" checked={channelUnlimited} onChange={(event) => setChannelUnlimited(event.target.checked)} />
        <Field label="Limite de canais alocados" name="max_sessions" type="number" min={1} max={2147483647}
          hint="Limite de chamadas simultâneas no ingresso."
          defaultValue={String(original.max_sessions ?? "")} disabled={channelUnlimited} required={!channelUnlimited} />
        <Field label="Limite de CPS" name="max_caps" type="number" min={1} max={2147483647}
          defaultValue={String(original.max_caps ?? "")} />
      </>}
      {hasEgress && <>
        <h3>Keep Alive</h3>
        <Select label="Modo de operação" value={probeEnabled ? "options" : "off"} onChange={(value) => setProbeEnabled(value === "options")}
          options={[{ value: "off", label: "Desativado" }, { value: "options", label: "SIP OPTIONS" }]} />
        {probeEnabled && <Field label="Intervalo entre verificações" name="probe_interval" type="number"
          min={1} max={60} required={!legacyLongInterval}
          defaultValue={legacyLongInterval ? "" : String(previousOverride ?? Math.min(sharedInterval, 60))}
          hint={legacyLongInterval ? `Intervalo legado de ${sharedInterval} s. Deixe em branco para preservá-lo ou informe de 1 a 60 s.` :
            "Em segundos. Alterar o intervalo afeta apenas este trunk."} />}
      </>}
      <TrunkUnavailable direction={direction} />
      <div className="inline"><Button onClick={close}>Cancelar</Button>
        <Button type="submit">Revisar alterações</Button></div>
    </form>
    {proposed && <div className="stack">
      <p>Revise os valores antes de criar um novo rascunho para o trunk <strong>{proposed.id}</strong>.</p>
      <dl className="v2-details"><div><dt>Direção</dt><dd>{direction === "bidirectional" ? "Bidirecional" : direction === "inbound" ? "Entrada" : "Saída"}</dd></div><div><dt>Endereço e porta</dt><dd>{proposed.changes.address}:{proposed.changes.port}</dd></div>
        {proposed.approved && <div><dt>{ipLabel} aprovado</dt><dd>{proposed.approved}</dd></div>}
        {proposed.changes.listener && <div><dt>Listener SIP</dt><dd>{proposed.changes.listener}</dd></div>}
        {proposed.sourceGroup !== undefined && <div><dt>Grupo de origens adicional</dt>
          <dd>{proposed.sourceGroup ? `${proposed.sourceGroup.name} · ${proposed.sourceGroup.members.join(", ")}` : "Sem grupo adicional"}</dd></div>}
        {proposed.probe && <div><dt>Keep Alive</dt><dd>{proposed.probe.enabled
          ? `SIP OPTIONS a cada ${proposed.probe.interval ?? sharedInterval} s` : "Desativado"}</dd></div>}
        {hasIngress && <>
          <div><dt>Limite de sessões</dt><dd>{proposed.changes.max_sessions ?? "Sem limite configurado"}</dd></div>
          <div><dt>Limite de CPS</dt><dd>{proposed.changes.max_caps ?? "Sem limite configurado"}</dd></div>
        </>}
      </dl>
      <div className="inline"><Button disabled={busy} onClick={() => setProposed(null)}>Voltar</Button>
        <Button tone="primary" busy={busy} onClick={() => void save()}>{busy ? "Salvando…" : "Criar rascunho"}</Button></div>
    </div>}
  </div>;
}

function TrunkUnavailable({ direction }: { direction: TrunkDirection }) {
  return <details>
    <summary>Opções ainda indisponíveis no editor</summary>
    <dl className="v2-details">
      <div><dt>Registro</dt><dd>O REGISTER de saída já provisionado usa a base local dedicada. O editor de trunk preserva esse provisionamento. A edição protegida de credenciais ainda está indisponível.</dd></div>
      <div><dt>Identificação por usuário</dt><dd>From, To e Request-URI não substituem os controles de origem. A seleção por usuário adicional ainda está indisponível.</dd></div>
      <div><dt>Opções</dt><dd>HOLD, escolha de proxy, origem do pacote, porta de origem, Contact, número da URI, Route, balanceamento, Refer-To e P-Asserted-Identity ainda não têm controle individual neste editor.</dd></div>
      <div><dt>Limites e timeouts</dt><dd>Os temporizadores de fallback, transferência, inatividade e duração de sessão ainda não são configurados por este editor.{direction === "outbound" && " O limite individual de canais está disponível para trunks de ingresso."}</dd></div>
      <div><dt>Rede e NAT</dt><dd>A interface de mídia segue a política da rota. O STUN e os endereços externos por trunk ainda estão indisponíveis. Os endereços anunciados existentes podem ser conferidos em SIP Listeners.</dd></div>
      <div><dt>Transporte</dt><dd>O perfil de mídia da rota preserva RTP e SRTP. RTP sobre TCP, RTCP mux e aceitação irrestrita de transportes ainda não estão disponíveis neste editor.</dd></div>
      <div><dt>Avançado</dt><dd>As regras HMR existentes são preservadas. Controles individuais de User-Agent e From ainda estão indisponíveis.</dd></div>
    </dl>
  </details>;
}
