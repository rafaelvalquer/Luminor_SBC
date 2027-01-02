import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type Revision } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import { hasRC2Media, isNapVoipProfile, type MediaProfile, type Profile } from "../../../src/routing-v2-model";
import { RouteRevisionReview, useRouteDeployment } from "../../../src/routing-v2-review";
import { Button, Field, Select } from "../design/controls";
import { DataTable, Notice, Panel, ResourceState } from "../design/operations";
import { projectArtifact } from "./artifact";
import { record, type ProfileRevision } from "./profile";
import { VoipRevision } from "./voip-settings";

type Page = { access: Access; refresh: number; canEdit: boolean };
type Deployment = ReturnType<typeof useRouteDeployment>;
type Editor = { base: string; copy: boolean };
const mediaTypes = [{ value: "rtp", label: "RTP" }, { value: "sdes", label: "SRTP (SDES)" }] as const;
const tones = [
  { value: "rtp", label: "RFC 4733" }, { value: "off", label: "Desativado" },
  { value: "caller", label: "SIP INFO na origem" }, { value: "callee", label: "SIP INFO no destino" },
  { value: "sip_info_to_rtp", label: "SIP INFO → RFC 4733" },
  { value: "rtp_to_sip_info", label: "RFC 4733 → SIP INFO" },
] as const;
type Tone = typeof tones[number]["value"];

function currentTone(profile?: MediaProfile): Tone {
  if (profile?.telephone_event === false) return "off";
  if (profile?.dtmf_info_leg) return profile.dtmf_info_leg;
  if (profile?.sip_info_to_rtp) return "sip_info_to_rtp";
  return profile?.rtp_to_sip_info ? "rtp_to_sip_info" : "rtp";
}

function references(profile: Profile, name: string) {
  const trunks = profile.trunks.filter((trunk) => trunk.voip_profile === name).map((trunk) => trunk.id);
  const routes = (profile.routing_v2?.routes ?? []).filter((route) => route.media_profile === name).map((route) => route.id);
  const legacy = (profile.routes ?? []).flatMap((route, index) =>
    record(route).media_profile === name ? ["Legada " + (index + 1)] : []);
  const groups = Object.entries(profile.route_groups ?? {}).flatMap(([group, row]) =>
    row.members.flatMap((member) => record(member).media_profile === name ? [group + " / " + member.trunk] : []));
  return { trunks, routes: [...routes, ...legacy, ...groups] };
}

function codecList(value: FormDataEntryValue | null) {
  const list = String(value ?? "").split(",").map((codec) => codec.trim()).filter(Boolean);
  if (new Set(list).size !== list.length) throw new Error("Informe cada codec uma única vez.");
  return list;
}

function ProfileForm({ editor, revision, cancel, save, busy }: {
  editor: Editor; revision: ProfileRevision; cancel: () => void;
  save: (name: string, profile: MediaProfile) => Promise<void>; busy: boolean;
}) {
  const profiles = revision.profile.media_profiles ?? {};
  const base = profiles[editor.base];
  const fixed = Boolean(base?.transcode_to);
  const [caller, setCaller] = useState<MediaProfile["caller"]>(base?.caller ?? "rtp");
  const [callee, setCallee] = useState<MediaProfile["callee"]>(base?.callee ?? "rtp");
  const [tone, setTone] = useState<Tone>(currentTone(base));
  const [error, setError] = useState("");
  const [review, setReview] = useState<{ name: string; media: MediaProfile } | null>(null);
  const affected = references(revision.profile, editor.base);
  const usedByNaps = !editor.copy && affected.trunks.length > 0;
  function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (review) return;
    const data = new FormData(event.currentTarget);
    const name = editor.copy || !editor.base ? String(data.get("name") ?? "").trim() : editor.base;
    if (!/^[a-z][a-z0-9_-]{0,31}$/.test(name) || ((editor.copy || !editor.base) && Object.hasOwn(profiles, name))) {
      setError("Informe um nome único de até 32 caracteres, começando com uma letra minúscula.");
      return;
    }
    try {
      const allowed = fixed ? base?.allowed_codecs ?? [] : codecList(data.get("allowed"));
      const preferred = codecList(data.get("preferred"));
      if (preferred.some((codec) => !allowed.includes(codec))) throw new Error("Use apenas codecs permitidos na ordem de preferência.");
      const media: MediaProfile = { ...base, caller, callee };
      if (tone !== currentTone(base)) {
        delete media.dtmf_info_leg;
        delete media.sip_info_to_rtp;
        delete media.rtp_to_sip_info;
        media.telephone_event = tone !== "off";
        if (tone === "caller" || tone === "callee") media.dtmf_info_leg = tone;
        if (tone === "sip_info_to_rtp") media.sip_info_to_rtp = true;
        if (tone === "rtp_to_sip_info") media.rtp_to_sip_info = true;
      }
      if (allowed.length) media.allowed_codecs = allowed;
      else delete media.allowed_codecs;
      if (preferred.length) media.preferred_codecs = preferred;
      else delete media.preferred_codecs;
      if (usedByNaps && !isNapVoipProfile(media)) {
        setError("As NAPs vinculadas exigem RTP nas duas pontas, codecs explícitos e DTMF padrão. Copie o perfil para usar outra política em uma rota.");
        return;
      }
      setError("");
      setReview({ name, media });
    } catch (failure) {
      setError(errorMessage(failure));
    }
  }
  return <form className="stack" onSubmit={preview}>
    {editor.copy || !editor.base
      ? <Field label="Nome do perfil" name="name" maxLength={32} required readOnly={!!review} />
      : <p><strong>{editor.base}</strong></p>}
    {!editor.copy && editor.base && <>
      <p>NAPs vinculadas: {affected.trunks.join(", ") || "nenhuma"}</p>
      <p>Rotas e membros vinculados: {affected.routes.join(", ") || "nenhum"}</p>
    </>}
    <div className="v2-trunk-grid">
      <Select label="Transporte RTP na origem" options={mediaTypes} value={caller} onChange={setCaller} disabled={fixed || !!review} />
      <Select label="Transporte RTP no destino" options={mediaTypes} value={callee} onChange={setCallee} disabled={fixed || !!review} />
      <Select label="Formato DTMF" options={tones} value={tone} onChange={setTone} disabled={fixed || !!review} />
      <Field label="Codecs permitidos" name="allowed" defaultValue={base?.allowed_codecs?.join(", ")} readOnly={fixed || !!review}
        hint="Separe por vírgula. Uma lista vazia mantém a negociação padrão da rota." />
      <Field label="Ordem de preferência" name="preferred" defaultValue={base?.preferred_codecs?.join(", ")} readOnly={!!review}
        hint="Informe os codecs permitidos na ordem desejada, separados por vírgula." />
    </div>
    {usedByNaps && <p>O perfil está associado a NAPs. Para aplicar SRTP ou outro formato DTMF a uma rota, copie o perfil.</p>}
    {fixed && <p>A política legada de conversão para {base?.transcode_to} será preservada.</p>}
    {error && <Notice tone="danger">{error}</Notice>}
    {review && <p>Confirme a proposta para o perfil <strong>{review.name}</strong>. A mudança entra como rascunho da revisão.</p>}
    <div className="route-actions">
      <Button onClick={cancel} disabled={busy}>Cancelar</Button>
      {review ? <><Button onClick={() => setReview(null)} disabled={busy}>Voltar</Button>
        <Button tone="primary" busy={busy} onClick={() => void save(review.name, review.media)}>Criar rascunho</Button></>
        : <Button type="submit" tone="primary">Revisar perfil</Button>}
    </div>
  </form>;
}

function Profiles({ access, canEdit, revision, deployment }: {
  access: Access; canEdit: boolean; revision: ProfileRevision; deployment: Deployment;
}) {
  const profiles = Object.entries(revision.profile.media_profiles ?? {});
  const [editor, setEditor] = useState<Editor | null>(null);
  const [saved, setSaved] = useState<{ item: Revision; generation: number } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const operation = useRef<AbortController | null>(null);
  useEffect(() => () => operation.current?.abort(), []);

  async function save(name: string, profile: MediaProfile) {
    if (!canEdit || operation.current || deployment.checking || deployment.pollError) return;
    setError("");
    setBusy(true);
    const controller = new AbortController();
    operation.current = controller;
    const generation = deployment.active?.id ?? 0;
    try {
      const item = await request<Revision>("/config/drafts", {
        method: "POST", token: access.token, signal: controller.signal, validationDetails: true,
        body: { description: `Perfil VoIP ${name} a partir da revisão #${revision.id}`,
          profile: { ...revision.profile, media_profiles: { ...revision.profile.media_profiles, [name]: profile } } },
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
  const open = (value: Editor) => { setError(""); setEditor(value); };
  if (saved) return <RouteRevisionReview access={access} base={revision.id} target={saved.item} deployment={deployment}
    rc2Draft={hasRC2Media(revision.profile)} projectArtifact={projectArtifact} sourceGeneration={saved.generation} />;
  return <div className="stack">
    <p>Revisão #{revision.id} · Modo {revision.profile.voip_mode === "pass_through" ? "Pass-through" :
      revision.profile.voip_mode === "bridge" ? "Bridge" : revision.profile.voip_mode === "transcoding" ? "Transcoding sob demanda" : "por rota"}</p>
    {!editor && canEdit && <Button tone="primary" onClick={() => open({ base: "", copy: false })}>Adicionar perfil</Button>}
    {editor && <ProfileForm key={editor.base + String(editor.copy)} revision={revision} editor={editor} busy={busy}
      cancel={() => { setError(""); setEditor(null); }} save={save} />}
    {error && <Notice tone="danger">{error}</Notice>}
    {!profiles.length ? <ResourceState state="empty" message="Nenhum perfil VoIP cadastrado." /> :
      <DataTable label="Perfis VoIP" rows={profiles} rowKey={([name]) => name} columns={[
        { id: "name", label: "Nome", cell: ([name]) => name },
        { id: "codecs", label: "Codecs permitidos", cell: ([, media]) => media.allowed_codecs?.join(", ") || "Negociação da rota" },
        { id: "use", label: "Uso", cell: ([name, media]) => {
          const { trunks, routes } = references(revision.profile, name);
          return <>{trunks.length} NAPs · {routes.length} rotas ou membros
            {isNapVoipProfile(media) && " · Disponível na NAP"}</>;
        } },
        ...(canEdit && !editor ? [{ id: "edit", label: "Ações", cell: ([name]: [string, MediaProfile]) =>
          <div className="route-actions"><Button onClick={() => open({ base: name, copy: false })}>Editar {name}</Button>
            <Button onClick={() => open({ base: name, copy: true })}>Copiar {name}</Button></div>,
        }] : []),
      ]} />}
  </div>;
}

export default function VoipProfiles(page: Page) {
  return <div className="v2-shared"><Panel title="Perfis cadastrados">
    <VoipRevision {...page}>{(revision, deployment) =>
      <Profiles key={revision.id} access={page.access} canEdit={page.canEdit} revision={revision} deployment={deployment} />
    }</VoipRevision>
  </Panel></div>;
}
