import { Data, useResource, type Access } from "../../../src/resources";
import { DataTable } from "../design/operations";

type Relay = {
  role: "primary" | "standard"; observed: boolean;
  interfaces: { name: string; address: string; port_pool: { min: number; max: number } | null }[] | null;
};

export function RelayInventory({ access, refresh }: { access: Access; refresh: number }) {
  const sample = useResource<Relay[]>(access, "/media/relays", refresh);
  if (sample && "error" in sample) return <p className="muted" role="status">Inventário RTP indisponível.</p>;
  return <Data resource={sample}>{(relays) => <DataTable label="Faixas RTP observadas" rows={relays} rowKey={(relay) => relay.role}
    columns={[
      { id: "relay", label: "Instância", cell: (relay) => relay.role === "standard" ? "Standard" : "Relay primário" },
      { id: "state", label: "Observação", cell: (relay) => relay.observed ? "NG respondeu" : "Indisponível" },
      { id: "interfaces", label: "Interfaces e portas RTP", cell: (relay) => relay.interfaces?.length
        ? <ul>{relay.interfaces.map((entry) => <li key={entry.name + "/" + entry.address}>
          {entry.name} · {entry.address} · {entry.port_pool
            ? `${entry.port_pool.min}–${entry.port_pool.max}` : "Faixa não observada"}
        </li>)}</ul> : "—" },
    ]} />}</Data>;
}
