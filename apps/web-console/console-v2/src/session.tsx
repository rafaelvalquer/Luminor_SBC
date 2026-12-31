import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { APIError, request, type Session } from "../../src/api";
import { errorMessage } from "../../src/resources";
import { Button, Field, ThemeControl } from "./design/controls";
import { Notice } from "./design/operations";
import type { Theme } from "./design/theme";

export function Brand() {
  return <span className="v2-brand"><span className="v2-brand-mark" aria-hidden="true">
    <svg viewBox="0 0 32 32" width="32" height="32" fill="none" stroke="currentColor" strokeWidth="3.6" strokeLinecap="round">
      <path d="M6 8v17h18M12 5v14h14M18 10v3h8" />
    </svg></span>
    <span>Luminor <strong>SBC</strong></span></span>;
}

export function useSession() {
  const [session, setSession] = useState<Session | null>(null);
  const [notice, setNotice] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const expire = useCallback(() => {
    setSession(null);
    setNotice("Sua sessão expirou. Entre novamente.");
  }, []);
  useEffect(() => {
    if (!session) return;
    const expires = Date.parse(session.expires_at);
    const timer = window.setTimeout(expire, Number.isFinite(expires) ? Math.max(0, expires - Date.now()) : 0);
    return () => window.clearTimeout(timer);
  }, [session, expire]);

  function open(next: Session) {
    setNotice("");
    setSession(next);
  }

  async function signOut() {
    if (!session || signingOut) return;
    setSigningOut(true);
    setSession(null);
    try {
      await request<void>("/auth/logout", { token: session.access_token, method: "POST" });
      setNotice("Sessão encerrada.");
    } catch (error) {
      setNotice(error instanceof APIError && error.status === 401 ? "Sua sessão expirou." :
        "Sessão local encerrada. A API não confirmou a revogação.");
    } finally {
      setSigningOut(false);
    }
  }

  return { session, notice, expire, open, signingOut, signOut };
}

export function Login({ open, notice, theme, setTheme }: {
  open: (session: Session) => void; notice: string; theme: Theme; setTheme: (theme: Theme) => void;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const otp = String(values.get("otp") ?? "");
    const activationCode = String(values.get("activation_code") ?? "").trim();
    const controller = new AbortController();
    active.current = controller;
    setPending(true);
    setError("");
    try {
      const session = await request<Session>("/auth/login", {
        method: "POST", signal: controller.signal,
        body: {
          username: String(values.get("username") ?? ""), password: String(values.get("password") ?? ""),
          ...(otp ? { otp } : {}),
          ...(activationCode ? { activation_code: activationCode } : {}),
        },
      });
      if (!controller.signal.aborted) open(session);
    } catch (error) {
      if (controller.signal.aborted) return;
      setError(errorMessage(error));
      (form.elements.namedItem("password") as HTMLInputElement).value = "";
      (form.elements.namedItem("otp") as HTMLInputElement).value = "";
      (form.elements.namedItem("activation_code") as HTMLInputElement).value = "";
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return <main className="v2-login">
    <section className="v2-login-card stack" aria-labelledby="v2-login-title">
      <header><Brand /><ThemeControl theme={theme} onChange={setTheme} /></header>
      <h1 id="v2-login-title">Acessar o console</h1>
      {notice && <Notice>{notice}</Notice>}
      <form onSubmit={submit} aria-busy={pending}>
        <fieldset className="stack" disabled={pending}>
          <Field label="Usuário" name="username" autoComplete="username" maxLength={128} required />
          <Field label="Senha" name="password" type="password" autoComplete="current-password" maxLength={512} required />
          <Field label="Código TOTP" hint="Se ativado na sua conta" name="otp" inputMode="numeric"
            autoComplete="one-time-code" pattern="[0-9]{6}" maxLength={6} />
          <details>
            <summary>Primeiro acesso</summary>
            <Field label="Código de ativação" hint="Use o código entregue na instalação."
              name="activation_code" type="password" autoComplete="off" maxLength={64} />
          </details>
          {error && <Notice tone="danger">{error}</Notice>}
          <Button type="submit" tone="primary" busy={pending}>{pending ? "Entrando…" : "Entrar"}</Button>
        </fieldset>
      </form>
    </section>
  </main>;
}

export function InitialPassword({ session, open, expire, signOut, theme, setTheme }: {
  session: Session; open: (session: Session) => void; expire: () => void; signOut: () => Promise<void>;
  theme: Theme; setTheme: (theme: Theme) => void;
}) {
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (active.current) return;
    const form = event.currentTarget;
    const values = new FormData(form);
    const password = String(values.get("password") ?? "");
    if (password !== values.get("confirm_password")) {
      setError("As senhas informadas precisam ser iguais.");
      return;
    }
    const length = new TextEncoder().encode(password).length;
    if (length < 15 || length > 256) {
      setError("A nova senha deve ter de 15 a 256 bytes.");
      return;
    }
    const controller = new AbortController();
    active.current = controller;
    setError("");
    setPending(true);
    try {
      const updated = await request<Session>("/auth/initial-password", {
        token: session.access_token, method: "POST", signal: controller.signal, body: { password },
      });
      if (!controller.signal.aborted) open(updated);
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (failure instanceof APIError && failure.status === 401) {
        expire();
      } else {
        setError(errorMessage(failure));
      }
    } finally {
      active.current = null;
      if (!controller.signal.aborted) setPending(false);
    }
  }

  return <main className="v2-login">
    <section className="v2-login-card stack" aria-labelledby="initial-password-title">
      <header><Brand /><ThemeControl theme={theme} onChange={setTheme} /></header>
      <h1 id="initial-password-title">Troque a senha inicial</h1>
      <p>Defina a senha do administrador para liberar o console.</p>
      <form onSubmit={submit} aria-busy={pending}>
        <fieldset className="stack" disabled={pending}>
          <Field label="Nova senha" name="password" type="password" autoComplete="new-password"
            hint="Use uma frase-senha longa. O mínimo é 15 bytes." maxLength={256} required />
          <Field label="Confirme a nova senha" name="confirm_password" type="password" autoComplete="new-password"
            maxLength={256} required />
          {error && <Notice tone="danger">{error}</Notice>}
          <Button type="submit" tone="primary" busy={pending}>{pending ? "Salvando…" : "Alterar senha"}</Button>
          <Button type="button" onClick={() => void signOut()}>Sair</Button>
        </fieldset>
      </form>
    </section>
  </main>;
}
