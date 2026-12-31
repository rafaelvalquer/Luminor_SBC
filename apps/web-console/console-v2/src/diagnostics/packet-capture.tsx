import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request } from "../../../src/api";
import { Data, useResource, type Access } from "../../../src/resources";
import { useSample } from "../dashboard/collectors";
import { Button, Confirm, Field, Modal, Select } from "../design/controls";
import { DataTable, Notice, Panel, ResourceState, Stale, Status, type Tone } from "../design/operations";
import { capturePath, captureResource, collectHistory, downloadCapture, removeCapture,
  type Capture, type CaptureFilters, type CaptureInput, type CaptureOptions } from "./capture-api";
import "../configuration/shared.css";
import "./packet-capture.css";

const profiles: Readonly<Record<string, string>> = {
  sip: "Somente SIP", rtp: "Somente RTP", rtcp: "Somente RTCP", sip_rtp_rtcp: "SIP + RTP + RTCP",
  tcp: "TCP", udp: "UDP", icmp: "ICMP", general: "Tráfego geral",
};
const fullProfiles = new Set(["rtp", "rtcp", "sip_rtp_rtcp", "tcp", "udp", "general"]);
const filterProtocols = [{ value: "", label: "Qualquer um do perfil" }, ...["tcp", "udp", "icmp"].map((value) => ({ value, label: value.toUpperCase() }))];
const textFilters = { source_ip: "IP de origem", destination_ip: "IP de destino", host_ip: "IP em qualquer direção", cidr: "Rede CIDR" } as const;
const portFilters = { source_port: "Porta de origem", destination_port: "Porta de destino", port_from: "Início da faixa de portas", port_to: "Fim da faixa de portas" } as const;
const filterLabels: Record<keyof CaptureFilters, string> = { ...textFilters, ...portFilters, protocol: "Protocolo" };
const states: Record<string, { label: string; tone: Tone }> = {
  pending: { label: "Pendente", tone: "info" }, running: { label: "Em execução", tone: "info" },
  stopping: { label: "Encerrando", tone: "warning" }, completed: { label: "Concluída", tone: "success" },
  failed: { label: "Falhou", tone: "danger" }, cancelled: { label: "Cancelada", tone: "warning" },
  expired: { label: "Expirada", tone: "unknown" },
};
const reasons: Record<string, string> = {
  time_limit: "Limite de tempo", size_limit: "Limite de tamanho", user_stop: "Parada pelo usuário",
  disk_limit: "Limite de armazenamento", executor_restarted: "Executor reiniciado", executor_shutdown: "Executor encerrado",
  capture_failed: "Falha no executor de captura", source_closed: "Fonte de captura encerrada", retention_expired: "Retenção expirada",
  configuration_changed: "Configuração do nó alterada",
};
const active = new Set(["pending", "running", "stopping"]);
const terminal = new Set(["completed", "failed", "cancelled", "expired"]);
const date = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "medium" });
const number = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 2 });
const bytesPerMB = 1_000_000;

function instant(value?: string) {
  if (!value || !Number.isFinite(Date.parse(value))) return "—";
  return <time dateTime={value}>{date.format(new Date(value))}</time>;
}

function fileSize(bytes: number) {
  return bytes < 1000 ? `${number.format(bytes)} B` : bytes < bytesPerMB
    ? `${number.format(bytes / 1000)} kB` : `${number.format(bytes / bytesPerMB)} MB`;
}

function duration(capture: Capture, observed: string) {
  const start = Date.parse(capture.started_at ?? "");
  const end = Date.parse(capture.ended_at ?? (active.has(capture.status) ? observed : ""));
  if (!Number.isFinite(start) || !Number.isFinite(end)) return "—";
  return `${number.format(Math.max(0, Math.floor((end - start) / 1000)))} s`;
}

function status(capture: Capture) {
  const state = states[capture.status];
  return <Status tone={state?.tone}>{state?.label ?? "Desconhecido"}</Status>;
}

function reason(capture: Capture) {
  return capture.reason ? reasons[capture.reason] ?? capture.reason : "—";
}

function filters(value?: CaptureFilters) {
  const result = (Object.keys(filterLabels) as (keyof CaptureFilters)[])
    .filter((key) => value?.[key]).map((key) => `${filterLabels[key]} ${value?.[key]}`);
  return result.join(" · ") || "Sem filtros adicionais";
}

function newFilters(data: FormData, protocol: string) {
  const result: CaptureFilters = protocol ? { protocol } : {};
  for (const key of Object.keys(textFilters) as (keyof typeof textFilters)[]) {
    const value = String(data.get(key) ?? "").trim();
    if (value) result[key] = value;
  }
  for (const key of Object.keys(portFilters) as (keyof typeof portFilters)[]) {
    const value = data.get(key);
    if (value) result[key] = Number(value);
  }
  return result;
}

function CaptureForm({ options, busy, occupied, start }: {
  options: CaptureOptions; busy: boolean; occupied: boolean; start: (input: CaptureInput) => void;
}) {
  const [profile, setProfile] = useState(options.profiles.includes("sip") ? "sip" : "");
  const [interfaceName, setInterface] = useState("");
  const [protocol, setProtocol] = useState("");
  const [invalid, setInvalid] = useState("");
  const { limits, node } = options;
  const availableProfiles = [...new Set(options.profiles)].filter((item) => Object.hasOwn(profiles, item) &&
    (options.allow_full || !fullProfiles.has(item)));
  const availableInterfaces = options.interfaces.filter((entry) => entry.up && (entry.name !== "any" || options.allow_full));
  const choice = availableInterfaces.find((entry) => entry.name === interfaceName);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!choice || !availableProfiles.includes(profile) || busy || occupied) return;
    const data = new FormData(event.currentTarget);
    const fields = newFilters(data, protocol);
    if ((fields.port_from === undefined) !== (fields.port_to === undefined) ||
        (fields.port_from !== undefined && fields.port_to !== undefined && fields.port_from > fields.port_to)) {
      setInvalid("Preencha as duas portas da faixa em ordem crescente.");
      return;
    }
    setInvalid("");
    start({ node, interface: interfaceName, profile, filters: fields,
      duration_seconds: Number(data.get("duration")), max_bytes: Math.round(Number(data.get("size")) * bytesPerMB) });
  }

  return <form className="stack" onSubmit={submit}>
    <div className="v2-capture-grid">
      <Field label="Nó SBC" value={node} readOnly />
      <Select label="Interface de rede" value={interfaceName} onChange={setInterface} options={[
        { value: "", label: "Selecione a interface" },
        ...availableInterfaces.map((entry) => ({ value: entry.name, label: entry.name === "any" ? "Todas as interfaces" : entry.name })),
      ]} />
      <Select label="Tipo de tráfego" value={profile} onChange={setProfile} options={[
        { value: "", label: "Selecione o tipo de tráfego" },
        ...availableProfiles.map((item) => ({ value: item, label: profiles[item] })),
      ]} />
      <Field label="Duração máxima (s)" name="duration" type="number" required min={1}
        max={limits.max_seconds} defaultValue={limits.default_seconds} />
      <Field label="Tamanho máximo (MB)" name="size" type="number" required min={24 / bytesPerMB} step="any"
        max={limits.max_bytes / bytesPerMB} defaultValue={limits.default_bytes / bytesPerMB} />
    </div>
    {choice && <p className="muted">{choice.name === "any" ? "O filtro se aplica às interfaces disponíveis do nó." :
      `Interface ativa · ${(choice.addresses ?? []).join(", ") || "sem endereços IP reportados"}`}</p>}
    {(fullProfiles.has(profile) || interfaceName === "any") &&
      <Notice tone="warning">O PCAP poderá conter áudio ou dados sensíveis. Mantenha o arquivo em armazenamento autorizado.</Notice>}
    <fieldset className="v2-capture-filters">
      <legend>Filtros opcionais</legend>
      <div className="v2-capture-grid">
        {Object.entries(textFilters).map(([name, label]) => <Field key={name} name={name} label={label} maxLength={64} autoComplete="off" />)}
        {Object.entries(portFilters).map(([name, label]) => <Field key={name} name={name} label={label} type="number" min={1} max={65535} />)}
        <Select label="Protocolo" value={protocol} onChange={setProtocol} options={filterProtocols} />
      </div>
    </fieldset>
    {invalid && <Notice tone="danger">{invalid}</Notice>}
    {occupied && <p role="status">Há uma captura em controle pelo SBC. Aguarde o encerramento para iniciar outra.</p>}
    <div><Button type="submit" tone="primary" busy={busy} disabled={occupied || !choice || !availableProfiles.includes(profile)}>
      Iniciar captura
    </Button></div>
    <p className="muted">O SBC mantém a captura mesmo que você feche a página.</p>
  </form>;
}

function CaptureDetails({ access, id, refresh, latest, observed, close }: {
  access: Access; id: string; refresh: number; latest?: Capture; observed: string; close: () => void;
}) {
  const detail = useResource<Capture>(access, captureResource(id), refresh);
  return <Modal title="Detalhes da captura" close={close} drawer>
    <Data resource={detail}>{(loaded) => {
      const item = latest ?? loaded;
      return <dl className="v2-details">
        <div><dt>Identificador</dt><dd><code>{item.id}</code></dd></div>
        <div><dt>Estado</dt><dd>{status(item)}</dd></div>
        <div><dt>Nó</dt><dd>{item.node}</dd></div>
        <div><dt>Interface</dt><dd>{item.interface}</dd></div>
        <div><dt>Tráfego</dt><dd>{profiles[item.profile] ?? item.profile}</dd></div>
        <div><dt>Filtros</dt><dd>{filters(item.filters)}</dd></div>
        <div><dt>Criada em</dt><dd>{instant(item.created_at)}</dd></div>
        <div><dt>Início</dt><dd>{instant(item.started_at)}</dd></div>
        <div><dt>Fim</dt><dd>{instant(item.ended_at)}</dd></div>
        <div><dt>Tempo decorrido</dt><dd>{duration(item, observed)} de {item.duration_seconds} s</dd></div>
        <div><dt>Tamanho</dt><dd>{fileSize(item.size_bytes)} de {fileSize(item.max_bytes)}</dd></div>
        <div><dt>Pacotes capturados</dt><dd>{item.packets ?? "Indisponível"}</dd></div>
        <div><dt>Pacotes descartados</dt><dd>{item.dropped ?? "Indisponível"}</dd></div>
        <div><dt>Motivo do encerramento</dt><dd>{reason(item)}</dd></div>
        <div><dt>Expira em</dt><dd>{instant(item.expires_at)}</dd></div>
      </dl>;
    }}</Data>
  </Modal>;
}

function actionError(error: unknown) {
  if (error instanceof APIError) {
    if (error.status === 409) return "O nó já tem uma captura ativa ou o estado do registro mudou. Consulte o histórico.";
    if (error.status === 507) return "O armazenamento de capturas atingiu o limite de segurança.";
    return error.message;
  }
  return "Não foi possível concluir a operação de captura.";
}

export function PacketCapture({ access, refresh, username }: { access: Access; refresh: number; username: string }) {
  const [filter, setFilter] = useState("all");
  const [revision, setRevision] = useState(0);
  const [selected, setSelected] = useState<string>();
  const [toDelete, setToDelete] = useState<Capture>();
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<{ success: boolean; message: string }>();
  const controller = useRef<AbortController | null>(null);
  const options = useResource<CaptureOptions>(access, `${capturePath}/options`, refresh);
  const history = useSample(access, collectHistory, refresh + revision, true, 2000);
  const latest = history.points.at(-1);
  const rows = latest?.data.captures ?? [];
  const visible = rows.filter((item) => filter === "all" || (filter === "active" && active.has(item.status)) ||
    (filter === "download" && item.downloadable === true) || filter === item.status);
  const observed = latest?.observed ?? "";

  useEffect(() => () => controller.current?.abort(), []);

  async function run(operation: (signal: AbortSignal) => Promise<unknown>, success: string) {
    if (controller.current) return;
    const current = new AbortController();
    controller.current = current;
    setBusy(true);
    setOutcome(undefined);
    try {
      const result = await operation(current.signal);
      if (current.signal.aborted || result === false) return;
      setOutcome({ success: true, message: success });
      setRevision((value) => value + 1);
    } catch (error) {
      if (current.signal.aborted) return;
      if (error instanceof APIError && error.status === 401) access.expire();
      else setOutcome({ success: false, message: actionError(error) });
      setRevision((value) => value + 1);
    } finally {
      controller.current = null;
      if (!current.signal.aborted) setBusy(false);
    }
  }

  return <>
    {outcome && <Notice tone={outcome.success ? "success" : "danger"}>{outcome.message}</Notice>}
    <Panel title="Nova captura">
      <Data resource={options}>{(value) => <>
        <CaptureForm options={value} busy={busy} occupied={rows.some((item) => active.has(item.status))}
          start={(input) => void run((signal) => request<Capture>(capturePath, { token: access.token, method: "POST", body: input, signal }),
            "Captura solicitada.")} />
        <details><summary>Interfaces observadas</summary>
          <DataTable label="Interfaces para captura" rows={value.interfaces} rowKey={(entry) => entry.name} columns={[
            { id: "name", label: "Interface", cell: (entry) => <code>{entry.name}</code> },
            { id: "ips", label: "Endereços IP", cell: (entry) => (entry.addresses ?? []).join(", ") || "—" },
            { id: "state", label: "Estado", cell: (entry) => <Status tone={entry.up ? "success" : "warning"}>{entry.up ? "Ativa" : "Inativa"}</Status> },
          ]} />
        </details>
        <p className="muted">Retenção de {number.format(value.limits.retention_seconds / 3600)} h · limite total de {fileSize(value.limits.total_bytes)} por nó.</p>
      </>}</Data>
    </Panel>
    <Panel title="Histórico de capturas">
      {latest ? <>
        {history.status === "unavailable" && <Stale observedAt={observed} />}
        <div className="inline">
          <Select label="Filtrar capturas" value={filter} onChange={setFilter} options={[
            { value: "all", label: "Todas" }, { value: "active", label: "Em andamento" },
            { value: "download", label: "Com download" }, { value: "failed", label: "Com falha" },
            { value: "expired", label: "Expiradas" },
          ]} />
          <span className="muted">{visible.length} de {rows.length} registros recebidos · {username} · {instant(observed)}</span>
        </div>
        <DataTable label="Capturas do usuário" rows={visible} rowKey={(item) => item.id} columns={[
          { id: "id", label: "Captura", cell: (item) => <><code title={item.id}>{item.id.slice(0, 12)}</code>
            <div className="muted">{instant(item.created_at)}</div></> },
          { id: "node", label: "Nó e interface", cell: (item) => <>{item.node} · {item.interface}
            <div className="muted">{profiles[item.profile] ?? item.profile}</div></> },
          { id: "duration", label: "Tempo decorrido", cell: (item) => duration(item, observed) },
          { id: "size", label: "Tamanho", cell: (item) => fileSize(item.size_bytes) },
          { id: "status", label: "Estado", cell: status },
          { id: "reason", label: "Encerramento", cell: reason },

          { id: "actions", label: "Ações", cell: (item) => <div className="inline">
            <Button onClick={() => setSelected(item.id)}>Detalhes</Button>
            {active.has(item.status) && <Button disabled={busy || item.status === "stopping" || history.status !== "ready"}
              onClick={() => void run((signal) => request(`${captureResource(item.id)}/stop`, { token: access.token, method: "POST", signal }),
                "Encerramento solicitado.")}>Parar</Button>}
            {item.downloadable === true && <Button disabled={busy || history.status !== "ready"}
              onClick={() => void run((signal) => downloadCapture(item, access.token, signal), "PCAP recebido da API. Confira o arquivo no navegador.")}>Baixar PCAP</Button>}
            {terminal.has(item.status) && <Button disabled={busy || history.status !== "ready"}
              onClick={() => setToDelete(item)}>Excluir</Button>}
          </div> },
        ]} />
      </> : <ResourceState state={history.status === "ready" ? "empty" : history.status}
        message={history.status === "unauthorized" ? "Seu papel não tem permissão para consultar as capturas." : undefined}
        retry={history.status === "unavailable" ? () => setRevision((value) => value + 1) : undefined} />}
    </Panel>
    {selected && <CaptureDetails key={selected} access={access} id={selected} refresh={revision + refresh}
      latest={rows.find((item) => item.id === selected)} observed={observed} close={() => setSelected(undefined)} />}
    {toDelete && <Confirm title="Excluir captura" action="Excluir PCAP" close={() => setToDelete(undefined)}
      confirm={() => {
        setToDelete(undefined);
        void run((signal) => removeCapture(toDelete.id, access.token, signal), "Captura excluída.");
      }} disabled={history.status !== "ready" || !rows.some((item) => item.id === toDelete.id && terminal.has(item.status))}>
      <p><code>{toDelete.id}</code></p>
      <p>{toDelete.node} · {toDelete.interface} · {instant(toDelete.created_at)} · {fileSize(toDelete.size_bytes)}</p>
      <p>A entrada do histórico e qualquer PCAP associado serão removidos.</p>
    </Confirm>}
  </>;
}
