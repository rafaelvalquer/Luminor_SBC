import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { request, type EngineReport, type Session } from "../../src/api";
import { Icon } from "./design/icon";
import { Button, ThemeControl } from "./design/controls";
import { Panel, ResourceState, Status } from "./design/operations";
import type { Theme } from "./design/theme";
import { Dashboard } from "./dashboard/dashboard";
import { collectOverview, sampleIntervalMs } from "./dashboard/overview-data";
import { useSample } from "./dashboard/collectors";
import { Brand } from "./session";
import { PageBoundary } from "./page-boundary";

const pages = {
  overview: { title: "Visão geral", group: "Operação" },
  calls: { title: "Chamadas e CDRs", group: "Operação" },
  health: { title: "Health Intelligence", group: "Operação" },
  network: { title: "Rede", group: "Configuração" },
  voip: { title: "Configurações VoIP", group: "Configuração" },
  "sip-listeners": { title: "Listeners SIP", group: "Configuração" },
  "voip-profiles": { title: "Perfis VoIP", group: "Configuração" },
  configuration: { title: "SIP Trunks", group: "Configuração" },
  routing: { title: "Gerenciador de rotas", group: "Configuração" },
  simulation: { title: "Simulação e cabeçalhos", group: "Configuração" },
  media: { title: "Mídia e transcoding", group: "Monitoramento" },
  resources: { title: "Recursos do sistema", group: "Monitoramento" },
  reports: { title: "Relatórios", group: "Monitoramento" },
  ladder: { title: "SIP Ladder", group: "Diagnóstico" },
  "packet-capture": { title: "Packet Capture", group: "Diagnóstico" },
  history: { title: "Histórico de configuração", group: "Administração" },
  wizard: { title: "Configuração inicial", group: "Administração" },
  users: { title: "Usuários e permissões", group: "Administração" },
  settings: { title: "Preferências", group: "Administração" },
  help: { title: "Ajuda", group: "Administração" },
} as const;
type Page = keyof typeof pages;
const ids = Object.keys(pages) as Page[];
const groups = [...new Set(ids.map((id) => pages[id].group))];
const roleLabels: Record<string, string> = { admin: "Administrador", operator: "Operador", viewer: "Consulta" };
const Network = lazy(() => import("./configuration/network").then(({ Network }) => ({ default: Network })));
const VoipSettings = lazy(() => import("./configuration/voip-settings"));
const VoipProfiles = lazy(() => import("./configuration/voip-profiles"));
const SIPListeners = lazy(() => import("./configuration/sip-listeners").then(({ SIPListeners }) => ({ default: SIPListeners })));
const Configuration = lazy(() => import("./configuration/views").then(({ Configuration }) => ({ default: Configuration })));
const Routing = lazy(() => import("./configuration/views").then(({ Routing }) => ({ default: Routing })));
const SimulationPage = lazy(() => import("./configuration/simulation").then(({ SimulationPage }) => ({ default: SimulationPage })));
const Calls = lazy(() => import("./monitoring/pages").then(({ Calls }) => ({ default: Calls })));
const Ladder = lazy(() => import("./monitoring/pages").then(({ Ladder }) => ({ default: Ladder })));
const Health = lazy(() => import("./monitoring/pages").then(({ Health }) => ({ default: Health })));
const Media = lazy(() => import("./monitoring/pages").then(({ Media }) => ({ default: Media })));
const Resources = lazy(() => import("./monitoring/pages").then(({ Resources }) => ({ default: Resources })));
const History = lazy(() => import("./monitoring/history").then(({ History }) => ({ default: History })));
const Wizard = lazy(() => import("./admin/wizard").then(({ Wizard }) => ({ default: Wizard })));
const Reports = lazy(() => import("./admin/reports").then(({ Reports }) => ({ default: Reports })));
const Users = lazy(() => import("./admin/users").then(({ Users }) => ({ default: Users })));
const PacketCapture = lazy(() => import("./diagnostics/packet-capture").then(({ PacketCapture }) => ({ default: PacketCapture })));

function enabled(id: Page, role: string) {
  if (id === "wizard" || id === "users" || id === "packet-capture") return role === "admin";
  return id === "overview" || id === "help" || id === "health" || id === "settings" || role === "admin" || role === "operator";
}

function normalize(text: string) {
  return text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();
}

function readPage(role: string) {
  const location = window.location.hash.slice(2);
  const trunkEditor = /^configuration\/trunks\/(new|edit\/[a-z][a-z0-9_-]{0,31})$/.exec(location)?.[1];
  const id = trunkEditor ? "configuration" : location;
  const known = window.location.hash.startsWith("#/") && ids.includes(id as Page);
  const denied = known && !enabled(id as Page, role);
  return { page: known && !denied ? id as Page : "overview" as const, denied, trunkEditor };
}

async function collectEngineStatus(token: string, signal: AbortSignal) {
  const result = await request<EngineReport>("/system/status", { token, signal });
  if (typeof result.healthy !== "boolean" || !Array.isArray(result.units)) throw new Error("Estado inválido");
  return result;
}

export function Shell({ session, expire, signOut, theme, setTheme }: {
  session: Session; expire: () => void; signOut: () => void; theme: Theme; setTheme: (theme: Theme) => void;
}) {
  const [{ page, denied, trunkEditor }, setPage] = useState(() => readPage(session.user.role));
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [query, setQuery] = useState("");
  const menu = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  const [refresh, setRefresh] = useState(0);
  const access = useMemo(() => ({ token: session.access_token, expire }), [session.access_token, expire]);
  const inOverview = page === "overview";
  const overview = useSample(access, collectOverview, refresh, inOverview, sampleIntervalMs, 1);
  const engines = useSample(access, collectEngineStatus, refresh, !inOverview);
  const heading = useRef<HTMLHeadingElement>(null);
  const focusOnChange = useRef(false);

  useEffect(() => {
    function navigate() {
      if (!window.location.hash || window.location.hash.startsWith("#/")) {
        focusOnChange.current = true;
        setPage(readPage(session.user.role));
        setMobileOpen(false);
        setQuery("");
      }
    }
    function shortcut(event: KeyboardEvent) {
      if (document.querySelector("dialog[open]")) return;
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        if (window.matchMedia("(max-width: 760px)").matches) setMobileOpen(true);
        setCollapsed(false);
        requestAnimationFrame(() => search.current?.select());
      }
    }
    window.addEventListener("keydown", shortcut);
    window.addEventListener("hashchange", navigate);
    return () => { window.removeEventListener("hashchange", navigate); window.removeEventListener("keydown", shortcut); };
  }, [session.user.role]);

  useEffect(() => {
    if (focusOnChange.current) {
      heading.current?.focus();
      focusOnChange.current = false;
    }
  }, [page, denied, trunkEditor]);

  const overviewReport = overview.points.at(-1)?.data;
  const overviewHealth = overviewReport?.health ?? [];
  const condition = inOverview ?
    (overview.status !== "ready" ? "unknown" :
      overviewHealth.some(({ health }) => health === "degraded" || health === "unavailable") ? "warning" :
        overviewHealth.length > 0 && overviewHealth.every(({ health }) => health === "healthy" || health === "disabled") ? "success" : "unknown") :
    engines.status === "ready" ? engines.points.at(-1)?.data.healthy === true ? "success" : "warning" : "unknown";
  const received = inOverview ? overviewReport?.sampled_at : engines.points.at(-1)?.observed;
  const visiblePages = ids.filter((id) => enabled(id, session.user.role) &&
    normalize([pages[id].title, pages[id].group, id === "configuration" ? "trunks perfis listeners" : "",
      id === "calls" ? "call intelligence pernas sip" : "", id === "health" ? "saúde incidentes" : "", id === "packet-capture" ? "pcap captura" : ""].join(" ")).includes(normalize(query)));

  return <div className={collapsed ? "v2-shell v2-shell--collapsed" : "v2-shell"}>
    <a className="v2-skip" href="#console-main">Pular para o conteúdo</a>
    <header className="v2-topbar">
      <div className="inline">
        <button className="v2-button v2-mobile-toggle" ref={menu} aria-expanded={mobileOpen} aria-controls="console-nav"
          onClick={() => {
            setMobileOpen(!mobileOpen);
            if (!mobileOpen) requestAnimationFrame(() => search.current?.focus());
          }}>Menu</button>
        <Button className="v2-desktop-toggle" aria-expanded={!collapsed} aria-controls="console-nav"
          title={collapsed ? "Expandir menu" : "Recolher menu"} aria-label={collapsed ? "Expandir menu" : "Recolher menu"}
          onClick={() => { setCollapsed(!collapsed); setQuery(""); }}><Icon name="toggle" /></Button>
        <span className="muted">Serviços do nó</span>
        <Status tone={condition}>{condition === "success" ? "Operacional" : condition === "warning" ? "Degradado" : "Estado desconhecido"}</Status>
        {received && <time title="Horário da última coleta" dateTime={received}>{new Date(received).toLocaleTimeString("pt-BR")}</time>}
      </div>
      <div className="inline v2-user">
        <span className="v2-avatar" aria-hidden="true">{session.user.username.slice(0, 2).toUpperCase()}</span>
        <div><strong>{session.user.username}</strong><small>{roleLabels[session.user.role] ?? session.user.role}</small></div>
        <ThemeControl theme={theme} onChange={setTheme} />
        <Button onClick={signOut}><Icon name="exit" />Sair</Button>
      </div>
    </header>
    <aside onKeyDown={(event) => {
      if (event.key === "Escape") {
        setQuery("");
        if (mobileOpen) { setMobileOpen(false); menu.current?.focus(); }
        else search.current?.focus();
      }
    }} className={mobileOpen ? "v2-sidebar v2-sidebar--open" : "v2-sidebar"}>
      <a className="v2-brand-link" href="#/overview" onClick={() => { setQuery(""); setMobileOpen(false); }} aria-label="Luminor SBC, visão geral"><Brand /></a>
      <nav id="console-nav" aria-label="Console administrativo">
        <label className="v2-nav-search"><Icon name="search" />
          <input ref={search} type="search" aria-label="Buscar no menu" placeholder="Buscar no menu" value={query}
            onChange={(event) => setQuery(event.target.value)} onKeyDown={(event) => {
              if (event.key === "Enter" && visiblePages.length) {
                window.location.hash = "#/" + visiblePages[0];
                setQuery(""); setMobileOpen(false);
                if (visiblePages[0] === page) heading.current?.focus();
              }
            }} />
          {!query && <kbd>Ctrl K</kbd>}
        </label>
        {!visiblePages.length && <p role="status">Nenhuma tela encontrada</p>}
        {groups.filter((group) => visiblePages.some((id) => pages[id].group === group)).map((group) => <section key={group} aria-label={group}>
          <p>{group}</p>
          <ul>{visiblePages.filter((id) => pages[id].group === group).map((id) => <li key={id}>
            <a href={`#/${id}`} aria-current={page === id ? "page" : undefined} aria-label={pages[id].title} title={pages[id].title}
              onClick={() => {
                setQuery("");
                if (page === id) { setMobileOpen(false); heading.current?.focus(); }
              }}>
              <Icon name={id} />
              <span>{pages[id].title}</span>
            </a>
          </li>)}</ul>
        </section>)}
      </nav>
    </aside>
    <main className="v2-workspace stack" id="console-main" tabIndex={-1}>
      {page !== "overview" && page !== "health" && <div className="v2-page-heading">
        <div><p className="v2-section-label">{pages[page].group}</p>
          <h1 ref={heading} tabIndex={-1}>{pages[page].title}</h1></div>
        {!["help", "routing", "simulation", "wizard", "settings", "reports"].includes(page) &&
          <Button onClick={() => setRefresh((value) => value + 1)}><Icon name="refresh" />Atualizar</Button>}
      </div>}
      {denied && <ResourceState state="unauthorized" message="Seu papel não permite abrir a página solicitada." />}
      <PageBoundary key={page}><Suspense fallback={<ResourceState state="loading" />}>
        {page === "overview" && <Dashboard sample={overview} headingRef={heading}
          canConfigure={enabled("configuration", session.user.role)} onRefresh={() => setRefresh((value) => value + 1)} />}
        {page === "network" && <Network access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "voip" && <VoipSettings access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "voip-profiles" && <VoipProfiles access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "sip-listeners" && <SIPListeners access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "configuration" && <Configuration access={access} refresh={refresh} canEdit={session.user.role === "admin"} editorPath={trunkEditor} />}
        {page === "routing" && <Routing access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "simulation" && <SimulationPage access={access} />}
        {page === "calls" && <Calls access={access} refresh={refresh} />}
        {page === "ladder" && <Ladder access={access} refresh={refresh} />}
        {page === "health" && <Health access={access} refresh={refresh} headingRef={heading}
          onRefresh={() => setRefresh((value) => value + 1)} />}
        {page === "media" && <Media access={access} refresh={refresh} />}
        {page === "resources" && <Resources access={access} refresh={refresh} />}
        {page === "history" && <History access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "wizard" && <Wizard access={access} />}
        {page === "reports" && <Reports access={access} />}
        {page === "users" && <Users access={access} refresh={refresh} />}
        {page === "packet-capture" && <PacketCapture access={access} refresh={refresh} username={session.user.username} />}
      </Suspense></PageBoundary>
      {page === "settings" && <Panel title="Aparência da estação">
        <ThemeControl theme={theme} onChange={setTheme} />
        <p className="muted">Idioma da interface: Português (Brasil).</p>
      </Panel>}
      {page === "help" && <Panel title="Operação do console">
        <p>Use Atualizar para consultar novamente o estado das engines. A Management API aplica as permissões da sua conta.</p>
        <dl className="v2-details">
          <div><dt>Revisões</dt><dd>Confira a revisão aplicada antes de comparar configurações ou solicitar uma restauração.</dd></div>
          <div><dt>Dados desatualizados</dt><dd>Use o horário da última medição para interpretar a condição de coleta.</dd></div>
          <div><dt>Acesso</dt><dd>Sua sessão fica na memória da página. Ao recarregar, entre novamente.</dd></div>
        </dl>
      </Panel>}
    </main>
  </div>;
}
