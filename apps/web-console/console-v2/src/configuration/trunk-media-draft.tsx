import { useState } from "react";
import type { MediaProfile, Profile } from "../../../src/routing-v2-model";
import { Field, Select } from "../design/controls";
import { type MediaAssignment } from "./trunk-resources";
import { record } from "./profile";

export type MediaChange = { route: MediaAssignment; name: string; copy?: MediaProfile };

const copyChoice = "__copy";
type RTP = MediaProfile["caller"];
type DTMF = "rtp" | "off" | "caller" | "callee" | "sip_info_to_rtp" | "rtp_to_sip_info";
const modes = [{ value: "rtp", label: "RTP" }, { value: "sdes", label: "SRTP (SDES)" }] as const;
const tones = [
  { value: "rtp", label: "RFC 4733" }, { value: "off", label: "Desabilitado" },
  { value: "caller", label: "SIP INFO na origem" }, { value: "callee", label: "SIP INFO no destino" },
  { value: "sip_info_to_rtp", label: "SIP INFO → RFC 4733" }, { value: "rtp_to_sip_info", label: "RFC 4733 → SIP INFO" },
] as const;

function dtmf(item: MediaProfile): DTMF {
  if (item.telephone_event === false) return "off";
  if (item.dtmf_info_leg) return item.dtmf_info_leg;
  if (item.sip_info_to_rtp) return "sip_info_to_rtp";
  if (item.rtp_to_sip_info) return "rtp_to_sip_info";
  return "rtp";
}

function list(value: unknown) {
  return Array.isArray(value) ? value.join(", ") : "";
}

export function MediaDraftControl({ profile, assignments, form, change }: {
  profile: Profile; assignments: MediaAssignment[]; form: string;
  change: (read: ((data: FormData) => MediaChange | undefined) | undefined) => void;
}) {
  const [route, setRoute] = useState("");
  const [selection, setSelection] = useState("");
  const selected = assignments.find(({ key }) => key === route);
  const profiles = profile.media_profiles ?? {};
  const previous = selected?.media ? profiles[selected.media] : undefined;
  const options = Object.keys(profiles).map((value) => ({ value, label: value }));

  function selectMedia(value: string) {
    setSelection(value);
    if (!selected || !value || value === selected.media) {
      change(undefined);
    } else if (value === copyChoice) {
      if (!previous) return;
      change((data) => ({ route: selected, ...readCopy(previous, data, profiles) }));
    } else {
      change(() => ({ route: selected, name: value }));
    }
  }

  const editable = assignments.filter(({ group }) => !group);
  if (!editable.length || !options.length) return <p className="muted">
    A escolha do perfil para um grupo de saída permanece no <a href="#/routing">Gerenciador de rotas</a>.
    Cadastre uma rota direta que use este trunk para ajustar o perfil por aqui.
  </p>;
  return <section className="v2-trunk-grid" aria-label="Perfil de uma rota direta">
    <Select label="Rota direta para ajustar mídia" value={route} onChange={(next) => {
      setRoute(next);
      setSelection("");
      change(undefined);
    }} options={[{ value: "", label: "Manter as associações" }, ...editable.map(({ key, route, inbound, outbound }) =>
      ({ value: key, label: `${route} · ${inbound} → ${outbound}` }))]} />
    {selected && <>
      <Select label="Perfil da rota selecionada" value={selection} onChange={selectMedia}
        options={[{ value: "", label: selected.media ? "Manter " + selected.media : "Manter sem perfil explícito" }, ...options,
          ...(previous ? [{ value: copyChoice, label: "Criar cópia do perfil para esta rota" }] : [])]} />
      <p className="muted">A alteração vale para as duas pontas desta rota. O perfil original e as demais rotas continuam independentes.</p>
      {selection === copyChoice && previous && <CopyFields key={route} profile={previous} form={form} />}
    </>}
  </section>;
}

function CopyFields({ profile, form }: { profile: MediaProfile; form: string }) {
  const [caller, setCaller] = useState<RTP>(profile.caller);
  const [callee, setCallee] = useState<RTP>(profile.callee);
  const [tone, setTone] = useState<DTMF>(dtmf(profile));
  const fields = record(profile);
  return <>
    <Field label="Nome da cópia do perfil" name="napMediaName" maxLength={32} form={form} required />
    <Select label="Mídia na origem" options={modes} value={caller} onChange={setCaller} disabled={Boolean(fields.transcode_to)} />
    <Select label="Mídia no destino" options={modes} value={callee} onChange={setCallee} disabled={Boolean(fields.transcode_to)} />
    <Select label="Formato DTMF" options={tones} value={tone} onChange={setTone} disabled={Boolean(fields.transcode_to)} />
    <input type="hidden" name="napMediaCaller" value={caller} form={form} />
    <input type="hidden" name="napMediaCallee" value={callee} form={form} />
    <input type="hidden" name="napMediaDtmf" value={tone} form={form} />
    <Field label="Codecs permitidos" name="napMediaAllowed" defaultValue={list(fields.allowed_codecs)}
      form={form} readOnly={Boolean(fields.transcode_to)} hint="Separe os nomes por vírgula." />
    <Field label="Ordem de preferência dos codecs" name="napMediaPreferred" defaultValue={list(fields.preferred_codecs)}
      form={form} hint="Use codecs presentes na lista de permitidos, do primeiro ao último por preferência." />
    {Boolean(fields.transcode_to) && <p className="muted">A cópia mantém o codec alvo, o transporte e a política de transcodificação fixa.</p>}
  </>;
}

function parseCodecs(value: FormDataEntryValue | null) {
  const entries = String(value ?? "").split(",").map((item) => item.trim()).filter(Boolean);
  if (entries.length !== new Set(entries).size) throw new Error("Use cada codec uma única vez por lista.");
  return entries;
}

function readCopy(original: MediaProfile, data: FormData, profiles: Record<string, MediaProfile>) {
  const name = String(data.get("napMediaName") ?? "").trim();
  if (!/^[a-z][a-z0-9_-]{0,31}$/.test(name) || Object.hasOwn(profiles, name)) {
    throw new Error("Informe um nome único para o perfil de mídia, com até 32 caracteres minúsculos.");
  }
  const allowed = parseCodecs(data.get("napMediaAllowed"));
  const preferred = parseCodecs(data.get("napMediaPreferred"));
  if (preferred.some((codec) => !allowed.includes(codec))) {
    throw new Error("Inclua todos os codecs preferidos na lista de codecs permitidos.");
  }

  const copy: MediaProfile & Record<string, unknown> = { ...original };
  if (allowed.length) copy.allowed_codecs = allowed;
  else delete copy.allowed_codecs;
  if (preferred.length) copy.preferred_codecs = preferred;
  else delete copy.preferred_codecs;

  if (!record(original).transcode_to) {
    copy.caller = data.get("napMediaCaller") === "sdes" ? "sdes" : "rtp";
    copy.callee = data.get("napMediaCallee") === "sdes" ? "sdes" : "rtp";
    const mode = data.get("napMediaDtmf");
    if (mode !== dtmf(original)) {
      delete copy.dtmf_info_leg;
      delete copy.sip_info_to_rtp;
      delete copy.rtp_to_sip_info;
      copy.telephone_event = mode !== "off";
      if (mode === "caller" || mode === "callee") copy.dtmf_info_leg = mode;
      if (mode === "sip_info_to_rtp") copy.sip_info_to_rtp = true;
      if (mode === "rtp_to_sip_info") copy.rtp_to_sip_info = true;
    }
  }
  return { name, copy };
}

export function applyMediaChange(profile: Profile, change: MediaChange | undefined): Profile {
  if (!change) return profile;
  const { route, name, copy } = change;
  const media = copy ? { ...profile, media_profiles: { ...profile.media_profiles, [name]: copy } } : profile;
  if (route.modern && media.routing_v2) {
    return { ...media, routing_v2: { ...media.routing_v2, routes: media.routing_v2.routes.map((item, index) =>
      index === route.routeIndex ? { ...item, media_profile: name } : item) } };
  }
  return { ...media, routes: media.routes?.map((item, index) =>
    index === route.routeIndex ? { ...item, media_profile: name } : item) };
}
