import { useEffect, useRef, useState, type FormEvent, type ReactNode } from "react";
import { APIError, request, type Revision } from "../../../src/api";
import { Data, errorMessage, useResource, type Access } from "../../../src/resources";
import { hasRC2Media, type VoipMode } from "../../../src/routing-v2-model";
import { RouteRevisionReview, useRouteDeployment } from "../../../src/routing-v2-review";
import { Button, Select } from "../design/controls";
import { DataTable, Notice, Panel, ResourceState } from "../design/operations";
import { projectArtifact } from "./artifact";
import type { ProfileRevision } from "./profile";
import "./shared.css";

type Page = { access: Access; refresh: number; canEdit: boolean };
type Deployment = ReturnType<typeof useRouteDeployment>;
type Mode = VoipMode | "legacy";
const modes = [
  { value: "legacy", label: "Política por rota (legado)" },
  { value: "bridge", label: "Bridge" },
  { value: "pass_through", label: "Pass-through" },
  { value: "transcoding", label: "Transcoding sob demanda" },
] as const;
const modeDescription: Record<Mode, string> = {
  legacy: "A mídia segue os perfis e substituições das rotas da revisão, inclusive conversões fixas já configuradas.",
  bridge: "O OpenSIPS mantém duas pernas SIP e o RTPengine ancora RTP e RTCP sem converter codecs de áudio.",
  pass_through: "O RTPengine ancora a mídia e encaminha somente codecs comuns que atendem às políticas da rota e das duas NAPs.",
  transcoding: "Na composição Standard/W2, a W2 usa primeiro um codec comum ofertado. Quando isso não for possível, pode converter G.711 para G.729 com os perfis das duas NAPs e DTMF desativado na rota.",
};

function ModeEditor({ access, canEdit, revision, deployment, applied }: {
  access: Access; canEdit: boolean; revision: ProfileRevision; deployment: Deployment; applied: boolean;
}) {
  const current = revision.profile.voip_mode ?? "legacy";
  const [mode, setMode] = useState<Mode>(current);
  const [review, setReview] = useState(false);
  const [saved, setSaved] = useState<{ item: Revision; generation: number } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const operation = useRef<AbortController | null>(null);
  useEffect(() => () => operation.current?.abort(), []);

  const modeName = (value: Mode) => modes.find((item) => item.value === value)?.label;
  async function save(event: FormEvent) {
    event.preventDefault();
    if (!canEdit || mode === current || !review || operation.current) return;
    setError("");
    setBusy(true);
    const controller = new AbortController();
    operation.current = controller;
    const generation = deployment.active?.id ?? 0;
    const profile = { ...revision.profile };
    if (mode === "legacy") delete profile.voip_mode;
    else profile.voip_mode = mode;
    try {
      const item = await request<Revision>("/config/drafts", {
        token: access.token, method: "POST", signal: controller.signal, validationDetails: true,
        body: { description: `Modo VoIP ${modeName(mode)} a partir da revisão #${revision.id}`, profile },
      });
      if (!controller.signal.aborted) setSaved({ item, generation });
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) access.expire();
      else setError(errorMessage(failure));
    } finally {
      operation.current = null;
      if (!controller.signal.aborted) setBusy(false);
    }
  }
  return <div className="stack">
    <p>Revisão #{revision.id} · {applied ? "Aplicada" : "Sem aplicação confirmada"}</p>
    <dl className="v2-details">
      <div><dt>Modo atual</dt><dd>{modeName(current)}</dd></div>
      <div><dt>Política de mídia</dt><dd>{modeDescription[current]}</dd></div>
    </dl>
    {canEdit && !saved && <form className="stack" onSubmit={save}>
      <Select label="Modo de operação proposto" value={mode} options={modes} disabled={busy || review}
        onChange={(value) => { setMode(value); setError(""); }} />
      {review && <>
        <p><strong>{modeName(current)} → {modeName(mode)}</strong></p>
        <p>{modeDescription[mode]}</p>
        <p>O compilador verifica incompatibilidades nas rotas ativas. A revisão mostra se a aplicação exige reinício.</p>
      </>}
      {error && <Notice tone="danger">{error}</Notice>}
      <div className="route-actions">
        {review
          ? <><Button onClick={() => setReview(false)} disabled={busy}>Voltar</Button>
            <Button type="submit" tone="primary" busy={busy}>Criar rascunho</Button></>
          : <Button tone="primary" disabled={mode === current || deployment.checking || !!deployment.pollError} onClick={() => setReview(true)}>Revisar mudança</Button>}
      </div>
    </form>}
    {saved && <RouteRevisionReview access={access} base={revision.id} target={saved.item} deployment={deployment}
      rc2Draft={hasRC2Media(revision.profile)} projectArtifact={projectArtifact} sourceGeneration={saved.generation} />}
  </div>;
}

type RenderRevision = (revision: ProfileRevision, deployment: Deployment, applied: boolean) => ReactNode;

function CurrentRevision({ access, id, refresh, children, deployment, applied }: {
  access: Access; id: number; refresh: number; children: RenderRevision; deployment: Deployment; applied: boolean;
}) {
  const source = useResource<ProfileRevision>(access, `/config/versions/${id}`, refresh);
  return <Data resource={source}>{(revision) => children(revision, deployment, applied)}</Data>;
}

export function VoipRevision({ access, refresh, canEdit, children }: Page & { children: RenderRevision }) {
  const deployment = useRouteDeployment(access, canEdit, true);
  const state = useResource<{ active: { revision_id: number } | null }>(access, "/config/deployments", refresh);
  const active = deployment.active?.revision_id ?? (state && "data" in state ? state.data.active?.revision_id : undefined);
  const versions = useResource<Revision[]>(access, state && "data" in state && !active ? "/config/versions" : null, refresh);
  const show = (id: number, applied: boolean) => <CurrentRevision access={access} id={id} refresh={refresh}
    deployment={deployment} applied={applied}>{children}</CurrentRevision>;
  return <Data resource={state}>{() => active ? show(active, true) : <Data resource={versions}>{(items) =>
    items[0] ? show(items[0].id, false) : <ResourceState state="empty" message="Crie uma configuração SIP inicial." />
  }</Data>}</Data>;
}

type Relay = {
  role: "primary" | "standard"; observed: boolean;
  interfaces: { name: string; address: string; port_pool: { min: number; max: number } | null }[] | null;
};

function RelayInventory({ access, refresh }: { access: Access; refresh: number }) {
  const sample = useResource<Relay[]>(access, "/media/relays", refresh);
  return <Data resource={sample}>{(relays) => <DataTable label="Faixas RTP observadas" rows={relays} rowKey={(relay) => relay.role}
    columns={[
      { id: "relay", label: "Instância", cell: (relay) => relay.role === "standard" ? "Standard" : "Relay primário" },
      { id: "state", label: "Observação", cell: (relay) => relay.observed ? "NG respondeu" : "Indisponível" },
      { id: "interfaces", label: "Interfaces e portas RTP", cell: (relay) => relay.interfaces?.length
        ? <ul>{relay.interfaces.map((entry) => <li key={entry.name + "/" + entry.address}>
          {entry.name} · {entry.address} · {entry.port_pool
            ? `${entry.port_pool.min}–${entry.port_pool.max}` : "Faixa não observada"}
        </li>)}</ul> : "—" },
    ]} />}</Data>;
}

export default function VoipSettings(page: Page) {
  return <div className="v2-shared stack">
    <Panel title="Modo de operação global">
      <VoipRevision {...page}>{(revision, deployment, applied) =>
        <ModeEditor key={revision.id} access={page.access} revision={revision} canEdit={page.canEdit}
          deployment={deployment} applied={applied} />
      }</VoipRevision>
    </Panel>
    <Panel title="Instâncias de mídia">
      <RelayInventory access={page.access} refresh={page.refresh} />
      <p><a href="#/media">Consultar o estado operacional dos relays</a></p>
      <p className="muted">Faixas RTP, endereços e interfaces pertencem a cada instância. A revisão SIP não altera esses recursos.</p>
    </Panel>
  </div>;
}
