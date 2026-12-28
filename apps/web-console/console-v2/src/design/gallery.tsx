import { useState } from "react";
import { createRoot } from "react-dom/client";
import { Breadcrumbs, Button, Check, Confirm, DateRange, Dropdown, Field, Modal, Pagination, Tabs,
  ThemeControl, Tooltip } from "./controls";
import { CodeEditor, DataTable, Diff, Gauge, HealthStatus, MetricCard, Notice, Panel, ResourceState,
  SIPMessage, Stale, Status, Timeline } from "./operations";
import { useTheme } from "./theme";
import "./tokens.css";
import "./components.css";
import "./gallery.css";

const services = [{ name: "OpenSIPS", process: "Ativo", status: "Operacional" },
  { name: "RTPengine", process: "Ativo", status: "Desconhecido" }];

function Gallery() {
  const { theme, setTheme } = useTheme();
  const [tab, setTab] = useState<"current" | "history">("current");
  const [opened, setOpened] = useState<"confirm" | "drawer" | null>(null);
  const [toast, setToast] = useState(false);
  const [range, setRange] = useState({ from: "2026-12-01", to: "2026-12-14" });
  const [code, setCode] = useState("v=0\ns=Luminor SBC");
  const [page, setPage] = useState(1);

  return <main className="v2-gallery stack">
    <Breadcrumbs items={[{ label: "Preview", href: "/" }, { label: "Design System" }]} />
    <header className="v2-gallery-title"><div><h1>Design System</h1><p className="muted">Amostras de desenvolvimento</p></div>
      <ThemeControl theme={theme} onChange={setTheme} /></header>
    <div className="v2-gallery-grid">
      <MetricCard label="Sessões de mídia" value="—" description="Sem conexão com a Management API" />
      <Panel title="Capacidade de referência"><Gauge label="Sessões" value={42} max={100} display="42 / 100" /></Panel>
      <Panel title="Idade da medição"><Stale observedAt="2026-12-14T14:00:00Z" /></Panel>
    </div>
    <div className="v2-gallery-grid">
      <Panel title="Controles">
        <Field label="Nome do trunk" defaultValue="PBX" hint="Nome exibido aos operadores" />
        <Field label="Porta SIP" defaultValue="0" error="Informe uma porta entre 1 e 65535." />
        <Check label="Ativo" defaultChecked /><Check label="Coleta automática" toggle />
        <Dropdown label="Opções"><Button onClick={() => setOpened("drawer")}>Ver detalhes</Button></Dropdown>
        <DateRange {...range} onChange={(from, to) => setRange({ from, to })} />
        <div className="inline"><Button tone="primary" onClick={() => setOpened("drawer")}>Abrir detalhes</Button>
          <Button tone="danger" onClick={() => setOpened("confirm")}>Reverter revisão</Button>
          <Tooltip label="Escopo">Amostra de desenvolvimento</Tooltip></div>
        {toast && <Notice tone="success">Confirmação registrada.</Notice>}
      </Panel>
      <Panel title="Serviços">
        <Tabs label="Observação dos serviços" selected={tab} onSelect={setTab} items={[
          { id: "current", label: "Atual", content: <ul className="v2-gallery-services">{services.map((service) =>
            <HealthStatus key={service.name} name={service.name} process={service.process}
              functional={<Status tone={service.name === "OpenSIPS" ? "success" : "unknown"}>{service.status}</Status>} />)}</ul> },
          { id: "history", label: "Histórico", content: <Timeline entries={[
            { id: "start", time: "2026-12-14T14:00:00Z", title: "Observação recebida", tone: "success" },
            { id: "gap", time: "2026-12-14T14:00:30Z", title: "Lacuna de observação", tone: "warning" },
          ]} /> },
        ]} />
        <DataTable label="Serviços de referência" rowKey={(row) => row.name} rows={services} columns={[
          { id: "name", label: "Serviço", cell: (row) => row.name },
          { id: "status", label: "Estado", cell: (row) => row.status },
        ]} />
        <Pagination previous={page > 1 ? () => setPage(page - 1) : undefined}
          next={page < 2 ? () => setPage(page + 1) : undefined}>Página {page}</Pagination>
      </Panel>
      <Panel title="Mensagens e revisões">
        <CodeEditor label="SDP de referência" value={code} onChange={setCode} />
        <SIPMessage label="Mensagem SIP" message={"INVITE sip:demo@example.invalid SIP/2.0\r\nAuthorization: Digest amostra=\"ocultar\"\r\n\r\n<script>exemplo</script>"} />
        <Diff before="transporte: UDP" after="transporte: TLS" />
      </Panel>
    </div>
    <div className="v2-gallery-grid">
      <Panel title="Consulta em curso"><ResourceState state="loading" /></Panel>
      <Panel title="Sem respostas"><ResourceState state="empty" message="A janela consultada não contém eventos." /></Panel>
      <Panel title="Permissão"><ResourceState state="unauthorized" /></Panel>
      <Panel title="Falha da API"><ResourceState state="unavailable" /></Panel>
    </div>
    {opened === "confirm" && <Confirm title="Reverter revisão" action="Confirmar reversão" close={() => setOpened(null)}
      confirm={() => { setOpened(null); setToast(true); }}><p>Confirme a operação de demonstração.</p></Confirm>}
    {opened === "drawer" && <Modal title="Detalhes do serviço" drawer close={() => setOpened(null)}>
      <ResourceState state="unavailable" />
    </Modal>}
  </main>;
}

const root = document.getElementById("console-v2");
if (root) createRoot(root).render(<Gallery />);
