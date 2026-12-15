import { useState } from "react";
import { Data, useResource, type Access } from "./resources";

type Trace = { id: string; node: string; first_us: number; partial: boolean };
type Message = {
  id: string; observed_us: number; leg: "ingress" | "egress" | "unknown";
  direction: "in" | "out" | "unknown"; attempt: number | null;
  method: string; cseq: number; status: number | null;
  diagnostic?: { transport: "udp" | "tcp"; sip_bytes: number };
};
type Milestone = { attempt: number; phase: string; status: number | null; observed_us: number };
type TracePage = { traces: Trace[]; next: string };
type DetailPage = { trace: Trace; messages: Message[]; milestones: Milestone[]; next: string };

const timestamp = new Intl.DateTimeFormat("pt-BR", {
  year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit",
  second: "2-digit", fractionalSecondDigits: 3,
});

function when(us: number) {
  return timestamp.format(new Date(us / 1000));
}

function Pagination({ pages, setPages, next }: {
  pages: string[]; setPages: (value: string[]) => void; next: string;
}) {
  return (pages.length > 1 || next) && <div className="panel-actions">
    <button type="button" disabled={pages.length === 1} onClick={() => setPages(pages.slice(0, -1))}>Anterior</button>
    <button type="button" disabled={!next} onClick={() => setPages([...pages, next])}>Próxima</button>
  </div>;
}

function eventPath(message: Message) {
  const peer = message.leg === "ingress" ? "Chamador" : message.attempt === null ? "Destino" : `Destino ${message.attempt}`;
  if (message.leg === "unknown" || message.direction === "unknown") return "Sentido indeterminado";
  return message.direction === "in" ? `${peer} → SBC` : `SBC → ${peer}`;
}

export function SIPTraceDetail({ access, id, refresh }: { access: Access; id: string; refresh: number }) {
  const [pages, setPages] = useState([""]);
  const cursor = pages[pages.length - 1];
  const resource = useResource<DetailPage>(access, `/sip-traces/${id}?after=${encodeURIComponent(cursor)}`, refresh);
  return <Data resource={resource}>{({ trace, messages, milestones, next }) => <>
    <p className="muted">Capturada em {when(trace.first_us)} no nó {trace.node}.</p>
    <p className="muted">A captura por UDP pode ter lacunas. O 100 Trying automático pode preceder a captura.</p>
    {trace.partial && <p role="status">Captura parcial. A sequência pode ter lacunas.</p>}
    {milestones.length > 0 && <>
      <h3>Desfecho registrado no CDR</h3>
      <ul>{milestones.filter((event) => event.phase !== "cdr.started").map((event) => <li
        key={`${event.attempt}:${event.phase}`}>
        {event.attempt ? `Tentativa ${event.attempt}` : "Chamada"} · {when(event.observed_us)} · {event.status ?? "Sem resposta SIP registrada"}
      </li>)}</ul>
    </>}
    {!messages.length ? <p role="status">Nenhuma mensagem disponível nesta página.</p> :
      <div className="table-scroll"><table aria-label="Sequência SIP">
        <thead><tr><th>Horário</th><th>Sentido</th><th>Método</th><th>CSeq</th><th>Resposta SIP</th></tr></thead>
        <tbody>{messages.map((message) => <tr key={message.id}>
          <td>{when(message.observed_us)}</td><td>{eventPath(message)}</td>
          <td>{message.method}{message.diagnostic && <div className="muted">
            {message.diagnostic.transport.toUpperCase()} · {message.diagnostic.sip_bytes} bytes SIP
          </div>}</td>
          <td>{message.cseq}</td><td>{message.status ?? "—"}</td>
        </tr>)}</tbody>
      </table></div>}
    <Pagination pages={pages} setPages={setPages} next={next} />
  </>}</Data>;
}

export function SIPLadder({ access, refresh }: { access: Access; refresh: number }) {
  const [pages, setPages] = useState([""]);
  const [selected, setSelected] = useState<string | null>(null);
  const cursor = pages[pages.length - 1];
  const resource = useResource<TracePage>(access, `/sip-traces?before=${encodeURIComponent(cursor)}`, refresh);
  if (selected) return <section className="panel" aria-label="Ladder da chamada">
    <h2>Ladder da chamada</h2>
    <button type="button" onClick={() => setSelected(null)}>Voltar às capturas</button>
    <SIPTraceDetail key={selected} access={access} id={selected} refresh={refresh} />
  </section>;
  return <section className="panel" aria-label="Chamadas capturadas">
    <h2>Chamadas capturadas</h2>
    <Data resource={resource}>{({ traces, next }) => <>
      {!traces.length ? <p role="status">Sem capturas SIP disponíveis nesta página.</p> :
        <div className="table-scroll"><table>
          <thead><tr><th>Início</th><th>Nó</th><th>Captura</th></tr></thead>
          <tbody>{traces.map((trace) => <tr key={trace.id}>
            <td>{when(trace.first_us)}</td><td>{trace.node}</td>
            <td><button type="button" onClick={() => setSelected(trace.id)}>
              Abrir ladder {trace.id.substring(0, 8)}{trace.partial ? " (parcial)" : ""}
            </button></td>
          </tr>)}</tbody>
        </table></div>}
      <Pagination pages={pages} setPages={setPages} next={next} />
    </>}</Data>
  </section>;
}
