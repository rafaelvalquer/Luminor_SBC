import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type NetworkInventory, type Revision } from "../../../src/api";
import { Data, errorMessage, useResource, type Access } from "../../../src/resources";
import { hasRC2Media, type Profile } from "../../../src/routing-v2-model";
import { RouteDeploymentStatus, RouteRevisionReview, useRouteDeployment } from "../../../src/routing-v2-review";
import { Button, Field, Modal, Select } from "../design/controls";
import { DataTable, Notice, Panel, ResourceState } from "../design/operations";
import { projectArtifact } from "./artifact";
import { allowedPeerIPv4, record, scalar, type ProfileRevision } from "./profile";
import { ListenerPortFields, readListenerChange } from "./trunk-listener-draft";
import { logicalTrunks } from "./trunk-pairs";
import { trunkListeners, usesNamedListener } from "./trunk-resources";
import "./shared.css";
import "./trunk-editor.css";

type Context = { access: Access; refresh: number; canEdit: boolean };
type Deployment = ReturnType<typeof useRouteDeployment>;
type DeploymentRead = { active: { id: number; revision_id: number } | null };
type Edit = { action: "create" } | { action: "edit" | "delete"; name: string };

function interfaceNames(inventory: NetworkInventory, ip: unknown) {
  return inventory.interfaces.filter((nic) => nic.addresses.some(({ address }) => address === ip)).map(({ name }) => name);
}

function listenerNAPs(profile: Profile, listener: string, transport?: string) {
  const references = new Set(profile.trunks.filter((trunk) => transport === undefined
    ? usesNamedListener(trunk, listener) : (trunk.transport ?? "udp") === transport).map(({ id }) => id));
  return logicalTrunks(profile).filter(({ id, pair }) => pair ? references.has(pair.ingress) || references.has(pair.egress) :
    references.has(id)).map(({ id }) => id).sort();
}

function preservePrimaryBind(profile: Profile, sockets: Record<string, unknown>) {
  if (!Object.values(sockets).some((value) => record(value).bind === profile.listener)) {
    throw new Error("Mantenha um listener no IP local principal da revisão.");
  }
  if (profile.tls && !Object.values(sockets).some((value) => record(value).transport === "tls")) {
    throw new Error("O último listener TLS precisa ser mantido enquanto houver uma política TLS neste perfil.");
  }
}

function ListenerForm({ access, revision, deployment, generation, edit, inventory, close }: {
  access: Access; revision: ProfileRevision; deployment: Deployment; generation: number; edit: Edit;
  inventory: NetworkInventory | undefined; close: () => void;
}) {
  const { profile } = revision;
  const sockets = record(profile.sip_listeners);
  const name = edit.action === "create" ? undefined : edit.name;
  const original = record(name ? sockets[name] : undefined);
  const action = edit.action === "delete" ? "Excluir" : edit.action === "edit" ? "Editar" : "Adicionar";
  const references = name ? listenerNAPs(profile, name) : [];
  const interfaces = (inventory?.interfaces ?? []).flatMap((nic) => {
    const addresses = [...new Set(nic.addresses.map(({ address }) => address).filter((ip) => allowedPeerIPv4(ip, true)))];
    return addresses.length ? [{ name: nic.name, addresses }] : [];
  });
  const originalBind = typeof original.bind === "string" ? original.bind : "";
  const [nic, setNIC] = useState(() => interfaces.find(({ addresses }) => addresses.includes(originalBind))?.name ?? "");
  const [bind, setBind] = useState(originalBind);
  const [transport, setTransport] = useState(typeof original.transport === "string" ? original.transport : "udp");
  const [announce, setAnnounce] = useState(typeof original.advertised_ip === "string");
  const [error, setError] = useState("");
  const [proposal, setProposal] = useState<{ next: Record<string, unknown>; name: string; fields?: Record<string, unknown> }>();
  const [saved, setSaved] = useState<Revision>();
  const [busy, setBusy] = useState(false);
  const operation = useRef<AbortController | null>(null);
  useEffect(() => () => operation.current?.abort(), []);
  const sourceChanged = (deployment.active?.id ?? 0) !== generation;
  const applied = saved && deployment.active?.revision_id === saved.id;
  const addresses = interfaces.find(({ name }) => name === nic)?.addresses ?? [];
  const knownBind = addresses.includes(bind);

  function review(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    if (sourceChanged) return;
    try {
      const next = { ...sockets };
      if (edit.action === "delete") {
        if (references.length) throw new Error("Mude a associação das NAPs antes de excluir este listener.");
        delete next[edit.name];
        preservePrimaryBind(profile, next);
        setProposal({ next, name: edit.name });
      } else {
        if (!knownBind) throw new Error("Selecione uma interface e um IPv4 observados no nó.");
        const { name: listener, ...fields } = readListenerChange(new FormData(event.currentTarget), transport, sockets, name);
        next[listener] = fields;
        preservePrimaryBind(profile, next);
        setProposal({ next, name: listener, fields });
      }
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : "Revise os campos do listener.");
    }
  }

  async function save() {
    if (!proposal || sourceChanged || operation.current) return;
    setError("");
    setBusy(true);
    const controller = new AbortController();
    operation.current = controller;
    try {
      const draft = await request<Revision>("/config/drafts", { token: access.token, method: "POST", signal: controller.signal,
        body: { description: action + " listener " + proposal.name + " a partir da revisão #" + revision.id,
          profile: { ...profile, sip_listeners: proposal.next } } });
      if (!controller.signal.aborted) setSaved(draft);
    } catch (failure) {
      if (!controller.signal.aborted) {
        if (failure instanceof APIError && failure.status === 401) access.expire();
        else if (failure instanceof APIError && failure.status === 422) {
          setError("O compilador recusou os parâmetros. Confira os binds, o anúncio e os trunks associados.");
        } else setError(errorMessage(failure));
      }
    } finally {
      operation.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }

  const transports = [{ value: "udp", label: "UDP" }, { value: "tcp", label: "TCP" },
    ...(profile.tls ? [{ value: "tls", label: "TLS mútuo" }] : [])];
  return <Modal title={name ? action + " listener " + name : "Adicionar listener SIP"}
    close={() => { if (!busy) close(); }} drawer>
    {references.length > 0 && <Notice tone="warning">NAPs afetadas nesta revisão: {references.join(", ")}.
      A publicação altera o socket compartilhado por esses vínculos.</Notice>}
    {sourceChanged && !applied && <Notice tone="danger">A configuração aplicada mudou. Feche e reabra a edição.</Notice>}
    {error && <Notice tone="danger">{error}</Notice>}
    <form className="stack" onSubmit={review} hidden={!!proposal || !!saved}>
      {edit.action === "delete"
        ? <p>O socket deixa de escutar após a publicação da alteração.</p>
        : <>
          <div className="v2-trunk-grid">
            {edit.action === "create" ? <Field name="napListenerName" label="Nome do listener" maxLength={32} required /> :
              <Field label="Nome do listener" value={name} readOnly />}
            <Select label="Transporte de sinalização" value={transport} options={transports} onChange={setTransport}
              disabled={references.length > 0} />
            <Select label="Interface local" value={nic}
              onChange={(value) => { setNIC(value); setBind(""); }}
              options={[{ value: "", label: "Selecione uma interface" }, ...interfaces.map(({ name }) => ({ value: name, label: name }))]} />
            <Select label="Endereço IPv4 local" value={knownBind ? bind : ""} onChange={setBind} disabled={!nic}
              options={[{ value: "", label: "Selecione um IPv4 observado" }, ...addresses.map((ip) => ({ value: ip, label: ip }))]} />
            <input type="hidden" name="napListenerBind" value={knownBind ? bind : ""} />
            <ListenerPortFields fields={original} transport={transport} announce={announce} changeAnnounce={setAnnounce} />
          </div>
          {!interfaces.length && <p className="muted">O inventário do nó precisa fornecer um IPv4 local para editar o socket.</p>}
        </>}
      <div className="inline">
        <Button onClick={close}>Cancelar</Button>
        <Button type="submit" tone="primary" disabled={sourceChanged || (edit.action !== "delete" && !interfaces.length)}>
          Revisar alterações
        </Button>
      </div>
    </form>
    {proposal && !saved && <>
      <h3>{action} {proposal.name}</h3>
      {proposal.fields && <dl className="v2-details">
        <div><dt>Bind anterior</dt><dd>{name ? endpoint(original) : "Novo listener"}</dd></div>
        <div><dt>Bind proposto</dt><dd>{endpoint(proposal.fields)}</dd></div>
        <div><dt>Endereço anunciado</dt><dd>{announced(proposal.fields)}</dd></div>
      </dl>}
      <p className="muted">As alterações entram em vigor após validar e publicar o rascunho.</p>
      <div className="inline">
        <Button onClick={() => { setProposal(undefined); setError(""); }} disabled={busy}>Voltar à edição</Button>
        <Button tone="primary" onClick={() => void save()} busy={busy} disabled={sourceChanged}>Criar rascunho</Button>
      </div>
    </>}
    {saved && (applied ? <Notice tone="success">Revisão #{saved.id} aplicada.</Notice> :
      <div className="v2-shared stack">
        <Notice>Rascunho #{saved.id} criado.</Notice>
        <RouteRevisionReview access={access} base={revision.id} target={saved} deployment={deployment}
          sourceGeneration={generation} rc2Draft={hasRC2Media(profile)} projectArtifact={projectArtifact} />
      </div>)}
  </Modal>;
}

function endpoint(fields: Record<string, unknown>) {
  return scalar(fields.bind) + ":" + scalar(fields.port) + " · " + scalar(fields.transport).toUpperCase();
}

function announced(fields: Record<string, unknown>) {
  return fields.advertised_ip ? scalar(fields.advertised_ip) + ":" + scalar(fields.advertised_port) : "Endereço local";
}

export function SIPListeners({ access, refresh, canEdit }: Context) {
  const deployment = useRouteDeployment(access, canEdit, true);
  const status = useResource<DeploymentRead>(access, "/config/deployments", refresh);
  const active = deployment.active ?? (status && "data" in status ? status.data.active : null);
  const fallback = useResource<Revision[]>(access, status && "data" in status && !active ? "/config/versions" : null, refresh);
  const revisionID = active?.revision_id ?? (fallback && "data" in fallback ? fallback.data[0]?.id : undefined);
  const resource = useResource<ProfileRevision>(access, revisionID ? "/config/versions/" + revisionID : null, refresh);
  const observed = useResource<NetworkInventory>(access, "/network/interfaces", refresh);
  const inventory = observed && "data" in observed ? observed.data : undefined;
  const [editor, setEditor] = useState<{ request: Edit; revision: ProfileRevision; generation: number }>();
  const unlocked = canEdit && !deployment.checking && !deployment.pollError;
  return <>
    <Data resource={status}>{() => revisionID ? <Data resource={resource}>{(revision) => {
      const { profile } = revision;
      const names = Object.keys(record(profile.sip_listeners));
      const named = names.length > 0;
      const transports = new Set<string>(named ? Object.values(record(profile.sip_listeners)).map((value) => scalar(record(value).transport)) :
        profile.trunks.map(({ transport }) => transport ?? "udp"));
      const listeners = Array.from(transports).flatMap((value) => trunkListeners(profile, value)).sort((a, b) => a.name.localeCompare(b.name));
      function open(request: Edit) { setEditor({ request, revision, generation: active?.id ?? 0 }); }
      return <Panel title="Pontos locais de sinalização" actions={unlocked && named &&
        <Button tone="primary" disabled={names.length >= 32} onClick={() => open({ action: "create" })}>Adicionar listener</Button>}>
        <p className="muted">{active ? "Revisão aplicada" : "Revisão cadastrada"} #{revision.id}. O inventário informa os endereços de
          interface do nó. O estado de cada socket SIP não é informado pelo serviço.</p>
        {!named && <p className="muted">O perfil legado usa listeners automáticos. Para cadastrar listeners nomeados, migre em conjunto
          os sockets e os vínculos dos trunks em uma revisão.</p>}
        <DataTable label="Listeners SIP" rows={listeners} rowKey={(row) => named ? row.name : scalar(row.transport)} columns={[
          { id: "name", label: "Listener", cell: (row) => row.name },
          { id: "bind", label: "Bind local", cell: (row) => endpoint({ bind: row.address, port: row.port, transport: row.transport }) },
          { id: "nic", label: "Interface observada", cell: (row) => inventory
            ? interfaceNames(inventory, row.address).join(", ") || "Endereço ausente" : "Inventário indisponível" },
          { id: "announce", label: "Anúncio SIP", cell: (row) => announced({ advertised_ip: row.announcedIP, advertised_port: row.announcedPort }) },
          { id: "refs", label: "NAPs vinculadas", cell: (row) => listenerNAPs(profile, row.name, named ? undefined : scalar(row.transport)).join(", ")
            || "Sem vínculo" },
          ...(unlocked && named ? [{ id: "action", label: "Ações", cell: (row: typeof listeners[number]) => <div className="inline">
            <Button aria-label={"Editar listener " + row.name} onClick={() => open({ action: "edit", name: row.name })}>Editar</Button>
            {!listenerNAPs(profile, row.name).length &&
              <Button aria-label={"Excluir listener " + row.name} onClick={() => open({ action: "delete", name: row.name })}>Excluir</Button>}
          </div> }] : []),
        ]} />
      </Panel>;
    }}</Data> : <Data resource={fallback}>{() => <ResourceState state="empty" message="Nenhuma revisão SIP cadastrada." />}</Data>}</Data>
    {canEdit && <div className="v2-shared"><RouteDeploymentStatus deployment={deployment} /></div>}
    {editor && <ListenerForm access={access} revision={editor.revision} deployment={deployment}
      generation={editor.generation} edit={editor.request} inventory={inventory} close={() => setEditor(undefined)} />}
  </>;
}
