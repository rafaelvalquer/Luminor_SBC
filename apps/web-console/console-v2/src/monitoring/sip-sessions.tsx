import { useState } from "react";
import { Data, useResource, type Access } from "../../../src/resources";
import { Button, Field, Pagination } from "../design/controls";
import { DataTable, Panel, ResourceState, Status } from "../design/operations";

const states = { early: "Em formação", confirmed: "Confirmada", terminating: "Encerrando", unknown: "Desconhecido" };
type Leg = {
  call_key: string; call_id: string; direction: "ingress" | "egress"; state: keyof typeof states;
  from_uri: string; to_uri: string; target_uri?: string; route?: string; age_seconds: number | null;
  from_tag: string; to_tag: string;
};
type Inventory = { version: number; legs: Leg[]; next_cursor: string };

export function SIPInventory({ access }: { access: Access }) {
  const [cursors, setCursors] = useState<string[]>([]);
  const [search, setSearch] = useState("");
  const cursor = cursors.at(-1);
  const result = useResource<Inventory>(access, "/sip/sessions?limit=16" + (cursor ? "&cursor=" + encodeURIComponent(cursor) : ""));
  function navigate(next: string[]) {
    setSearch("");
    setCursors(next);
  }
  return <Panel title="Pernas SIP observadas">
    <p className="muted">Consulta pontual do OpenSIPS. As pernas podem mudar entre páginas. A contagem de chamadas
      lógicas ativas permanece indisponível. Atualizar reinicia a consulta.</p>
    {result && "error" in result && result.status === 409 ?
      <ResourceState state="error" message="O cursor expirou. Consulte o inventário novamente." retry={() => navigate([])} /> :
      <Data resource={result}>{({ version, legs, next_cursor }) => {
        if (version !== 1 || !Array.isArray(legs)) return <ResourceState state="unavailable" />;
        const query = search.trim().toLowerCase();
        const rows = legs.filter((leg) => [leg.call_id, leg.call_key, leg.from_uri, leg.to_uri, leg.target_uri, leg.route]
          .some((field) => field?.toLowerCase().includes(query)));
        return <>
          <Field label="Pesquisar nesta página" type="search" value={search} onChange={(event) => setSearch(event.target.value)}
            hint="Call-ID, chave, origem, destino, alvo ou rota" />
          <DataTable label="Pernas do OpenSIPS" rows={rows}
            rowKey={(leg) => JSON.stringify([leg.call_key, leg.direction, leg.call_id, leg.from_tag, leg.to_tag])} columns={[
              { id: "id", label: "Call-ID SIP", cell: (leg) => <details><summary><code>{leg.call_id}</code></summary>
                <p>Chave · <code>{leg.call_key}</code></p><p>Alvo · {leg.target_uri || "Indisponível"}</p></details> },
              { id: "side", label: "Perna", cell: (leg) => leg.direction === "ingress" ? "Ingresso" : "Egresso" },
              { id: "from", label: "Origem (From)", cell: (leg) => <code>{leg.from_uri}</code> },
              { id: "to", label: "Destino (To)", cell: (leg) => <code>{leg.to_uri}</code> },
              { id: "route", label: "Rota", cell: (leg) => leg.route || "Indisponível" },
              { id: "state", label: "Estado", cell: (leg) => <Status tone={leg.state === "confirmed" ? "success" : "unknown"}>{states[leg.state]}</Status> },
              { id: "age", label: "Idade na coleta", cell: (leg) => leg.age_seconds == null ? "Indisponível" : `${leg.age_seconds} s` },
            ]} />
          <Pagination previous={cursor ? () => navigate(cursors.slice(0, -1)) : undefined}
            next={next_cursor ? () => navigate([...cursors, next_cursor]) : undefined}>
            Página {cursors.length + 1} · {rows.length} de {legs.length} pernas nesta página
          </Pagination>
          {cursor && <div><Button onClick={() => navigate([])}>Voltar à primeira página</Button></div>}
        </>;
      }}</Data>}
  </Panel>;
}
