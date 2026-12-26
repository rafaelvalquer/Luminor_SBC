/// <reference types="vite/client" />
import { StrictMode, useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import {
  APIError, request, type EngineReport, type HeaderSimulation, type NetworkInventory, type Revision,
  type Session, type Simulation,
} from "./api";
import { Data, errorMessage, useResource, type Access } from "./resources";
import { MediaTelemetry } from "./media-telemetry";
import { SIPLadder } from "./sip-ladder";
import { CallIntelligence } from "./call-intelligence";
import { HealthIntelligence } from "./health-intelligence";
import { CompareRevisionHistory } from "./revision-comparison";
import { RoutingManager } from "./routing-v2-manager";
import { transcodingEngineLabels } from "./routing-v2-model";
import "./styles.css";

function Brand() {
  return <span className="brand"><span className="mark" aria-hidden="true">L</span><span>Luminor <strong>SBC</strong></span><small>Alpha</small></span>;
}

function SignIn({ open, notice }: { open: (session: Session) => void; notice: string }) {
  const [error, setError] = useState("");
  const [pending, setPending] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const values = new FormData(form);
    const otp = String(values.get("otp") ?? "");
    setError("");
    setPending(true);
    try {
      const session = await request<Session>("/auth/login", {
        method: "POST",
        body: {
          username: String(values.get("username") ?? ""),
          password: String(values.get("password") ?? ""),
          ...(otp ? { otp } : {}),
        },
      });
      open(session);
    } catch (error) {
      setError(errorMessage(error));
      (form.elements.namedItem("password") as HTMLInputElement).value = "";
      (form.elements.namedItem("otp") as HTMLInputElement).value = "";
    } finally {
      setPending(false);
    }
  }
  return (
    <main className="sign-in">
      <section className="signin-panel" aria-labelledby="signin-title">
        <Brand />
        <h1 id="signin-title">Acessar o console</h1>
        {notice && <p className="notice" role="status">{notice}</p>}
        <form onSubmit={submit} aria-busy={pending}>
          <fieldset disabled={pending}>
            <label>Usuário<input name="username" autoComplete="username" maxLength={128} required /></label>
            <label>Senha<input name="password" type="password" autoComplete="current-password" maxLength={512} required /></label>
            <label>Código TOTP <small>Se ativado na sua conta</small>
              <input name="otp" inputMode="numeric" pattern="[0-9]{6}" maxLength={6} autoComplete="one-time-code" />
            </label>
            {error && <p className="error" role="alert">{error}</p>}
            <button type="submit" className="primary">{pending ? "Entrando…" : "Entrar"}</button>
          </fieldset>
        </form>
      </section>
    </main>
  );
}

const engineNames: Record<string, string> = {
  "luminor-sbc-signaling.service": "OpenSIPS",
  "luminor-sbc-media.service": "RTPengine",
};

function Overview({ access, refresh, telemetry }: { access: Access; refresh: number; telemetry: boolean }) {
  const engines = useResource<EngineReport>(access, "/system/status", refresh);
  const sessions = useResource<{ calls: string[]; limit: number; limit_reached: boolean }>(access, "/media/sessions", refresh);
  return (
    <>
      <div className="cards">
        <section className="panel" aria-labelledby="health-title">
          <h2 id="health-title">Estado das engines</h2>
          <Data resource={engines}>{(engines) => (
            <>
              <span className={`status ${engines.healthy ? "good" : "bad"}`}>{engines.healthy ? "Operacional" : "Degradado"}</span>
              <dl>{engines.units.map((engine) => (
                <div key={engine.unit}>
                  <dt>{engineNames[engine.unit] ?? engine.unit}</dt>
                  <dd>{engine.active_state ?? "Indisponível"}{engine.sub_state ? ` / ${engine.sub_state}` : ""}</dd>
                </div>
              ))}</dl>
            </>
          )}</Data>
        </section>
        <section className="panel" aria-labelledby="sessions-title">
          <h2 id="sessions-title">Sessões de mídia</h2>
          <Data resource={sessions}>{(media) => (
            <>
              <p className="metric">{media.limit_reached ? "≥ " : ""}{media.calls.length}</p>
              {media.limit_reached && <p className="muted">Limite de listagem atingido. A contagem é parcial.</p>}
              {media.calls.length > 0 ? (
                <ul className="media-session-list" aria-label="Identificadores de sessão do RTPengine">
                  {media.calls.map((id) => <li key={id}><code>{id}</code></li>)}
                </ul>
              ) : <p className="muted">Nenhuma sessão de mídia listada.</p>}
            </>
          )}</Data>
        </section>
      </div>
      {telemetry && <MediaTelemetry access={access} />}
    </>
  );
}

const localDate = new Intl.DateTimeFormat("pt-BR", { dateStyle: "short", timeStyle: "short" });

function Network({ access, refresh }: { access: Access; refresh: number }) {
  const inventory = useResource<NetworkInventory>(access, "/network/interfaces", refresh);
  return (
    <section className="panel" aria-labelledby="interfaces-title">
      <h2 id="interfaces-title">Interfaces</h2>
      <Data resource={inventory}>{({ interfaces }) => (
        interfaces.length === 0 ? <p className="muted">Nenhuma interface foi retornada pelo Node Agent.</p> :
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Tabela de interfaces">
            <table>
              <thead><tr><th scope="col">Interface</th><th scope="col">MTU</th><th scope="col">MAC</th><th scope="col">Endereços</th><th scope="col">Flags</th></tr></thead>
              <tbody>{interfaces.map((entry) => (
                <tr key={entry.index}>
                  <th scope="row"><code>{entry.name}</code></th><td>{entry.mtu}</td>
                  <td><code>{entry.hardware_address || "—"}</code></td>
                  <td>{entry.addresses.length ? <ul className="addresses">{entry.addresses.map((ip) => (
                    <li key={`${ip.address}/${ip.prefix_length}`}><code>{ip.address}/{ip.prefix_length}</code></li>
                  ))}</ul> : "—"}</td>
                  <td>{entry.flags.length ? entry.flags.join(", ") : "—"}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
      )}</Data>
    </section>
  );
}

function Revisions({ access, refresh }: { access: Access; refresh: number }) {
  const [before, setBefore] = useState<number[]>([]);
  const cursor = before.at(-1);
  const revisions = useResource<Revision[]>(access, `/config/versions${cursor ? `?before=${cursor}` : ""}`, refresh);
  return (
    <section className="panel" aria-labelledby="history-title">
      <h2 id="history-title">Histórico de configuração</h2>
      <Data resource={revisions}>{(revisions) => (
        revisions.length === 0 ? <p className="muted">Nenhuma revisão nesta página.</p> : <>
          <div className="table-scroll" tabIndex={0} role="region" aria-label="Tabela de revisões">
            <table>
              <thead><tr><th scope="col">Revisão</th><th scope="col">Descrição</th><th scope="col">Criada em</th><th scope="col">SHA-256 do perfil</th></tr></thead>
              <tbody>{revisions.map((revision) => (
                <tr key={revision.id}><th scope="row">#{revision.id}</th><td>{revision.description}</td>
                  <td>{localDate.format(new Date(revision.created_at))}</td>
                  <td><code title={revision.profile_sha256}>{revision.profile_sha256.slice(0, 12)}…</code></td></tr>
              ))}</tbody>
            </table>
          </div>
          <CompareRevisionHistory key={cursor ?? 0} access={access} revisions={revisions} />
        </>
      )}</Data>
      <div className="pagination">
        <button type="button" disabled={!before.length} onClick={() => setBefore(before.slice(0, -1))}>Anteriores</button>
        <button type="button" disabled={!revisions || !("data" in revisions) || revisions.data.length !== 50} onClick={() => {
          if (revisions && "data" in revisions) {
            const last = revisions.data.at(-1);
            if (last) setBefore([...before, last.id]);
          }
        }}>Mais antigas</button>
      </div>
    </section>
  );
}

const simulationModes = {
  route: "Seleção de rota",
  invite: "HMR de INVITE inicial",
  response: "HMR de resposta ao INVITE",
};
type SimulationMode = keyof typeof simulationModes;
type SimulationResult = { route: Simulation } | { headers: HeaderSimulation } | { error: string; details?: string[] };

const maxSIPPreviewBytes = 65535;

function HeaderPreview({ revision_id, decision }: HeaderSimulation) {
  const changes = [
    { title: "Cabeçalhos adicionados", entries: decision.added },
    { title: "Cabeçalhos alterados", entries: decision.changed },
    { title: "Cabeçalhos removidos", entries: decision.removed },
  ].filter(({ entries }) => entries.length > 0);
  return (
    <>
      <h3>Prévia HMR da revisão #{revision_id}</h3>
      <div className="sip-comparison">
        <section>
          <h4 id="sip-original-title">Mensagem original</h4>
          <pre tabIndex={0} role="region" aria-labelledby="sip-original-title">{decision.original}</pre>
        </section>
        <section>
          <h4 id="sip-preview-title">Mensagem resultante</h4>
          <pre tabIndex={0} role="region" aria-labelledby="sip-preview-title">{decision.result}</pre>
        </section>
      </div>
      {changes.length === 0 && <p>Nenhum cabeçalho alterado.</p>}
      {changes.map(({ title, entries }) => (
        <div className="header-changes" key={title}>
          <h4>{title}</h4>
          <ul>{entries.map(({ header, before, after, rule }) => (
            <li key={header}>
              <strong><code>{header}</code></strong>
              <dl className="decision">
                {before.length > 0 && <div><dt>Antes</dt><dd><code>{before.join("\n")}</code></dd></div>}
                {after.length > 0 && <div><dt>Depois</dt><dd><code>{after.join("\n")}</code></dd></div>}
                {rule && <div><dt>Regra</dt><dd><code>{rule}</code></dd></div>}
              </dl>
            </li>
          ))}</ul>
        </div>
      ))}
      <dl className="decision preview-metadata">
        {decision.status_mapping && (
          <div><dt>Código SIP</dt><dd><code>{decision.status_mapping.before} → {decision.status_mapping.after}</code></dd></div>
        )}
        <div><dt>SHA-256 do perfil</dt><dd><code>{decision.profile_sha256}</code></dd></div>
        <div><dt>SHA-256 do OpenSIPS</dt><dd><code>{decision.artifact_sha256}</code></dd></div>
      </dl>
    </>
  );
}

function RouteSimulator({ token, expire }: Access) {
  const [mode, setMode] = useState<SimulationMode>("route");
  const [pending, setPending] = useState(false);
  const [result, setResult] = useState<SimulationResult | null>(null);
  const pastedMessage = useRef<string | null>(null);
  const active = useRef<AbortController | null>(null);
  useEffect(() => () => active.current?.abort(), []);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = new FormData(event.currentTarget);
    const revision = Number(form.get("revision_id"));
    if (!Number.isSafeInteger(revision) || revision < 1) {
      setResult({ error: "Informe um ID de revisão válido." });
      return;
    }
    const revisionInput = { revision_id: revision, inbound: String(form.get("inbound")) };
    const number = String(form.get("number") ?? "");
    const callerNumber = String(form.get("number_a") ?? "");
    const callID = String(form.get("call_id") ?? "");
    const editorValue = String(form.get("message") ?? "");
    const pasted = pastedMessage.current;
    // A textarea usa LF. Preserve os bytes da mensagem colada enquanto ela estiver intacta.
    const message = pasted?.replace(/\r\n?/g, "\n") === editorValue ? pasted : editorValue;
    if (mode !== "route" && new TextEncoder().encode(message).length > maxSIPPreviewBytes) {
      setResult({ error: "A mensagem SIP excede o limite de 65.535 bytes em UTF-8." });
      return;
    }
    const controller = new AbortController();
    active.current?.abort();
    active.current = controller;
    setPending(true);
    setResult(null);
    try {
      const options = { method: "POST" as const, token, signal: controller.signal };
      const result = mode === "route"
        ? { route: await request<Simulation>("/routing/simulate", { ...options, body: { ...revisionInput, number } }) }
        : { headers: await request<HeaderSimulation>("/routing/simulate-headers", {
          ...options,
          body: { ...revisionInput, message, ...(mode === "response" ? { number } : {}),
            ...(callerNumber ? { number_a: callerNumber } : {}), ...(callID ? { call_id: callID } : {}) },
          validationDetails: true,
        }) };
      if (!controller.signal.aborted) setResult(result);
    } catch (error) {
      if (controller.signal.aborted) return;
      if (error instanceof APIError && error.status === 401) expire();
      else setResult({ error: errorMessage(error), details: error instanceof APIError ? error.details : undefined });
    } finally {
      if (!controller.signal.aborted) setPending(false);
    }
  }
  return (
    <section className="panel" aria-labelledby="simulator-title">
      <h2 id="simulator-title">Simular por revisão</h2>
      <form onSubmit={submit} aria-busy={pending}>
        <fieldset disabled={pending} className="simulation">
          <label className="simulation-mode">Tipo de simulação
            <select name="mode" value={mode} onChange={(event) => {
              setMode(event.currentTarget.value as SimulationMode);
              pastedMessage.current = null;
              setResult(null);
            }}>
              {Object.entries(simulationModes).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
            </select>
          </label>
          <label>Revisão<input name="revision_id" inputMode="numeric" pattern="[1-9][0-9]*" maxLength={16} required /></label>
          <label>Trunk de ingresso<input name="inbound" pattern={"[a-z][a-z0-9_\\-]*"} maxLength={32} required /></label>
          {mode !== "invite" && (
            <label key={`number-${mode}`}>{mode === "response" ? "Número recebido no INVITE" : "Número recebido"}
              <input name="number" inputMode="tel" maxLength={40} required />
            </label>
          )}
          {routingV2Enabled && mode === "response" && <>
            <label>Número A original para revisão V2<input name="number_a" inputMode="tel" maxLength={40} /></label>
            <label>Call-ID de ingresso para grupo ponderado<input name="call_id" maxLength={255} /></label>
          </>}
          {mode !== "route" && (
            <label className="sip-message" key={`message-${mode}`}>Mensagem SIP
              <textarea name="message" rows={9} spellCheck={false} autoCapitalize="off" required onPaste={(event) => {
                const editor = event.currentTarget;
                pastedMessage.current = editor.selectionStart === 0 && editor.selectionEnd === editor.value.length
                  ? event.clipboardData.getData("text/plain") : null;
              }} />
            </label>
          )}
          <button className={mode === "route" ? "primary" : "primary preview-submit"} type="submit">
            {pending ? "Simulando…" : mode === "route" ? "Simular" : "Gerar prévia"}
          </button>
        </fieldset>
      </form>
      <div aria-live="polite">
        {pending && <p className="muted simulation-result">Simulando…</p>}
        {result && <div className="simulation-result">
          {"error" in result && <div className="error" role="alert">
            <p>{result.error}</p>
            {!!result.details?.length && <ul>{result.details.map((detail, index) => <li key={index}>{detail}</li>)}</ul>}
          </div>}
          {"headers" in result && <HeaderPreview {...result.headers} />}
          {"route" in result && <RouteDecision {...result.route} />}
        </div>}
      </div>
    </section>
  );
}

function RouteDecision({ decision, revision_id }: Simulation) {
  return (
    <>
      <h3>Resultado da revisão #{revision_id}</h3>
      {decision.selected ? (
        <dl className="decision">
          <div><dt>Numeração</dt><dd><code>{decision.original_number} → {decision.normalized_number}</code></dd></div>
          {decision.ingress_normalization?.e164 && (
            <div><dt>Número E.164</dt><dd><code>{decision.ingress_normalization.e164}</code></dd></div>
          )}
          {decision.ingress_normalization && !decision.ingress_normalization.e164 &&
              decision.original_number !== decision.ingress_normalization.number && (
            <div><dt>Após remover separadores</dt><dd><code>{decision.ingress_normalization.number}</code></dd></div>
          )}
          {decision.selected.manipulation?.replace_prefix && (
            <div><dt>Substituição de prefixo</dt><dd>{decision.selected.manipulation.applied ? (
              <code>{decision.selected.manipulation.replace_prefix.from} → {decision.selected.manipulation.replace_prefix.to}</code>
            ) : <>Prefixo <code>{decision.selected.manipulation.replace_prefix.from}</code> ausente</>}</dd></div>
          )}
          {decision.selected.manipulation?.regex_replace && (
            <div><dt>Substituição por regex</dt><dd>
              <code>{decision.selected.manipulation.regex_replace.pattern} → {decision.selected.manipulation.regex_replace.replacement}</code>
              {!decision.selected.manipulation.applied && <span> (sem correspondência)</span>}
            </dd></div>
          )}
          <div><dt>Trunk de saída</dt><dd>{decision.selected.outbound}</dd></div>
          <div><dt>Destino SIP</dt><dd><code>{decision.selected.uri}</code></dd></div>
          {decision.requested_transcoding_engine && <div><dt>Engine solicitada</dt>
            <dd>{transcodingEngineLabels[decision.requested_transcoding_engine]}</dd></div>}
          {decision.selected.call_direction && <div><dt>Direção comercial</dt><dd>{decision.selected.call_direction}</dd></div>}
        </dl>
      ) : <p role="status">Nenhuma rota corresponde a este número.</p>}
      <p className="muted">Simulação da configuração. Capacidade e disponibilidade em tempo real não são avaliadas.</p>
    </>
  );
}

const routingV2Enabled = import.meta.env.VITE_ROUTING_V2 === "1";
const pages = {
  overview: "Visão geral", network: "Rede", revisions: "Revisões", routing: "Simulador de rotas", sipLadder: "SIP Ladder", callIntelligence: "Call Intelligence", healthIntelligence: "Health Intelligence",
  ...(routingV2Enabled ? { routingV2: "Gerenciador de rotas" } : {}),
};
type Page = keyof typeof pages;

function Console({ session, expire, signOut, signingOut }: {
  session: Session; expire: () => void; signOut: () => void; signingOut: boolean;
}) {
  const [page, setPage] = useState<Page>("overview");
  const [refresh, setRefresh] = useState(0);
  const title = useRef<HTMLHeadingElement>(null);
  const access = { token: session.access_token, expire };
  const canViewLadder = session.user.role === "admin" || session.user.role === "operator";
  return (
    <div className="layout">
      <a className="skip" href="#conteudo">Pular para o conteúdo</a>
      <aside className="sidebar">
        <Brand />
        <nav aria-label="Console administrativo">
          {(Object.keys(pages) as Page[]).filter((item) => (item !== "sipLadder" && item !== "callIntelligence") || canViewLadder).map((item) => (
            <button key={item} type="button" aria-current={page === item ? "page" : undefined}
              onClick={() => { setPage(item); title.current?.focus(); }}>{pages[item]}</button>
          ))}
        </nav>
      </aside>
      <header className="topbar">
        <div className="identity"><strong>{session.user.username}</strong><span>{session.user.role}</span></div>
        <button type="button" disabled={signingOut} onClick={signOut}>{signingOut ? "Encerrando…" : "Sair"}</button>
      </header>
      <main id="conteudo" className="workspace">
        <div className="page-title">
          <h1 ref={title} tabIndex={-1}>{pages[page]}</h1>
          {page !== "routing" && page !== "routingV2" &&
            <button type="button" onClick={() => setRefresh(refresh + 1)}>Atualizar</button>}
        </div>
        {page === "overview" && <Overview access={access} refresh={refresh}
          telemetry={!signingOut && (session.user.role === "admin" || session.user.role === "operator")} />}
        {page === "network" && <Network access={access} refresh={refresh} />}
        {page === "revisions" && <Revisions access={access} refresh={refresh} />}
        {page === "routing" && <RouteSimulator {...access} />}
        {page === "sipLadder" && canViewLadder && <SIPLadder access={access} refresh={refresh} />}
        {page === "callIntelligence" && canViewLadder && <CallIntelligence access={access} refresh={refresh} />}
        {page === "healthIntelligence" && <HealthIntelligence access={access} refresh={refresh} />}
        {routingV2Enabled && page === "routingV2" && <RoutingManager access={access} canEdit={session.user.role === "admin"} />}
      </main>
    </div>
  );
}

function App() {
  const [session, setSession] = useState<Session | null>(null);
  const [notice, setNotice] = useState("");
  const [signingOut, setSigningOut] = useState(false);
  const expire = useCallback(() => {
    setSession(null);
    setNotice("Sua sessão expirou. Entre novamente.");
  }, []);
  useEffect(() => {
    if (!session) return;
    const timer = window.setTimeout(expire, Math.max(0, new Date(session.expires_at).getTime() - Date.now()));
    return () => window.clearTimeout(timer);
  }, [session, expire]);

  async function signOut() {
    if (!session) return;
    setSigningOut(true);
    try {
      await request<void>("/auth/logout", { token: session.access_token, method: "POST" });
      setNotice("Sessão encerrada.");
    } catch (error) {
      setNotice(error instanceof APIError && error.status === 401
        ? "Sua sessão expirou." : "A sessão local foi encerrada. A revogação na API não foi confirmada.");
    } finally {
      setSession(null);
      setSigningOut(false);
    }
  }
  if (signingOut && !session) return <main className="sign-in" role="status">Encerrando a sessão…</main>;
  return session ? <Console session={session} expire={expire} signOut={signOut} signingOut={signingOut} /> :
    <SignIn open={(newSession) => { setNotice(""); setSession(newSession); }} notice={notice} />;
}

const root = document.getElementById("root");
if (root) createRoot(root).render(<StrictMode><App /></StrictMode>);
