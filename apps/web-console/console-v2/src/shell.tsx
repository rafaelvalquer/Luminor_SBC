import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import { request, type EngineReport, type Session } from "../../src/api";
import { Breadcrumbs, Button, ThemeControl } from "./design/controls";
import { DataTable, Panel, ResourceState, Status } from "./design/operations";
import type { Theme } from "./design/theme";
import { Dashboard } from "./dashboard/dashboard";
import { useSample } from "./dashboard/collectors";
import { Brand } from "./session";
import { PageBoundary } from "./page-boundary";

const pages = {
  overview: { title: "Visão geral", group: "Operação", icon: "overview" },
  network: { title: "Rede", group: "Configuração", icon: "network" },
  configuration: { title: "Configuração SIP", group: "Configuração", icon: "config" },
  routing: { title: "Gerenciador de rotas", group: "Configuração", icon: "routing" },
  simulation: { title: "Simulação e cabeçalhos", group: "Configuração", icon: "simulation" },
  calls: { title: "Chamadas e CDRs", group: "Monitoramento", icon: "network" },
  ladder: { title: "SIP Ladder", group: "Monitoramento", icon: "routing" },
  health: { title: "Health Intelligence", group: "Monitoramento", icon: "health" },
  media: { title: "Mídia e transcoding", group: "Monitoramento", icon: "simulation" },
  resources: { title: "Recursos do sistema", group: "Monitoramento", icon: "config" },
  reports: { title: "Relatórios", group: "Monitoramento", icon: "history" },
  "packet-capture": { title: "Packet Capture", group: "Diagnóstico", icon: "network" },
  history: { title: "Histórico de configuração", group: "Administração", icon: "history" },
  wizard: { title: "Configuração inicial", group: "Administração", icon: "config" },
  users: { title: "Usuários e permissões", group: "Administração", icon: "network" },
  settings: { title: "Preferências", group: "Administração", icon: "config" },
  help: { title: "Ajuda", group: "Suporte", icon: "help" },
} as const;
type Page = keyof typeof pages;
const ids = Object.keys(pages) as Page[];
const groups = [...new Set(ids.map((id) => pages[id].group))];
const roleLabels: Record<string, string> = { admin: "Administrador", operator: "Operador", viewer: "Consulta" };
const unitLabels: Record<string, string> = {
  "luminor-sbc-signaling.service": "OpenSIPS", "luminor-sbc-media.service": "RTPengine",
};
const Network = lazy(() => import("./configuration/views").then(({ Network }) => ({ default: Network })));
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

function readPage(role: string): Page {
  const id = window.location.hash.slice(2);
  return window.location.hash.startsWith("#/") && ids.includes(id as Page) && enabled(id as Page, role) ? id as Page : "overview";
}

function collectEngineStatus(token: string, signal: AbortSignal) {
  return request<EngineReport>("/system/status", { token, signal });
}

function Summary({ engines }: { engines: ReturnType<typeof useSample<EngineReport>> }) {
  const report = engines.points.at(-1)?.data;
  if (!report || engines.status !== "ready") return <ResourceState state={engines.status === "ready" ? "unavailable" : engines.status}
    message={engines.status === "unauthorized" ? "Seu papel não tem permissão para esta operação." : undefined} />;
  return <DataTable label="Estado de OpenSIPS e RTPengine" rows={report.units} rowKey={(unit) => unit.unit} columns={[
    { id: "unit", label: "Serviço", cell: (unit) => unitLabels[unit.unit] ?? unit.unit },
    { id: "state", label: "Processo", cell: (unit) => unit.active_state ?? "Desconhecido" },
    { id: "sub", label: "Estado reportado", cell: (unit) => unit.sub_state ?? "Desconhecido" },
  ]} />;
}

export function Shell({ session, expire, signOut, theme, setTheme }: {
  session: Session; expire: () => void; signOut: () => void; theme: Theme; setTheme: (theme: Theme) => void;
}) {
  const [page, setPage] = useState(() => readPage(session.user.role));
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const access = useMemo(() => ({ token: session.access_token, expire }), [session.access_token, expire]);
  const engines = useSample(access, collectEngineStatus, refresh);
  const heading = useRef<HTMLHeadingElement>(null);
  const focusOnChange = useRef(false);

  useEffect(() => {
    function navigate() {
      if (!window.location.hash || window.location.hash.startsWith("#/")) {
        focusOnChange.current = true;
        setPage(readPage(session.user.role));
        setMobileOpen(false);
      }
    }
    window.addEventListener("hashchange", navigate);
    return () => window.removeEventListener("hashchange", navigate);
  }, [session.user.role]);

  useEffect(() => {
    if (focusOnChange.current) {
      heading.current?.focus();
      focusOnChange.current = false;
    }
  }, [page]);

  const condition = engines.status === "ready" ? engines.points.at(-1)?.data.healthy === true ? "success" : "warning" : "unknown";
  const visiblePages = ids.filter((id) => enabled(id, session.user.role));

  return <div className={collapsed ? "v2-shell v2-shell--collapsed" : "v2-shell"}>
    <a className="v2-skip" href="#console-main">Pular para o conteúdo</a>
    <header className="v2-topbar">
      <div className="inline">
        <Button className="v2-mobile-toggle" aria-expanded={mobileOpen} aria-controls="console-nav"
          onClick={() => setMobileOpen(!mobileOpen)}>Menu</Button>
        <Button className="v2-desktop-toggle" aria-expanded={!collapsed} aria-controls="console-nav"
          onClick={() => setCollapsed(!collapsed)}>{collapsed ? "Expandir menu" : "Recolher menu"}</Button>
        <span className="v2-environment">Prévia</span>
        <span className="muted">Nó local</span>
        <Status tone={condition}>{condition === "success" ? "Operacional" : condition === "warning" ? "Degradado" : "Estado desconhecido"}</Status>
      </div>
      <div className="inline v2-user">
        <div><strong>{session.user.username}</strong><small>{roleLabels[session.user.role] ?? session.user.role}</small></div>
        <ThemeControl theme={theme} onChange={setTheme} />
        <Button onClick={signOut}>Sair</Button>
      </div>
    </header>
    <aside className={mobileOpen ? "v2-sidebar v2-sidebar--open" : "v2-sidebar"}>
      <a className="v2-brand-link" href="#/overview" aria-label="Luminor SBC, visão geral"><Brand /></a>
      <nav id="console-nav" aria-label="Console administrativo">
        {groups.filter((group) => visiblePages.some((id) => pages[id].group === group)).map((group) => <section key={group} aria-label={group}>
          <p>{group}</p>
          <ul>{visiblePages.filter((id) => pages[id].group === group).map((id) => <li key={id}>
            <a href={`#/${id}`} aria-current={page === id ? "page" : undefined} aria-label={pages[id].title}
              onClick={() => {
                if (page === id && mobileOpen) { setMobileOpen(false); heading.current?.focus(); }
              }}>
              <span aria-hidden="true" className={`v2-nav-symbol v2-nav-symbol--${pages[id].icon}`} />
              <span>{pages[id].title}</span>
            </a>
          </li>)}</ul>
        </section>)}
      </nav>
    </aside>
    <main className="v2-workspace stack" id="console-main" tabIndex={-1}>
      <Breadcrumbs items={[{ label: "Console", href: "#/overview" }, { label: pages[page].title }]} />
      <div className="v2-page-heading">
        <h1 ref={heading} tabIndex={-1}>{pages[page].title}</h1>
        {!["help", "routing", "simulation", "wizard", "settings", "reports"].includes(page) &&
          <Button onClick={() => setRefresh((value) => value + 1)}>Atualizar</Button>}
      </div>
      <PageBoundary key={page}><Suspense fallback={<ResourceState state="loading" />}>
        {page === "overview" && <Dashboard access={access} refresh={refresh} role={session.user.role}
          engineStatus={<Summary engines={engines} />} />}
        {page === "network" && <Network access={access} refresh={refresh} />}
        {page === "configuration" && <Configuration access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "routing" && <Routing access={access} refresh={refresh} canEdit={session.user.role === "admin"} />}
        {page === "simulation" && <SimulationPage access={access} />}
        {page === "calls" && <Calls access={access} refresh={refresh} />}
        {page === "ladder" && <Ladder access={access} refresh={refresh} />}
        {page === "health" && <Health access={access} refresh={refresh} />}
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
