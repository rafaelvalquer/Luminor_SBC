import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type Revision } from "../../../src/api";
import { errorMessage, type Access } from "../../../src/resources";
import type { Profile } from "../../../src/routing-v2-model";
import { Button, Field } from "../design/controls";
import { Notice } from "../design/operations";
import { record, type ProfileRevision } from "./profile";

type Trunk = Profile["trunks"][number];
type Changes = { address: string; port: number; max_sessions?: number; max_caps?: number };

function privateIPv4(address: string) {
  const octets = address.split(".");
  if (octets.length !== 4 || octets.some((value) => !/^(?:0|[1-9][0-9]{0,2})$/.test(value) || Number(value) > 255)) return false;
  const [network, subnet] = octets.map(Number);
  return network === 10 || (network === 172 && subnet >= 16 && subnet <= 31) || (network === 192 && subnet === 168);
}

export function TrunkDraft({ access, revision, trunk }: { access: Access; revision: ProfileRevision; trunk: Trunk }) {
  const original = record(trunk);
  const [proposed, setProposed] = useState<Changes | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const data = new FormData(event.currentTarget);
    const address = String(data.get("address") ?? "").trim();
    if (!privateIPv4(address)) {
      setError("Informe um endereço IPv4 privado para o trunk.");
      return;
    }
    const port = Number(data.get("port"));
    if (!Number.isInteger(port) || port < 1024 || port > 65535) {
      setError("Informe uma porta entre 1024 e 65535.");
      return;
    }
    const changes: Changes = { address, port };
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
    setProposed(changes);
  }

  async function save() {
    if (!proposed || active.current) return;
    const controller = new AbortController();
    active.current = controller;
    setBusy(true);
    setError("");
    const trunks = revision.profile.trunks.map((item) => {
      if (item.id !== trunk.id) return item;
      const updated = { ...item, ...proposed };
      if (item.direction === "inbound") {
        if (proposed.max_sessions === undefined) delete updated.max_sessions;
        if (proposed.max_caps === undefined) delete updated.max_caps;
      }
      return updated;
    });
    try {
      const saved = await request<Revision>("/config/drafts", { token: access.token, method: "POST", signal: controller.signal,
        body: { description: `Trunk ${trunk.id} a partir da revisão #${revision.id}`, profile: { ...revision.profile, trunks } },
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
      <Field label="IPv4 privado" name="address" defaultValue={String(original.address ?? "")} maxLength={15} required />
      <Field label="Porta configurada" name="port" type="number" min={1024} max={65535}
        defaultValue={String(original.port ?? "")} required />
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
      <dl className="v2-details"><div><dt>Endereço e porta</dt><dd>{proposed.address}:{proposed.port}</dd></div>
        {trunk.direction === "inbound" && <>
          <div><dt>Limite de sessões</dt><dd>{proposed.max_sessions ?? "Sem limite configurado"}</dd></div>
          <div><dt>Limite de CPS</dt><dd>{proposed.max_caps ?? "Sem limite configurado"}</dd></div>
        </>}
      </dl>
      <div className="inline"><Button disabled={busy} onClick={() => setProposed(null)}>Voltar</Button>
        <Button tone="primary" busy={busy} onClick={() => void save()}>{busy ? "Salvando…" : "Criar rascunho"}</Button></div>
    </div>}
  </div>;
}
