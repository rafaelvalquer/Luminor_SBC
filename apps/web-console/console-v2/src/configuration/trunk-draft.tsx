import { useEffect, useId, useRef, useState, type FormEvent, type ReactNode } from "react";
import { APIError, request, type Revision } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import { isNapVoipProfile, type Profile } from "../../../src/routing-v2-model";
import { Button, Check, Field, Select } from "../design/controls";
import { CodeEditor, Notice } from "../design/operations";
import { allowedPeerIPv4, record, type ProfileRevision } from "./profile";
import { incompatibleProxyRouteGroup, EgressProxyFields, proxyPoolValue, validateProxyPool, type EgressProxyPool } from "./trunk-egress-proxy";
import { NewRegistrationFields, readNewRegistration, TrunkRegistration, type NewRegistration } from "./trunk-registration";
import { ListenerDraftControl, newListenerValue, readListenerChange, type ListenerChange } from "./trunk-listener-draft";
import { mediaAssignments, TrunkMediaContext, TrunkSourceContext } from "./trunk-resources";
import { applyMediaChange, MediaDraftControl, type MediaChange } from "./trunk-media-draft";
import { logicalTrunks, updateTrunkDirection, type TrunkDirection, type TrunkPair } from "./trunk-pairs";

type Trunk = Profile["trunks"][number];
type Changes = {
  address: string; port: number; max_sessions?: number; max_caps?: number; listener?: string; transport?: Trunk["transport"];
  source_user_match?: SourceMode; ignore_source_port?: boolean;
};
const sections = [
  ["general", "Geral"], ["register", "Registro"], ["source", "Identificação de origem"], ["sip", "Opções SIP"],
  ["limits", "Limites e timeouts"], ["keepalive", "Keep Alive"], ["network", "Rede, listeners e NAT"],
  ["media", "Mídia"], ["transport", "Transporte"], ["advanced", "Avançado"],
] as const;
type Section = typeof sections[number][0];
const sources = [
  { value: "always", label: "Sempre" }, { value: "from", label: "Se usuário presente no header From" },
  { value: "to", label: "Se usuário presente no header To" }, { value: "request_uri", label: "Se usuário presente na Request-URI" },
  { value: "from_or_to", label: "Se usuário presente no header From ou To" },
] as const;
type SourceMode = typeof sources[number]["value"];
function TrunkSection({ name, children }: { name: Section; children: ReactNode }) {
  const label = sections.find(([key]) => key === name)?.[1];
  return <section className="v2-trunk-section stack" aria-labelledby={"nap-" + name}>
    <h3 id={"nap-" + name}>{label}</h3>{children}
  </section>;
}
type HoldChange = Partial<Record<Trunk["direction"], boolean>>;
type UserAgentPolicy = { forward: boolean; received: string; sent: string };
type Probe = { enabled: boolean; interval?: number; reportState?: boolean };
type SourceGroup = { name: string; members: string[]; bindings: Record<string, string> };
type AdmissionChange = { name: string; newLimit?: number };
const newAdmissionValue = "__new";
const mediaLegs = [["inbound", "entrada"], ["outbound", "saída"]] as const;

function MediaInterfaceFields({ names, value, onChange, hasIngress, hasEgress }: {
  names: string[]; value: Record<Trunk["direction"], string>; onChange: (leg: Trunk["direction"], name: string) => void;
  hasIngress: boolean; hasEgress: boolean;
}) {
  return <div className="stack">
    {mediaLegs.filter(([leg]) => leg === "inbound" ? hasIngress : hasEgress).map(([leg, label]) => {
      const current = value[leg];
      const options = [{ value: "", label: "Automática" }, ...names.map((name) => ({ value: name, label: name }))];
      if (current && !names.includes(current)) options.push({ value: current, label: current + " · não observada nos dois relays" });
      return <Select key={leg} label={`Interface RTP de ${label}`} value={current} options={options}
        disabled={!names.length} onChange={(name) => onChange(leg, name)} />;
    })}
    {!names.length && <p className="muted">Para editar, é necessária uma interface nomeada observada nos dois relays.</p>}
  </div>;
}

function userAgentPolicy(trunk?: Trunk): UserAgentPolicy {
  const policy = record(record(trunk).user_agent);
  return {
    forward: policy.forward === true,
    received: typeof policy.received === "string" ? policy.received : "",
    sent: typeof policy.sent === "string" ? policy.sent : "",
  };
}

function UserAgentFields({ label, policy, update }: {
  label: string; policy: UserAgentPolicy; update: (policy: UserAgentPolicy) => void;
}) {
  return <fieldset className="stack">
    <legend>{label}</legend>
    <Check label="Encaminhar User-Agent recebido" checked={policy.forward}
      onChange={(event) => update({ ...policy, forward: event.target.checked })} />
    <Field label="Sobrescrever User-Agent recebido" maxLength={128} value={policy.received}
      onChange={(event) => update({ ...policy, received: event.target.value })} />
    <Field label="Sobrescrever User-Agent enviado" maxLength={128} value={policy.sent}
      onChange={(event) => update({ ...policy, sent: event.target.value })} />
  </fieldset>;
}

function dnsHostname(value: string): boolean {
  const labels = value.split(".");
  return value.length <= 253 && labels.length > 1 && /[a-z]/.test(labels.at(-1) ?? "") &&
    labels.every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label));
}

export function TrunkDraft({ access, revision, trunk, logicalID, pair, registrationID, onSaved, close }: {
  access: Access; revision: ProfileRevision; trunk?: Trunk; logicalID?: string; pair?: TrunkPair; registrationID?: string;
  onSaved: (item: Revision, trunkID: string, registration?: { trunkID: string; input: NewRegistration }) => void;
  close: () => void;
}) {
  const form = useId();
  const original = record(trunk);
  const mediaReader = useRef<((data: FormData) => MediaChange | undefined) | undefined>(undefined);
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
  const sharedSource = !!originalGroup && revision.profile.trunks.some((item) =>
    !editedIDs.has(item.id) && record(item).source_group === originalGroup);
  const canEditGroup = hasIngress && !sharedSource && namedListeners.length > 0 &&
    (transport !== "tls" || original.reuse_tls_flow === true);
  const allowPublic = namedListeners.length > 0 && revision.profile.allow_public_sip_peers === true;
  const ipLabel = allowPublic ? "IPv4" : "IPv4 privado";
  const [address, setAddress] = useState(originalAddress);
  const [approved, setApproved] = useState(String(record(revision.profile.resolved_endpoints)[originalAddress] ?? ""));
  const [listener, setListener] = useState(String(original.listener ?? ""));
  const [listenerEdit, setListenerEdit] = useState(false);
  const originalListenerFields = record(record(revision.profile.sip_listeners)[String(original.listener ?? "")]);
  const [listenerBind, setListenerBind] = useState(String(originalListenerFields.bind ?? ""));
  const [listenerAnnounce, setListenerAnnounce] = useState(typeof originalListenerFields.advertised_ip === "string");
  const [sourceMatch, setSourceMatch] = useState<SourceMode>(sources.find(({ value }) =>
    value === original.source_user_match)?.value ?? "always");
  const [group, setGroup] = useState(originalGroup);
  const admissionGroups = record(revision.profile.ip_groups);
  const oldIngress = pair?.ingress ?? (trunk?.direction === "inbound" ? trunk.id : undefined);
  const originalIngress = record(revision.profile.trunks.find(({ id }) => id === oldIngress));
  const originalAdditionalListener = typeof originalIngress.additional_ingress_listener === "string"
    ? originalIngress.additional_ingress_listener : "";
  const [acceptAdditionalIngress, setAcceptAdditionalIngress] = useState(!!originalAdditionalListener);
  const [additionalListener, setAdditionalListener] = useState(originalAdditionalListener);
  const additionalTransport = transport === "udp" ? "tcp" : transport === "tcp" ? "udp" : undefined;
  const additionalListeners = additionalTransport
    ? namedListeners.filter(([, item]) => record(item).transport === additionalTransport) : [];
  const compatibleAdditionalListener = additionalListeners.some(([name]) => name === additionalListener)
    ? additionalListener : "";
  const selectedAdditionalListener = hasIngress && acceptAdditionalIngress ? compatibleAdditionalListener : "";
  const hasUDPIngress = hasIngress && (transport === "udp" || (transport === "tcp" && !!selectedAdditionalListener));
  const [ignorePort, setIgnorePort] = useState(originalIngress.ignore_source_port === true);
  const [sendToSource, setSendToSource] = useState(originalIngress.route_requests_to_source === true);
  const [forceIngressProxy, setForceIngressProxy] = useState(originalIngress.force_ingress_proxy === true);
  const originalHoldIn = originalIngress.hold_forwarding !== false;
  const originalTrustPAI = originalIngress.trust_asserted_identity === true;
  const originalUseRequestUri = originalIngress.called_number_source !== "to";
  const [useRequestUri, setUseRequestUri] = useState(originalUseRequestUri);
  const originalCallerID = record(originalIngress.caller_id);
  const originalCallerNumbers = Array.isArray(originalCallerID.allowed) ? originalCallerID.allowed.join("\n") : "";
  const canTrustPAI = transport === "tls" || Object.keys(record(originalIngress.digest)).length > 0;
  const [trustPAI, setTrustPAI] = useState(originalTrustPAI);
  const [callerNumbers, setCallerNumbers] = useState(originalCallerNumbers);
  const originalEgress = record(revision.profile.trunks.find(({ id }) => id === oldEgress));
  const originalMediaInterface = {
    inbound: typeof originalIngress.media_interface === "string" ? originalIngress.media_interface : "",
    outbound: typeof originalEgress.media_interface === "string" ? originalEgress.media_interface : "",
  };
  const [mediaInterface, setMediaInterface] = useState(originalMediaInterface);
  const originalVoipIn = typeof originalIngress.voip_profile === "string" ? originalIngress.voip_profile : "";
  const originalVoipOut = typeof originalEgress.voip_profile === "string" ? originalEgress.voip_profile : "";
  const [voipIn, setVoipIn] = useState(originalVoipIn || (!oldIngress ? originalVoipOut : ""));
  const [voipOut, setVoipOut] = useState(originalVoipOut || (!oldEgress ? originalVoipIn : ""));
  const voipProfiles = Object.entries(revision.profile.media_profiles ?? {}).filter(([, item]) => isNapVoipProfile(item));
  const voipOptions = [{ value: "", label: "Usar a política da rota" },
    ...voipProfiles.map(([key, item]) => ({ value: key, label: key + " · " + item.allowed_codecs?.join(", ") }))];
  const originalHoldOut = originalEgress.hold_forwarding !== false;
  const originalRtcpMux = originalEgress.rtcp_mux === true;
  const originalProxyRoute = originalEgress.include_proxy_route === true;
  const canIncludeProxyRoute = hasEgress && transport !== "tls";
  const allProxyPools = record(revision.profile.egress_proxy_pools);
  const originalPool = oldEgress && Object.hasOwn(allProxyPools, oldEgress) ? allProxyPools[oldEgress] : undefined;
  const [proxyPool, setProxyPool] = useState(() => proxyPoolValue(originalPool));
  const proxyRouteGroup = incompatibleProxyRouteGroup(revision.profile, oldEgress);
  const originalEgressFrom = typeof originalEgress.egress_from === "string" ? originalEgress.egress_from : "";
  const [holdIn, setHoldIn] = useState(originalHoldIn);
  const [holdOut, setHoldOut] = useState(originalHoldOut);
  const [rtcpMux, setRtcpMux] = useState(originalRtcpMux);
  const [includeProxyRoute, setIncludeProxyRoute] = useState(originalProxyRoute);
  const originalAgent = {
    inbound: userAgentPolicy(revision.profile.trunks.find(({ id }) => id === oldIngress)),
    outbound: userAgentPolicy(revision.profile.trunks.find(({ id }) => id === oldEgress)),
  };
  const [userAgent, setUserAgent] = useState(originalAgent);
  const [egressFrom, setEgressFrom] = useState(originalEgressFrom);
  const previousAdmission = Object.entries(admissionGroups).find(([, entry]) => {
    const members = record(entry).members;
    return Array.isArray(members) && members.includes(oldIngress);
  })?.[0] ?? "";
  const [admission, setAdmission] = useState(previousAdmission);
  const [membersText, setMembersText] = useState(() => {
    const existing = groups[originalGroup];
    return Array.isArray(existing) ? existing.join("\n") : "";
  });
  const probes = record(revision.profile.trunk_probes);
  const canProbe = hasEgress || transport !== "tls";
  const oldProbeTarget = oldEgress ?? oldIngress;
  const previouslyProbed = Array.isArray(probes.trunks)
    ? probes.trunks.filter((value): value is string => typeof value === "string") : [];
  const wasProbed = previouslyProbed.includes(oldProbeTarget ?? "");
  const individualIntervals = record(probes.intervals);
  const previousOverride = individualIntervals[oldProbeTarget ?? ""];
  const sharedInterval = typeof probes.interval === "number" ? probes.interval : 30;
  const legacyLongInterval = wasProbed && previousOverride === undefined && sharedInterval > 60;
  const [probeEnabled, setProbeEnabled] = useState(wasProbed);
  const [reportProbes, setReportProbes] = useState(probes.report_state === true || !previouslyProbed.length);
  const [channelUnlimited, setChannelUnlimited] = useState(original.max_sessions === undefined);
  const [proposed, setProposed] = useState<{
    id: string; changes: Changes; approved?: string; sourceGroup?: SourceGroup | null; probe?: Probe; listenerChange?: ListenerChange; mediaChange?: MediaChange;
    hold: HoldChange; rtcpMux?: boolean; egressFrom?: string; registration?: NewRegistration;
    admissionChange?: AdmissionChange;
    userAgent: Partial<Record<Trunk["direction"], UserAgentPolicy>>;
    assertedIdentity?: { enabled: boolean; allowed?: string[] }; fallbackTimeout?: number | null;
    maxSessionDuration?: number | null; sipIdleTimeout?: number | null;
    calledNumberSource?: "request_uri" | "to";
    additionalIngressListener?: string | null;
    routeRequestsToSource?: boolean;
    ingressProxy?: string | null;
    includeProxyRoute?: boolean;
    proxyPool?: EgressProxyPool | null;
    voipProfiles: Partial<Record<Trunk["direction"], string>>;
    mediaInterfaces: Partial<Record<Trunk["direction"], string>>;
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
    if (hasIngress && acceptAdditionalIngress && !selectedAdditionalListener) {
      setError("Selecione um listener SIP adicional com o transporte oposto ou desative a entrada adicional.");
      return;
    }
    let listenerChange: ListenerChange | undefined;
    let selectedListener = listener;
    if (namedListeners.length > 0) {
      if (listener === newListenerValue || listenerEdit) {
        try {
          listenerChange = readListenerChange(data, transport, record(revision.profile.sip_listeners),
            listenerEdit ? listener : undefined);
          selectedListener = listenerChange.name;
          if (listenerEdit && originalListenerFields.bind === revision.profile.listener && listenerChange.bind !== revision.profile.listener &&
              !namedListeners.some(([name, item]) => name !== listener && record(item).bind === revision.profile.listener)) {
            throw new Error("O listener primário precisa manter o endereço de bind do perfil.");
          }
        } catch (failure) {
          setError(failure instanceof Error ? failure.message : errorMessage(failure));
          return;
        }
      }
      if (!listenerChange && !allowedListeners.some(([name]) => name === listener)) {
        setError("Selecione o listener SIP do trunk.");
        return;
      }
      changes.listener = selectedListener;
    }
    if (hasIngress && (sourceMatch !== "always" || original.source_user_match !== undefined)) {
      changes.source_user_match = sourceMatch;
    }
    if (hasUDPIngress && (ignorePort || originalIngress.ignore_source_port !== undefined)) {
      changes.ignore_source_port = ignorePort;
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
    let ingressProxy: string | null | undefined;
    if (hasIngress && forceIngressProxy) {
      const members = sourceGroup === undefined ? groups[originalGroup] : sourceGroup?.members;
      const proxy = Array.isArray(members) && members.length === 1 && typeof members[0] === "string" ? members[0] : "";
      const isHostname = dnsHostname(proxy);
      const proxyIP = isHostname
        ? sourceGroup?.bindings[proxy] ?? record(revision.profile.resolved_endpoints)[proxy]
        : proxy.replace(/\/32$/, "");
      if (typeof proxyIP !== "string" || !allowedPeerIPv4(proxyIP, allowPublic) || proxyIP === (approvedIP ?? endpoint)) {
        setError("Configure exatamente um proxy no grupo de origens. Use IPv4, /32 ou FQDN com IPv4 aprovado, diferente do endereço direto.");
        return;
      }
      ingressProxy = isHostname ? proxy + " · " + proxyIP : proxy;
    } else if (originalIngress.force_ingress_proxy !== undefined) {
      ingressProxy = null;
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
    if (canProbe && probeEnabled && (interval === undefined ? !legacyLongInterval
      : !Number.isInteger(interval) || interval < 1 || interval > 60)) {
      setError("Informe um intervalo de 1 a 60 segundos para SIP OPTIONS.");
      return;
    }
    const changedInterval = probeEnabled && interval !== undefined && interval !== (previousOverride ?? sharedInterval);
    const changedReport = canProbe && probeEnabled && reportProbes !== (probes.report_state === true);
    const probe = canProbe && (probeEnabled !== wasProbed || changedInterval || changedReport)
      ? { enabled: probeEnabled, interval: changedInterval ? interval : undefined,
        reportState: changedReport ? reportProbes : undefined } : undefined;
    let admissionChange: AdmissionChange | undefined;
    if (hasIngress && admission !== previousAdmission) {
      const previousMembers = record(admissionGroups[previousAdmission]).members;
      if (previousAdmission && Array.isArray(previousMembers) && previousMembers.length === 1) {
        setError("O trunk é o único membro do grupo de admissão atual. Troque o grupo em uma revisão que preserve a política compartilhada.");
        return;
      }
      if (admission === newAdmissionValue) {
        const name = String(data.get("admission_group_name") ?? "").trim();
        const newLimit = Number(data.get("admission_group_limit"));
        if (!/^[a-z][a-z0-9_-]{0,31}$/.test(name) || Object.hasOwn(admissionGroups, name)) {
          setError("Informe um nome único para o grupo de admissão, com até 32 caracteres minúsculos.");
          return;
        }
        if (!Number.isInteger(newLimit) || newLimit < 1 || newLimit > 2147483647) {
          setError("Informe um limite inteiro entre 1 e 2147483647 para o grupo de admissão.");
          return;
        }
        admissionChange = { name, newLimit };
      } else {
        admissionChange = { name: admission };
      }
    }
    let mediaChange: MediaChange | undefined;
    let registration: NewRegistration | undefined;
    try {
      mediaChange = mediaReader.current?.(data);
      if (hasEgress && transport === "udp" && !registrationID) registration = readNewRegistration(data);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : errorMessage(failure));
      return;
    }
    const hold: HoldChange = {};
    if (hasIngress && holdIn !== originalHoldIn) hold.inbound = holdIn;
    if (hasEgress && holdOut !== originalHoldOut) hold.outbound = holdOut;
    const nextFrom = egressFrom.trim();
    if (hasEgress && nextFrom && !/^sips?:[A-Za-z0-9_.+-]{1,64}@[a-z0-9.-]+(?::\d{1,5})?$/.test(nextFrom)) {
      setError("Informe uma URI SIP ou SIPS de identidade, como sip:551140001234@operadora.example.");
      return;
    }
    const agentChanges: Partial<Record<Trunk["direction"], UserAgentPolicy>> = {};
    const currentLegs: Trunk["direction"][] = direction === "bidirectional" ? ["inbound", "outbound"] : [direction];
    for (const leg of currentLegs) {
      const { forward, received, sent } = userAgent[leg];
      if ([received, sent].some((value) => value && (value.trim() !== value || !/^[ -~]{1,128}$/.test(value)))) {
        setError("Informe um User-Agent de até 128 caracteres ASCII imprimíveis, sem espaços nas extremidades.");
        return;
      }
      const previous = originalAgent[leg];
      if (forward !== previous.forward || received !== previous.received || sent !== previous.sent) {
        agentChanges[leg] = { forward, received, sent };
      }
    }
    let assertedIdentity: { enabled: boolean; allowed?: string[] } | undefined;
    if (hasIngress && trustPAI) {
      const allowed = callerNumbers.split(/\r?\n/).map((row) => row.trim()).filter(Boolean);
      if (!canTrustPAI || !allowed.length || allowed.length > 64 || new Set(allowed).size !== allowed.length ||
          allowed.some((number) => !/^\+?[0-9]{1,15}$/.test(number)) ||
          (typeof originalCallerID.replacement === "string" && !allowed.includes(originalCallerID.replacement))) {
        setError("Para usar P-Asserted-Identity, confira a autenticação e informe os números de origem autorizados, um por linha.");
        return;
      }
      if (!originalTrustPAI || allowed.join("\n") !== originalCallerNumbers) assertedIdentity = { enabled: true, allowed };
    } else if (hasIngress && originalTrustPAI) {
      assertedIdentity = { enabled: false };
    }
    let fallbackTimeout: number | null | undefined;
    let maxSessionDuration: number | null | undefined;
    let sipIdleTimeout: number | null | undefined;
    if (hasIngress) {
      const rawTimeout = String(data.get("fallback_timeout_ms") ?? "");
      if (rawTimeout) {
        const milliseconds = Number(rawTimeout);
        if (!Number.isInteger(milliseconds) || milliseconds < 1000 || milliseconds > 120000 || milliseconds % 1000 !== 0) {
          setError("Informe o timeout de fallback entre 1.000 e 120.000 ms, em segundos inteiros.");
          return;
        }
        if (milliseconds !== originalIngress.fallback_timeout_ms) fallbackTimeout = milliseconds;
      } else if (originalIngress.fallback_timeout_ms !== undefined) {
        fallbackTimeout = null;
      }
      const rawDuration = String(data.get("max_session_duration_seconds") ?? "");
      if (rawDuration) {
        const seconds = Number(rawDuration);
        if (!Number.isInteger(seconds) || seconds < 1 || seconds > 43200) {
          setError("Informe a duração máxima entre 1 e 43.200 segundos inteiros.");
          return;
        }
        if (seconds !== originalIngress.max_session_duration_seconds) maxSessionDuration = seconds;
      } else if (originalIngress.max_session_duration_seconds !== undefined) {
        maxSessionDuration = null;
      }
      const rawIdle = String(data.get("sip_idle_timeout_seconds") ?? "");
      if (rawIdle) {
        const seconds = Number(rawIdle);
        if (!Number.isInteger(seconds) || seconds < 1 || seconds > 43200) {
          setError("Informe a inatividade SIP entre 1 e 43.200 segundos inteiros.");
          return;
        }
        if (seconds !== originalIngress.sip_idle_timeout_seconds) sipIdleTimeout = seconds;
      } else if (originalIngress.sip_idle_timeout_seconds !== undefined) {
        sipIdleTimeout = null;
      }
    }
    const nextProxyRoute = canIncludeProxyRoute && includeProxyRoute;
    let proposedProxyPool: EgressProxyPool | null | undefined;
    if (proxyPool.enabled) {
      if (proxyRouteGroup) {
        setError("Desative o pool de proxies para usar esta NAP no grupo ativo " + proxyRouteGroup + ".");
        return;
      }
      if (!canIncludeProxyRoute) {
        setError("Desative o pool de proxies antes de usar TLS ou retirar a perna de saída.");
        return;
      }
      const local = new Set<unknown>([revision.profile.listener, revision.profile.advertised_ip]);
      for (const [key, item] of namedListeners) {
        if (key !== listenerChange?.name) {
          const configured = record(item);
          local.add(configured.bind);
          local.add(configured.advertised_ip);
        }
      }
      if (listenerChange) {
        local.add(listenerChange.bind);
        local.add(listenerChange.advertised_ip);
      }
      const otherCount = Object.entries(allProxyPools).reduce((count, [key, item]) => {
        const entries = record(item).endpoints;
        return count + (key !== oldEgress && Array.isArray(entries) ? entries.length : 0);
      }, 0);
      try {
        const config = validateProxyPool(proxyPool, allowPublic, approvedIP ?? endpoint, local, otherCount);
        if (JSON.stringify(proxyPool) !== JSON.stringify(proxyPoolValue(originalPool))) proposedProxyPool = config;
      } catch (failure) {
        setError(failure instanceof Error ? failure.message : "Revise a configuração do pool de proxies.");
        return;
      }
    } else if (originalPool !== undefined) {
      proposedProxyPool = null;
    }
    const mediaInterfaces: Partial<Record<Trunk["direction"], string>> = {};
    for (const [leg] of mediaLegs) {
      if (leg === "inbound" ? !hasIngress : !hasEgress) continue;
      const previous = pair || direction === "bidirectional" ? originalMediaInterface[leg] : trunk?.media_interface ?? "";
      if (mediaInterface[leg] !== previous) mediaInterfaces[leg] = mediaInterface[leg];
    }
    setError("");
    setProposed({ id, changes, approved: approvedIP, sourceGroup, probe, listenerChange, mediaChange, hold, registration,
      includeProxyRoute: hasEgress && nextProxyRoute !== originalProxyRoute ? nextProxyRoute : undefined,
      proxyPool: proposedProxyPool,
      voipProfiles: { ...(hasIngress && voipIn !== originalVoipIn ? { inbound: voipIn } : {}),
        ...(hasEgress && voipOut !== originalVoipOut ? { outbound: voipOut } : {}) },
      assertedIdentity, fallbackTimeout, maxSessionDuration, sipIdleTimeout, ingressProxy, admissionChange, mediaInterfaces,
      additionalIngressListener: selectedAdditionalListener || (originalAdditionalListener ? null : undefined),
      routeRequestsToSource: hasUDPIngress && sendToSource ? true :
        originalIngress.route_requests_to_source !== undefined ? false : undefined,
      calledNumberSource: hasIngress && useRequestUri !== originalUseRequestUri
        ? (useRequestUri ? "request_uri" : "to") : undefined,
      userAgent: agentChanges,
      egressFrom: hasEgress && nextFrom !== originalEgressFrom ? nextFrom : undefined,
      rtcpMux: hasEgress && rtcpMux !== originalRtcpMux ? rtcpMux : undefined });
  }

  async function save() {
    if (!proposed || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    const { id, changes, approved: approvedIP, sourceGroup, probe, listenerChange, mediaChange, hold,
      rtcpMux: proposedRtcpMux, egressFrom: proposedEgressFrom, registration, userAgent: agentChanges,
      assertedIdentity, fallbackTimeout, maxSessionDuration, sipIdleTimeout, calledNumberSource, additionalIngressListener,
      routeRequestsToSource, ingressProxy, includeProxyRoute: proposedProxyRoute, voipProfiles: proposedVoip, admissionChange, mediaInterfaces } = proposed;
    const apply = (item: Trunk): Trunk => {
      const holdForwarding = hold[item.direction];
      const updated = { ...record(item), ...item, ...changes,
        ...(item.direction === "outbound" && proposedRtcpMux !== undefined ? { rtcp_mux: proposedRtcpMux } : {}),
        ...(holdForwarding !== undefined ? { hold_forwarding: holdForwarding } : {}) };
      const agent = agentChanges[item.direction];
      if (agent) {
        const trunkFields = updated as Record<string, unknown>;
        if (agent.forward || agent.received || agent.sent) {
          trunkFields.user_agent = {
            ...(agent.forward ? { forward: true } : {}),
            ...(agent.received ? { received: agent.received } : {}),
            ...(agent.sent ? { sent: agent.sent } : {}),
          };
        } else {
          delete trunkFields.user_agent;
        }
      }
      const voipProfile = proposedVoip[item.direction];
      if (voipProfile) updated.voip_profile = voipProfile;
      else if (voipProfile === "") delete updated.voip_profile;
      const mediaName = mediaInterfaces[item.direction];
      if (mediaName) updated.media_interface = mediaName;
      else if (mediaName === "") delete updated.media_interface;
      if (pair || direction === "bidirectional") updated.transport = transport;
      if (item.direction === "outbound") {
        if (proposedProxyRoute !== undefined) {
          const trunkFields = updated as Record<string, unknown>;
          if (proposedProxyRoute) trunkFields.include_proxy_route = true;
          else delete trunkFields.include_proxy_route;
        }
        if (proposedEgressFrom !== undefined) {
          if (proposedEgressFrom) (updated as Record<string, unknown>).egress_from = proposedEgressFrom;
          else delete (updated as Record<string, unknown>).egress_from;
        }
        for (const key of ["max_sessions", "max_caps", "source_group", "reuse_tls_flow", "digest", "caller_id",
          "source_user_match", "ignore_source_port", "trust_asserted_identity", "called_number_source",
          "fallback_timeout_ms", "max_session_duration_seconds", "sip_idle_timeout_seconds", "additional_ingress_listener", "route_requests_to_source",
          "force_ingress_proxy"]) {
          delete (updated as Record<string, unknown>)[key];
        }
      } else {
        if (ingressProxy !== undefined) {
          const trunkFields = updated as Record<string, unknown>;
          if (ingressProxy) trunkFields.force_ingress_proxy = true;
          else delete trunkFields.force_ingress_proxy;
        }
        if (routeRequestsToSource !== undefined) {
          const trunkFields = updated as Record<string, unknown>;
          if (routeRequestsToSource) trunkFields.route_requests_to_source = true;
          else delete trunkFields.route_requests_to_source;
        }
        if (additionalIngressListener === null) delete (updated as Record<string, unknown>).additional_ingress_listener;
        else if (additionalIngressListener) (updated as Record<string, unknown>).additional_ingress_listener = additionalIngressListener;
        if (calledNumberSource === "request_uri") delete (updated as Record<string, unknown>).called_number_source;
        else if (calledNumberSource === "to") (updated as Record<string, unknown>).called_number_source = calledNumberSource;
        if (fallbackTimeout === null) delete (updated as Record<string, unknown>).fallback_timeout_ms;
        else if (fallbackTimeout !== undefined) (updated as Record<string, unknown>).fallback_timeout_ms = fallbackTimeout;
        if (maxSessionDuration === null) delete (updated as Record<string, unknown>).max_session_duration_seconds;
        else if (maxSessionDuration !== undefined) (updated as Record<string, unknown>).max_session_duration_seconds = maxSessionDuration;
        if (sipIdleTimeout === null) delete (updated as Record<string, unknown>).sip_idle_timeout_seconds;
        else if (sipIdleTimeout !== undefined) (updated as Record<string, unknown>).sip_idle_timeout_seconds = sipIdleTimeout;
        if (assertedIdentity) {
          const trunkFields = updated as Record<string, unknown>;
          if (assertedIdentity.enabled) {
            trunkFields.trust_asserted_identity = true;
            trunkFields.caller_id = { ...originalCallerID, allowed: assertedIdentity.allowed };
          } else {
            delete trunkFields.trust_asserted_identity;
          }
        }
        delete (updated as Record<string, unknown>).rtcp_mux;
        delete (updated as Record<string, unknown>).egress_from;
        delete (updated as Record<string, unknown>).include_proxy_route;
        if (sourceGroup !== undefined) {
          if (sourceGroup) (updated as Record<string, unknown>).source_group = sourceGroup.name;
          else delete (updated as Record<string, unknown>).source_group;
        }
        if (changes.max_sessions === undefined) delete updated.max_sessions;
        if (changes.max_caps === undefined) delete updated.max_caps;
        if (!hasUDPIngress) delete (updated as Record<string, unknown>).ignore_source_port;
      }
      return updated;
    };
    const { trunks, pairs, selected, retained } = updateTrunkDirection(revision.profile, id, direction, apply, trunk, pair);
    const { resolved_endpoints, network_groups, trunk_probes, trunk_pairs: _pairs, egress_proxy_pools, ...otherProfile } = revision.profile;
    let updatedProbes = trunk_probes;
    const egress = hasEgress ? selected?.egress ?? retained : undefined;
    const ingress = hasIngress ? selected?.ingress ?? retained : undefined;
    let updatedProxyPools = egress_proxy_pools;
    if (proposed.proxyPool !== undefined || (originalPool !== undefined && egress !== oldEgress)) {
      const pools = { ...allProxyPools };
      if (oldEgress) delete pools[oldEgress];
      if (egress && proposed.proxyPool !== null) pools[egress] = proposed.proxyPool ?? originalPool;
      updatedProxyPools = Object.keys(pools).length ? pools : undefined;
    }
    const probeTarget = egress ?? ingress;
    const movedProbe = wasProbed && probeTarget !== oldProbeTarget;
    if (probe || movedProbe) {
      const members = previouslyProbed.filter((entry) => entry !== oldProbeTarget && entry !== probeTarget);
      const intervals = { ...individualIntervals };
      if (oldProbeTarget) delete intervals[oldProbeTarget];
      if (probeTarget && (probe?.enabled ?? wasProbed)) {
        members.push(probeTarget);
        const configured = probe?.interval ?? previousOverride;
        if (typeof configured === "number") intervals[probeTarget] = configured;
      }
      const { intervals: _previous, ...settings } = probes;
      updatedProbes = members.length ? { ...settings, trunks: members, interval: sharedInterval,
        ...(Object.keys(intervals).length ? { intervals } : {}),
        ...(probe?.reportState !== undefined ? { report_state: probe.reportState } : {}) } : undefined;
    }
    const updatedAdmission = { ...admissionGroups };
    if (admissionChange && ingress) {
      if (previousAdmission) {
        const previous = record(admissionGroups[previousAdmission]);
        if (Array.isArray(previous.members)) {
          updatedAdmission[previousAdmission] = { ...previous, members: previous.members.filter((id) => id !== oldIngress) };
        }
      }
      const { name, newLimit } = admissionChange;
      if (newLimit !== undefined) {
        updatedAdmission[name] = { members: [ingress], max_sessions: newLimit };
      } else if (name) {
        const next = record(admissionGroups[name]);
        if (Array.isArray(next.members)) updatedAdmission[name] = { ...next, members: [...next.members, ingress] };
      }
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
    const listenerSettings = listenerChange ? (() => {
      const { name: listenerName, ...value } = listenerChange;
      return { sip_listeners: { ...record(revision.profile.sip_listeners), [listenerName]: value } };
    })() : {};
    const profile = applyMediaChange({ ...otherProfile, ...listenerSettings, ...(admissionChange && ingress ? { ip_groups: updatedAdmission } : {}), trunks, ...(Object.keys(updatedGroups).length ? { network_groups: updatedGroups } : {}),
      ...(Object.keys(bindings).length ? { resolved_endpoints: bindings } : {}),
      ...(updatedProbes !== undefined ? { trunk_probes: updatedProbes } : {}),
      ...(updatedProxyPools !== undefined ? { egress_proxy_pools: updatedProxyPools } : {}),
      ...(Object.keys(pairs).length ? { trunk_pairs: pairs } : {}) }, mediaChange);
    try {
      const saved = await request<Revision>("/config/drafts", { token: access.token, method: "POST", signal: controller.signal,
        body: { description: `Trunk ${id} a partir da revisão #${revision.id}`, profile },
        validationDetails: true });
      if (!controller.signal.aborted) onSaved(saved, id, egress && registration ? { trunkID: egress, input: registration } : undefined);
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

  const relatedMedia = mediaAssignments(revision.profile).filter(({ inbound, outbound }) =>
    editedIDs.has(inbound) || editedIDs.has(outbound));
  const outboundOptions = <>
    <Check label="Encaminhar HOLD iniciado pela perna de saída" checked={holdOut}
      onChange={(event) => setHoldOut(event.target.checked)} />
    <p className="muted">O bloqueio de HOLD exige suporte no OpenSIPS. Todos os membros de um grupo de saída usam a mesma política.</p>
    <Check label="Solicitar RTCP mux na saída" checked={rtcpMux}
      onChange={(event) => setRtcpMux(event.target.checked)} />
    <p className="muted">Na saída, RTP e RTCP compartilham a mesma porta se o destino aceitar a oferta.</p>
  </>;
  return <div className="stack v2-trunk-editor">
    {error && <Notice tone="danger">{error}</Notice>}
    <form id={form} onSubmit={prepare} />
    <div className="stack" hidden={!!proposed}>
      <TrunkSection name="general">
      <div className="v2-trunk-grid">
      <Field label="Nome" hint={trunk ? "Identificador usado pelas rotas, grupos e políticas SIP." : "Use um identificador único em minúsculas."}
        value={name} form={form} maxLength={32} required readOnly={!!trunk} onChange={(event) => setName(event.target.value)} />
      <Select label="Direção" value={direction} onChange={setDirection}
        options={[
          ...(!trunk || (!pair && trunk.direction === "inbound") ? [{ value: "inbound" as const, label: "Entrada" }] : []),
          ...(!trunk || (!pair && trunk.direction === "outbound") ? [{ value: "outbound" as const, label: "Saída" }] : []),
          ...(transport === "tls" ? [] : [{ value: "bidirectional" as const, label: "Bidirecional" }]),
        ]} />
      {trunk && <p className="muted">A perna existente permanece com o mesmo nome e direção. Ao tornar o trunk bidirecional, o editor acrescenta a outra perna.</p>}
      {direction === "bidirectional" && <p className="muted">Recebe e envia chamadas pelo mesmo ponto SIP. As rotas de entrada e saída são configuradas separadamente.</p>}
      {transport === "tls" && <p className="muted">Para TLS, configure trunks separados para cada direção.</p>}
      {pair && <p className="muted">Referências nas rotas · Entrada {pair.ingress} · Saída {pair.egress}.</p>}
      <Field label="Domínio" form={form} name="address" hint={transport === "tls" ? ipLabel : `${ipLabel} ou FQDN. O FQDN exige um IPv4 aprovado.`}
        value={address} maxLength={transport === "tls" ? 15 : 253} onChange={(event) => {
          const next = event.target.value;
          setAddress(next);
          setApproved(String(record(revision.profile.resolved_endpoints)[next.trim()] ?? ""));
        }} required />
      {transport !== "tls" && dnsHostname(address.trim()) &&
        <Field label={`${ipLabel} aprovado`} name="approved_ip" form={form} value={approved} maxLength={15}
          onChange={(event) => setApproved(event.target.value)} required />}
      <Field label={hasEgress ? "Porta do domínio" : "Porta de origem"} name="port" form={form}
        type="number" min={1024} max={65535} defaultValue={String(original.port ?? 5060)} required
        hint={hasUDPIngress
          ? (hasEgress ? "Identifica a origem UDP e define o destino das chamadas de saída." : "Porta de origem usada para identificar o ingresso UDP.")
          : hasEgress ? "Porta de destino para a saída. O ingresso TCP ou TLS usa IP, transporte e listener."
          : "O ingresso usa IP, transporte e listener. A porta de origem TCP ou TLS pode ser efêmera."} />
      </div>
      </TrunkSection>
      {hasEgress && <TrunkSection name="register">
        {transport === "udp" ? (registrationID
          ? <TrunkRegistration key={registrationID} trunkID={registrationID} access={access} canEdit />
          : <NewRegistrationFields form={form} />)
          : <p>O registro SIP está disponível para sinalização UDP.</p>}
      </TrunkSection>}
      <TrunkSection name="source">
        {hasIngress ? <>
          <Select label="Aceitar este SIP Trunk como origem" value={sourceMatch} options={sources} onChange={setSourceMatch} />
          <p className="muted">A opção verifica se o usuário da URI selecionada existe no INVITE inicial. A regra é avaliada após os controles de origem e autenticação. As ACLs continuam obrigatórias.</p>
          <TrunkSourceContext profile={revision.profile} trunk={trunk} editedIDs={editedIDs} />
          <Select label="Grupo de admissão IP" value={admission} onChange={setAdmission}
            options={[{ value: "", label: "Sem grupo de admissão" }, ...Object.entries(admissionGroups).map(([value, item]) => ({
              value, label: value + " · " + String(record(item).max_sessions) + " sessões compartilhadas",
            })), { value: newAdmissionValue, label: "Criar grupo de admissão" }]} />
          {admission === newAdmissionValue && <div className="v2-trunk-grid">
            <Field label="Nome do novo grupo de admissão" name="admission_group_name" form={form} maxLength={32} required />
            <Field label="Limite de sessões do grupo" name="admission_group_limit" form={form} type="number"
              min={1} max={2147483647} step={1} required />
          </div>}
          {canEditGroup && <>
            <Field label="Grupo de origens adicional" value={group} maxLength={32} onChange={(event) => setGroup(event.target.value)} />
            <CodeEditor label="Origens do grupo (IPv4, CIDR ou FQDN=IPv4, uma por linha)" value={membersText} onChange={setMembersText} />
          </>}
          {sharedSource && <p className="muted">O grupo de origens é compartilhado. As entradas atuais são preservadas.</p>}
        </> : <p>A autorização da origem é configurada na perna de entrada.</p>}
      </TrunkSection>
      {hasIngress && <TrunkSection name="sip">
        <Check label="Forçar chamadas de entrada pelo proxy configurado" checked={forceIngressProxy}
          disabled={!canEditGroup && !originalGroup && !forceIngressProxy}
          aria-describedby={form + "-ingress-proxy"} onChange={(event) => setForceIngressProxy(event.target.checked)} />
        <p id={form + "-ingress-proxy"} className="muted">A opção restringe a origem ao proxy do grupo em Identificação de origem.
          Informe um único IPv4, /32 ou FQDN com IPv4 aprovado, diferente do endereço direto. ACL, Digest e os requisitos de TLS continuam aplicáveis.
          {!canEditGroup && !originalGroup && " A revisão precisa de um listener nomeado compatível com grupos de origem."}</p>
        <Check label="Usar P-Asserted-Identity como número de origem" checked={trustPAI}
          disabled={!canTrustPAI && !trustPAI} onChange={(event) => setTrustPAI(event.target.checked)} />
        {canTrustPAI
          ? <p className="muted">Ative somente para um peer autorizado a afirmar identidades. From e o número afirmado precisam estar na lista.</p>
          : <p className="muted">A opção requer autenticação Digest de entrada ou TLS mútuo.</p>}
        {trustPAI && <CodeEditor label="Números de origem autorizados, um por linha" value={callerNumbers} onChange={setCallerNumbers} />}
        {hasUDPIngress && <Check label="Ignorar porta de origem" checked={ignorePort}
          onChange={(event) => setIgnorePort(event.target.checked)} />}
        {hasUDPIngress &&
          <p className="muted">A opção vale para o ingresso UDP. Os controles por IP, transporte e listener continuam ativos.</p>}
        {hasUDPIngress && <>
          <Check label="Enviar requisições ao IP e porta de origem" checked={sendToSource}
            aria-describedby={form + "-route-to-source"} onChange={(event) => setSendToSource(event.target.checked)} />
          <p id={form + "-route-to-source"} className="muted">Em diálogos UDP diretos, usa o IP e a porta de origem como próximo salto.
            Se houver Record-Route, a rota registrada tem precedência. A Request-URI é preservada.</p>
        </>}
        {hasIngress && <Check label="Encaminhar HOLD iniciado pela perna de entrada" checked={holdIn}
          onChange={(event) => setHoldIn(event.target.checked)} />}
        <p className="muted">Ao desmarcar, o SBC recusa pedidos de HOLD iniciados nessa perna durante a chamada.
          O bloqueio exige um runtime OpenSIPS com suporte à política por perna.</p>
        <Check label="Utilizar número chamado da Request-URI" checked={useRequestUri} aria-describedby={form + "-called-number"}
          onChange={(event) => setUseRequestUri(event.target.checked)} />
        <p className="muted" id={form + "-called-number"}>Ao desmarcar, o roteamento usa a parte de usuário do cabeçalho To.</p>
        {hasEgress && outboundOptions}
        <p className="muted">Controles individuais de uso do endereço de origem do pacote, transferência e Refer-To ainda indisponíveis.</p>
      </TrunkSection>}
      {hasIngress && <TrunkSection name="limits">
        <Field label="Timeout de fallback (ms)" name="fallback_timeout_ms" form={form} type="number"
          min={1000} max={120000} step={1000} placeholder="5000"
          defaultValue={String(originalIngress.fallback_timeout_ms ?? "")}
          hint="Espera pela primeira resposta SIP em rotas com alternativa e fallback por 408. Em branco, vale o tempo padrão." />
        <Field label="Duração máxima após atendimento (s)" name="max_session_duration_seconds" form={form} type="number"
          min={1} max={43200} step={1} defaultValue={String(originalIngress.max_session_duration_seconds ?? "")}
          hint="Limita a chamada a partir do atendimento. Em branco, vale a duração padrão da engine." />
        <Field label="Inatividade SIP após atendimento (s)" name="sip_idle_timeout_seconds" form={form} type="number"
          min={1} max={43200} step={1} defaultValue={String(originalIngress.sip_idle_timeout_seconds ?? "")}
          hint="Renovada por uma nova requisição válida no diálogo. Em branco, desativa este prazo. Requer runtime OpenSIPS com suporte à inatividade por NAP." />
        <Check label="Ilimitado" checked={channelUnlimited} aria-describedby={form + "-channel-limit"}
          onChange={(event) => setChannelUnlimited(event.target.checked)} />
        <p className="muted" id={form + "-channel-limit"}>Ilimitado remove o teto individual de chamadas simultâneas do trunk. Os limites de grupo e de CPS continuam aplicáveis.</p>
        <Field label="Limite de canais alocados" name="max_sessions" form={form} type="number" min={1} max={2147483647}
          hint="Limite de chamadas simultâneas no ingresso."
          defaultValue={String(original.max_sessions ?? "")} disabled={channelUnlimited} required={!channelUnlimited} />
        <Field label="Limite de CPS" name="max_caps" form={form} type="number" min={1} max={2147483647}
          defaultValue={String(original.max_caps ?? "")} />
        <p className="muted">O temporizador de transferência ainda está indisponível por trunk.</p>
      </TrunkSection>}
      <TrunkSection name="keepalive">
      {canProbe ? <>
        <Select label="Modo de operação" value={probeEnabled ? "options" : "off"} onChange={(value) => setProbeEnabled(value === "options")}
          options={[{ value: "off", label: "Desativado" }, { value: "options", label: "SIP OPTIONS" }]} />
        {probeEnabled && <Field label="Intervalo entre verificações" name="probe_interval" form={form} type="number"
          min={1} max={60} required={!legacyLongInterval}
          defaultValue={legacyLongInterval ? "" : String(previousOverride ?? Math.min(sharedInterval, 60))}
          hint={legacyLongInterval ? `Intervalo legado de ${sharedInterval} s. Deixe em branco para preservá-lo ou informe de 1 a 60 s.` :
            "Em segundos. Alterar o intervalo afeta apenas este trunk."} />}
        {probeEnabled && <Check label="Mostrar estado das sondas no Console"
          checked={reportProbes} onChange={(event) => setReportProbes(event.target.checked)} />}
        {probeEnabled && <p className="muted">A exibição vale para todos os trunks com SIP OPTIONS na mesma revisão.</p>}
        {probeEnabled && <p className="muted">{hasIngress && forceIngressProxy
          ? hasEgress ? "Em trunks bidirecionais, a sonda mede o destino da saída." : "Em trunks só de Entrada, a sonda mede o proxy configurado."
          : "A sonda usa o endereço, a porta cadastrada e o listener do trunk. Em trunks bidirecionais, os dois sentidos compartilham a mesma sonda do peer."}</p>}
      </> : <p>Para trunks de Entrada, SIP OPTIONS está disponível em UDP e TCP.</p>}
      </TrunkSection>
      <TrunkSection name="network">
        <ListenerDraftControl access={access} profile={revision.profile} form={form} transport={transport} listener={listener}
          editedIDs={editedIDs} original={typeof original.listener === "string" ? original.listener : undefined}
          change={setListener} edit={listenerEdit} changeEdit={setListenerEdit} bind={listenerBind} changeBind={setListenerBind}
          announce={listenerAnnounce} changeAnnounce={setListenerAnnounce} />
        {namedListeners.length > 0 && <p><a href="#/sip-listeners" target="_blank" rel="noopener noreferrer">
          Gerenciar listeners SIP em outra aba</a></p>}
        <p className="muted">O anúncio SIP é configurado no listener. STUN está indisponível. A interface RTP de cada perna pode ser selecionada em Mídia.</p>
      </TrunkSection>
      <TrunkSection name="media">
        {hasIngress && <Select label="Perfil VoIP de entrada" value={voipIn} options={voipOptions} onChange={setVoipIn} />}
        {hasEgress && <Select label="Perfil VoIP de saída" value={voipOut} options={voipOptions} onChange={setVoipOut} />}
        <p className="muted">Os codecs precisam ser aceitos pelas duas pontas e pela política da rota.
          Transporte, DTMF e demais parâmetros do relay continuam na política da rota.</p>
        {voipOptions.length === 1 && <p className="muted">A associação requer um perfil RTP com codecs permitidos explícitos.</p>}
        <p><a href="#/voip-profiles" target="_blank" rel="noopener noreferrer">Gerenciar perfis VoIP em outra aba</a></p>
        <TrunkMediaContext access={access} profile={revision.profile} editedIDs={editedIDs}
          selector={(names) => <MediaInterfaceFields names={names} value={mediaInterface}
            hasIngress={hasIngress} hasEgress={hasEgress}
            onChange={(leg, name) => setMediaInterface((current) => ({ ...current, [leg]: name }))} />} />
        <MediaDraftControl profile={revision.profile} form={form} assignments={relatedMedia}
          change={(read) => { mediaReader.current = read; }} />
      </TrunkSection>
      <TrunkSection name="transport">
        <Select label="Tipo de transporte SIP" value={transport} disabled={trunk?.transport === "tls"} onChange={(value) => {
          setTransport(value);
          setListenerEdit(false);
          if (!namedListeners.some(([key, item]) => key === listener && record(item).transport === value)) setListener("");
        }} options={trunk?.transport === "tls" ? [{ value: "tls", label: "TLS" }] :
          [{ value: "udp", label: "UDP" }, { value: "tcp", label: "TCP" }]} />
        {hasIngress && additionalTransport && <>
          <Check label="Aceitar entrada por outro transporte SIP" checked={acceptAdditionalIngress}
            disabled={!additionalListeners.length && !acceptAdditionalIngress}
            aria-describedby={form + "-ingress-transport"} onChange={(event) => setAcceptAdditionalIngress(event.target.checked)} />
          <p id={form + "-ingress-transport"} className="muted">{additionalListeners.length
            ? "O listener adicional só recebe sinalização. Chamadas de saída usam o listener principal."
            : "A entrada adicional exige um listener SIP " + additionalTransport.toUpperCase() + " nomeado na revisão."}</p>
          {acceptAdditionalIngress && additionalListeners.length > 0 &&
            <Select label="Listener SIP adicional de entrada" value={compatibleAdditionalListener} onChange={setAdditionalListener}
              options={[{ value: "", label: "Selecione" }, ...additionalListeners.map(([name, item]) => ({
                value: name, label: name + " · " + String(record(item).bind) + ":" + String(record(item).port) +
                  " · " + additionalTransport.toUpperCase(),
              }))]} />}
          {acceptAdditionalIngress && additionalListener && !compatibleAdditionalListener &&
            <p className="muted" role="status">O listener adicional selecionado é incompatível com o transporte principal.
              Escolha outro listener ou desative a entrada adicional.</p>}
        </>}
        <p className="muted">RTP e SRTP seguem a rota com transporte UDP.</p>
      </TrunkSection>
      <TrunkSection name="advanced">
        <p className="muted">Em uma requisição encaminhada, o valor de envio do destino tem prioridade sobre o valor de recebimento da origem e sobre o cabeçalho copiado.</p>
        {hasIngress && <UserAgentFields label="User-Agent da perna de entrada" policy={userAgent.inbound}
          update={(policy) => setUserAgent((previous) => ({ ...previous, inbound: policy }))} />}
        {hasEgress && <UserAgentFields label="User-Agent da perna de saída" policy={userAgent.outbound}
          update={(policy) => setUserAgent((previous) => ({ ...previous, outbound: policy }))} />}
        {hasEgress && <Field label="Sobrescrever From no destino" value={egressFrom} maxLength={255}
          placeholder="sip:551140001234@operadora.example" onChange={(event) => setEgressFrom(event.target.value)}
          hint="Em branco, use a identidade definida pela rota ou recebida do peer. Informe a URI sem nome de exibição ou parâmetros." />}
        {(canIncludeProxyRoute || proxyPool.enabled || originalPool !== undefined) && <EgressProxyFields access={access} revisionID={revision.id}
          trunk={oldEgress} value={proxyPool} onChange={setProxyPool} supported={canIncludeProxyRoute} observed={originalPool !== undefined && transport === (originalEgress.transport ?? "udp")}
          activeGroup={proxyRouteGroup} />}
        {canIncludeProxyRoute && <>
          <Check label="Incluir proxy no cabeçalho Route" checked={includeProxyRoute}
            aria-describedby={form + "-proxy-route"} onChange={(event) => setIncludeProxyRoute(event.target.checked)} />
          <p id={form + "-proxy-route"} className="muted">{proxyPool.enabled
            ? "Inclui o proxy selecionado pelo pool no cabeçalho Route do INVITE inicial."
            : "Inclui o endereço e a porta do trunk de saída como proxy no INVITE inicial. Para um domínio, usa o IPv4 aprovado."}</p>
        </>}
        {hasEgress && transport === "tls" &&
          <p className="muted">A inclusão do proxy no cabeçalho Route está disponível para saída por UDP e TCP.</p>}
        {direction === "outbound" && <details>
          <summary>HOLD e RTCP mux na saída</summary>
          <div className="stack">{outboundOptions}</div>
        </details>}
      </TrunkSection>
      <div className="inline"><Button onClick={close}>Cancelar</Button>
        <Button type="submit" form={form} tone="primary">Revisar alterações</Button></div>
    </div>
    {proposed && <div className="stack">
      <p>Revise os valores antes de criar um novo rascunho para o trunk <strong>{proposed.id}</strong>.</p>
      <dl className="v2-details"><div><dt>Direção</dt><dd>{direction === "bidirectional" ? "Bidirecional" : direction === "inbound" ? "Entrada" : "Saída"}</dd></div><div><dt>Endereço e porta</dt><dd>{proposed.changes.address}:{proposed.changes.port}</dd></div>
        {proposed.approved && <div><dt>{ipLabel} aprovado</dt><dd>{proposed.approved}</dd></div>}
        {proposed.changes.listener && <div><dt>Listener SIP</dt><dd>{proposed.changes.listener}</dd></div>}
        {proposed.additionalIngressListener !== undefined && <div><dt>Listener SIP adicional de entrada</dt>
          <dd>{proposed.additionalIngressListener
            ? proposed.additionalIngressListener + " · " + additionalTransport?.toUpperCase() : "Desativado"}</dd></div>}
        {proposed.listenerChange && <div><dt>Bind do listener</dt>
          <dd>{proposed.listenerChange.bind}:{proposed.listenerChange.port}
            {proposed.listenerChange.advertised_ip && " · Anúncio " + proposed.listenerChange.advertised_ip + ":" + proposed.listenerChange.advertised_port}</dd></div>}
        {proposed.mediaChange && <div><dt>Perfil da rota {proposed.mediaChange.route.route}</dt>
          <dd>{proposed.mediaChange.name} · {proposed.mediaChange.route.inbound} → {proposed.mediaChange.route.outbound}</dd></div>}
        {proposed.changes.source_user_match && <div><dt>Identificação de origem</dt>
          <dd>{sources.find(({ value }) => value === proposed.changes.source_user_match)?.label}</dd></div>}
        {proposed.ingressProxy !== undefined && <div><dt>Proxy obrigatório na entrada</dt>
          <dd>{proposed.ingressProxy ?? "Desativado"}</dd></div>}
        {proposed.ingressProxy && canProbe && probeEnabled && <div><dt>Destino da sonda SIP OPTIONS</dt>
          <dd>{hasEgress ? "Destino da saída" : "Proxy configurado"}</dd></div>}
        {proposed.routeRequestsToSource !== undefined && <div><dt>Destino de requisições no ingresso UDP</dt>
          <dd>{proposed.routeRequestsToSource ? "IP e porta de origem" : "Desativado"}</dd></div>}
        {proposed.calledNumberSource && <div><dt>Número chamado na entrada</dt>
          <dd>{proposed.calledNumberSource === "to" ? "Usuário do cabeçalho To" : "Usuário da Request-URI"}</dd></div>}
        {proposed.assertedIdentity && <div><dt>P-Asserted-Identity na entrada</dt>
          <dd>{proposed.assertedIdentity.enabled ? proposed.assertedIdentity.allowed?.join(", ") : "Desativado"}</dd></div>}
        {proposed.fallbackTimeout !== undefined && <div><dt>Timeout de fallback</dt>
          <dd>{proposed.fallbackTimeout === null ? "Tempo padrão" : `${proposed.fallbackTimeout} ms`}</dd></div>}
        {proposed.maxSessionDuration !== undefined && <div><dt>Duração máxima após atendimento</dt>
          <dd>{proposed.maxSessionDuration === null ? "Duração padrão" : `${proposed.maxSessionDuration} s`}</dd></div>}
        {proposed.sipIdleTimeout !== undefined && <div><dt>Inatividade SIP após atendimento</dt>
          <dd>{proposed.sipIdleTimeout === null ? "Desativada" : `${proposed.sipIdleTimeout} s`}</dd></div>}
        {proposed.admissionChange && <div><dt>Grupo de admissão IP</dt><dd>
          {proposed.admissionChange.name || "Sem grupo de admissão"}
          {proposed.admissionChange.newLimit !== undefined && ` · ${proposed.admissionChange.newLimit} sessões compartilhadas`}
        </dd></div>}
        {(proposed.changes.ignore_source_port !== undefined || (!hasUDPIngress && originalIngress.ignore_source_port === true)) &&
          <div><dt>Ignorar porta de origem</dt>
          <dd>{proposed.changes.ignore_source_port ? "Sim" : "Não"}</dd></div>}
        {proposed.hold.inbound !== undefined && <div><dt>HOLD iniciado pela perna de entrada</dt>
          <dd>{proposed.hold.inbound ? "Encaminhar" : "Recusar"}</dd></div>}
        {proposed.hold.outbound !== undefined && <div><dt>HOLD iniciado pela perna de saída</dt>
          <dd>{proposed.hold.outbound ? "Encaminhar" : "Recusar"}</dd></div>}
        {proposed.registration && <div><dt>Registro SIP</dt><dd>Enviar após aplicar a revisão.</dd></div>}
        {proposed.egressFrom !== undefined && <div><dt>From no destino</dt><dd>{proposed.egressFrom || "Usar identidade da rota ou do peer"}</dd></div>}
        {Object.entries(proposed.userAgent).map(([leg, policy]) => <div key={leg}>
          <dt>User-Agent · {leg === "inbound" ? "Entrada" : "Saída"}</dt>
          <dd>Encaminhar recebido {policy.forward ? "sim" : "não"} · Recebido {policy.received || "sem sobrescrita"} · Enviado {policy.sent || "sem sobrescrita"}</dd>
        </div>)}
        {proposed.proxyPool !== undefined && <div><dt>Pool de proxies de saída</dt>
          <dd>{proposed.proxyPool === null ? "Desativado" : <>
            <span>SIP OPTIONS a cada {proposed.proxyPool.interval} s</span>
            <ul>{proposed.proxyPool.endpoints.map(({ address, port }) =>
              <li key={address + ":" + port}>{address}:{port}</li>)}</ul>
          </>}</dd></div>}
        {proposed.includeProxyRoute !== undefined && <div><dt>Proxy no cabeçalho Route</dt>
          <dd>{proposed.includeProxyRoute
            ? proxyPool.enabled ? "Usar o proxy selecionado pelo pool no INVITE inicial" :
              `Usar ${proposed.approved ?? proposed.changes.address}:${proposed.changes.port} no INVITE inicial`
            : "Desativado"}</dd></div>}
        {Object.entries(proposed.voipProfiles).map(([leg, name]) => <div key={leg}>
          <dt>Perfil VoIP de {leg === "inbound" ? "entrada" : "saída"}</dt>
          <dd>{name || "Usar a política da rota"}</dd>
        </div>)}
        {Object.entries(proposed.mediaInterfaces).map(([leg, name]) => <div key={leg}>
          <dt>Interface RTP de {leg === "inbound" ? "entrada" : "saída"}</dt>
          <dd>{name || "Automática"}</dd>
        </div>)}
        {proposed.rtcpMux !== undefined && <div><dt>RTCP mux na saída</dt>
          <dd>{proposed.rtcpMux ? "Solicitar ao destino" : "Desativado"}</dd></div>}
        {proposed.sourceGroup !== undefined && <div><dt>Grupo de origens adicional</dt>
          <dd>{proposed.sourceGroup ? `${proposed.sourceGroup.name} · ${proposed.sourceGroup.members.join(", ")}` : "Sem grupo adicional"}</dd></div>}
        {proposed.probe && <div><dt>Keep Alive</dt><dd>{proposed.probe.enabled
          ? `SIP OPTIONS a cada ${proposed.probe.interval ?? sharedInterval} s` : "Desativado"}</dd></div>}
        {proposed.probe?.reportState !== undefined && <div><dt>Estado das sondas no Console</dt>
          <dd>{proposed.probe.reportState ? "Exibir em todos os trunks com SIP OPTIONS" : "Ocultar"}</dd></div>}
        {hasIngress && <>
          <div><dt>Limite de sessões</dt><dd>{proposed.changes.max_sessions ?? "Sem limite configurado"}</dd></div>
          <div><dt>Limite de CPS</dt><dd>{proposed.changes.max_caps ?? "Sem limite configurado"}</dd></div>
        </>}
      </dl>
      {proposed.ingressProxy && <p className="muted">Somente o proxy poderá iniciar chamadas por este ingresso.
        A ACL e a autenticação configuradas continuam obrigatórias.</p>}
      {proposed.ingressProxy === null && <p className="muted">O endereço direto volta a ser elegível como origem.
        A ACL, o grupo de origens e a autenticação configurados continuam aplicáveis.</p>}
      <div className="inline"><Button disabled={busy} onClick={() => setProposed(null)}>Voltar</Button>
        <Button tone="primary" busy={busy} onClick={() => void save()}>{busy ? "Salvando…" : "Criar rascunho"}</Button></div>
    </div>}
  </div>;
}
