import { useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request } from "../../../src/api";
import type { Access } from "../../../src/resources";
import { Button, Check, Field } from "../design/controls";
import { Notice } from "../design/operations";

type Registration = {
  available: boolean;
  configured: boolean;
  enabled?: boolean;
  user?: string;
  auth_user?: string;
  expiry?: number;
  status: string;
  reason?: string;
};

const unavailable = "A leitura do registro SIP está indisponível.";
const reasons: Record<string, string> = {
  not_provisioned: "O serviço de registro SIP ainda não foi provisionado neste SBC.",
  runtime_unavailable: "O OpenSIPS está indisponível para consultar o registro.",
  unsupported_trunk: "O registro está disponível para trunks de saída UDP aplicados.",
};
const statusLabels: Record<string, string> = {
  registered: "Registrado",
  pending: "Aguardando confirmação do registrador",
  registering: "Registrando",
  authenticating: "Autenticando",
  not_registered: "Sem registro ativo",
  unregistered: "Sem registro ativo",
  not_configured: "Sem credenciais cadastradas",
  disabled: "Desabilitado",
  unregistering: "Encerrando o registro",
  timeout: "Tempo de resposta excedido",
  register_timeout: "Tempo de resposta excedido",
  auth_failed: "Credenciais recusadas",
  wrong_credentials: "Credenciais recusadas",
  failed: "Falha no registro",
  error: "Falha no registro",
  registrar_error: "Falha no registrador remoto",
  internal_error: "Falha no registro",
  unavailable: "Indisponível",
  unknown: "Estado indisponível",
};

export type NewRegistration = { user: string; auth_user: string; password: string; expiry: number };

export function readNewRegistration(fields: FormData): NewRegistration | undefined {
  if (!fields.has("registration_send")) return undefined;
  const user = String(fields.get("registration_user") ?? "").trim();
  const authUser = String(fields.get("registration_auth_user") ?? "").trim();
  const password = String(fields.get("registration_password") ?? "");
  const expiry = Number(fields.get("registration_expiry"));
  if (!/^[A-Za-z0-9_.+~\-]{1,64}$/.test(user) || !/^[!-~]{1,64}$/.test(authUser) ||
      !/^[ -~]{1,64}$/.test(password) || !Number.isInteger(expiry) || expiry < 60 || expiry > 3600) {
    throw new Error("Confira os usuários, a senha e a expiração do registro SIP, de 60 a 3.600 segundos.");
  }
  return { user, auth_user: authUser, password, expiry };
}

export function NewRegistrationFields({ form }: { form: string }) {
  const [enabled, setEnabled] = useState(false);
  return <div className="stack">
    <Check name="registration_send" form={form} label="Enviar registro" checked={enabled}
      onChange={(event) => setEnabled(event.target.checked)} />
    {enabled && <>
      <Field name="registration_user" form={form} label="Usuário" maxLength={64} required />
      <Field name="registration_auth_user" form={form} label="Usuário de autorização" maxLength={64} required />
      <Field name="registration_password" form={form} label="Senha" type="password" autoComplete="new-password" maxLength={64} required />
      <Field name="registration_expiry" form={form} label="Expiração em segundos" type="number" min={60} max={3600}
        defaultValue={300} required />
      <p className="muted">Mantenha esta página aberta até a publicação. O registro será enviado depois que a revisão estiver aplicada.</p>
    </>}
  </div>;
}

function publicRegistration(response: Registration): Registration {
  const { available, configured, enabled, user, auth_user, expiry, status, reason } = response;
  return { available, configured, enabled, user, auth_user, expiry, status, reason };
}

function getStatus(data: Registration) {
  if (!data.available) return "Indisponível";
  if (!data.configured) return "Sem credenciais cadastradas";
  const status = String(data.status ?? "").toLowerCase().replace(/[- ]/g, "_").replace(/_state$/, "");
  return Object.hasOwn(statusLabels, status) ? statusLabels[status] : "Estado indisponível";
}

export function TrunkRegistration({ access, trunkID, canEdit }: {
  access: Access; trunkID: string; canEdit: boolean;
}) {
  const { token, expire } = access;
  const path = "/sip/trunks/" + encodeURIComponent(trunkID) + "/registration";
  const [data, setData] = useState<Registration | null>(null);
  const [readError, setReadError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [uncertain, setUncertain] = useState(false);
  const [editing, setEditing] = useState(false);
  const [send, setSend] = useState(true);
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const writer = useRef<AbortController | null>(null);

  useEffect(() => () => writer.current?.abort(), []);
  useEffect(() => {
    if (editing) return;
    const controller = new AbortController();
    let next: number | undefined;
    async function refresh() {
      try {
        const response = await request<Registration>(path, { token, signal: controller.signal });
        if (!controller.signal.aborted) {
          setData(publicRegistration(response));
          setReadError("");
        }
      } catch (error) {
        if (controller.signal.aborted) return;
        if (error instanceof APIError && error.status === 401) {
          expire();
          return;
        }
        setReadError(unavailable);
      }
      if (!controller.signal.aborted) next = window.setTimeout(refresh, 5000);
    }
    void refresh();
    return () => {
      controller.abort();
      window.clearTimeout(next);
    };
  }, [editing, expire, path, token]);

  function cancel() {
    setEditing(false);
    setSaveError("");
  }

  async function apply(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (writer.current || !data?.available || !canEdit) return;
    const fields = new FormData(event.currentTarget);
    const user = String(fields.get("user") ?? "").trim();
    const authUser = String(fields.get("auth_user") ?? "").trim();
    const secret = String(fields.get("password") ?? "");
    const expiry = Number(fields.get("expiry"));
    if (!/^[A-Za-z0-9_.+~\-]{1,64}$/.test(user) || !/^[!-~]{1,64}$/.test(authUser)) {
      setSaveError("Informe um usuário SIP válido e um usuário de autorização sem espaços.");
      return;
    }
    if ((!data.configured || secret) && !/^[ -~]{1,64}$/.test(secret)) {
      setSaveError("Informe uma senha de 1 a 64 caracteres ASCII imprimíveis.");
      return;
    }
    if (!Number.isInteger(expiry) || expiry < 60 || expiry > 3600) {
      setSaveError("Informe uma expiração entre 60 e 3.600 segundos.");
      return;
    }

    setSaveError("");
    setSaved(false);
    setSaving(true);
    const controller = new AbortController();
    writer.current = controller;
    const passwordField = event.currentTarget.elements.namedItem("password");
    if (passwordField instanceof HTMLInputElement) passwordField.value = "";
    try {
      await request<unknown>(path, {
        method: "PUT", token, signal: controller.signal, timeoutMs: 40_000,
        body: { user, auth_user: authUser, expiry, ...(typeof data.enabled === "boolean" ? { enabled: send } : {}),
          ...(secret ? { password: secret } : {}) },
      });
      if (!controller.signal.aborted) {
        setData(null);
        setSaved(true);
        setEditing(false);
      }
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof APIError && error.status === 401) expire();
      else if (error instanceof APIError && error.status === 409) {
        setSaveError("A configuração aplicada mudou. Confira o trunk e tente novamente.");
      } else if (!(error instanceof APIError) || error.status === 408 || error.status >= 500) {
        setUncertain(true);
        setData(null);
        setEditing(false);
      } else {
        setSaveError("Não foi possível aplicar o registro SIP. Confira os dados e a disponibilidade do serviço.");
      }
    } finally {
      writer.current = null;
      if (!controller.signal.aborted) setSaving(false);
    }
  }

  const uncertaintyNotice = uncertain && <Notice tone="info">
    A resposta da aplicação não foi confirmada. Confira o estado consultado novamente no OpenSIPS antes de editar.
  </Notice>;
  if (readError || !data) return <div className="stack">
    {uncertaintyNotice}
    {readError ? <Notice tone="info">{readError}</Notice> : <p className="muted" role="status">
      {saved ? "Configuração enviada. Consultando o OpenSIPS…" : "Consultando registro SIP…"}
    </p>}
  </div>;
  const reason = data.reason && Object.hasOwn(reasons, data.reason) ? reasons[data.reason] : unavailable;

  return <div className="stack">
    {uncertaintyNotice}
    <p role="status">{getStatus(data)}</p>
    {!data.available && <Notice tone="info">{reason}</Notice>}
    {data.available && data.configured && !editing && <dl className="v2-details">
      <div><dt>Usuário</dt><dd>{data.user}</dd></div>
      <div><dt>Usuário de autorização</dt><dd>{data.auth_user}</dd></div>
      <div><dt>Expiração</dt><dd>{data.expiry} segundos</dd></div>
    </dl>}
    {canEdit && data.available && !editing && <div>
      <Button tone="primary" onClick={() => { setSaved(false); setUncertain(false); setSend(data.enabled !== false); setEditing(true); }}>
        {data.configured ? "Editar registro SIP" : "Configurar registro SIP"}
      </Button>
    </div>}
    {canEdit && editing && data.available && <form className="stack" autoComplete="off" onSubmit={apply}>
      <p className="muted">Ao aplicar, o OpenSIPS usa as credenciais neste trunk da revisão aplicada.</p>
      {typeof data.enabled === "boolean" && <Check label="Enviar registro" checked={send}
        onChange={(event) => setSend(event.target.checked)} />}
      <Field name="user" label="Usuário" defaultValue={data.user ?? ""} maxLength={64} required readOnly={data.configured}
        hint={data.configured ? "O usuário SIP identifica o registro existente." : undefined} />
      <Field name="auth_user" label="Usuário de autorização" defaultValue={data.auth_user ?? ""} maxLength={64} required />
      <Field name="password" label="Senha" type="password" autoComplete="new-password"
        maxLength={64} required={!data.configured}
        hint={data.configured ? "Deixe em branco para manter a senha atual." : undefined} />
      <Field name="expiry" label="Expiração em segundos" type="number" min={60} max={3600} step={1}
        defaultValue={data.expiry ?? 300} required />
      {saveError && <Notice tone="danger">{saveError}</Notice>}
      <div className="inline">
        <Button disabled={saving} onClick={cancel}>Cancelar</Button>
        <Button type="submit" tone="primary" busy={saving}>Aplicar registro SIP</Button>
      </div>
    </form>}
  </div>;
}
