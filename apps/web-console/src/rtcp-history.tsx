import { useState } from "react";
import { Data, useResource, type Access } from "./resources";

type Report = {
  source_ssrc: number;
  highest_sequence: number;
  jitter_ticks: number;
  cumulative_loss: number;
  fraction_lost: number;
};
type HistoryItem = {
  observed_us: number;
  leg: "ingress" | "egress";
  reporter_ssrc: number;
  packet_type: 200 | 201;
  sender?: { packets: number; octets: number };
  reports: Report[];
};
type HistoryPage = { attempt: number; items: HistoryItem[]; next: string };

const fraction = new Intl.NumberFormat("pt-BR", { style: "percent", maximumFractionDigits: 3 });

function observedAt(us: number) {
  if (!Number.isSafeInteger(us) || us <= 0) return "Horário indisponível";
  const seconds = Math.trunc(us / 1_000_000);
  const micros = String(us % 1_000_000).padStart(6, "0");
  return new Date(seconds * 1000).toISOString().replace(".000Z", "." + micros + "Z");
}

export function RTCPHistory({ access, query, attempt }: { access: Access; query: string; attempt: number }) {
  const [pages, setPages] = useState([""]);
  const [retry, setRetry] = useState(0);
  const cursor = pages[pages.length - 1];
  const params = new URLSearchParams(query);
  params.set("attempt", String(attempt));
  if (cursor) params.set("after", cursor);
  const resource = useResource<HistoryPage>(access, "/call-intelligence/calls/media/rtcp?" + params.toString(), retry);
  const next = resource && "data" in resource ? resource.data.next : "";
  const failed = resource && "error" in resource;
  return <>
    <Data resource={resource}>{({ items }) =>
      items.length === 0 ? <p role="status">Sem observações RTCP registradas nesta página.</p> :
      <div className="table-scroll"><table aria-label={"Histórico RTCP da tentativa " + attempt}>
        <thead><tr><th>Horário UTC</th><th>Perna</th><th>SSRC emissor</th><th>Tipo</th><th>Relatório</th></tr></thead>
        <tbody>{items.map((item, index) => <tr key={index}>
          <td>{observedAt(item.observed_us)}</td>
          <td>{item.leg === "ingress" ? "Entrada" : "Saída"}</td>
          <td>{item.reporter_ssrc}</td>
          <td>{item.packet_type === 200 ? "SR" : "RR"}</td>
          <td>{item.sender && <div>Pacotes enviados {item.sender.packets} · Bytes enviados {item.sender.octets}</div>}
            {item.reports.length ? <ul>{item.reports.map((report, block) => <li key={block}>
              SSRC reportado {report.source_ssrc} · Maior sequência {report.highest_sequence} ·
              Jitter {report.jitter_ticks} ticks RTP · Perda no intervalo {fraction.format(report.fraction_lost / 256)} ·
              Perda acumulada {report.cumulative_loss}
            </li>)}</ul> : !item.sender && "Sem blocos de recepção"}</td>
        </tr>)}</tbody>
      </table></div>}
    </Data>
    {(pages.length > 1 || next || failed) && <div className="panel-actions">
      <button type="button" disabled={pages.length === 1} onClick={() => setPages((current) => current.slice(0, -1))}>
        Página anterior do RTCP
      </button>
      <button type="button" disabled={!next} onClick={() => setPages((current) => [...current, next])}>
        Próxima página do RTCP
      </button>
      {failed && <button type="button" onClick={() => setRetry((current) => current + 1)}>
        Tentar novamente o histórico RTCP
      </button>}
    </div>}
  </>;
}
