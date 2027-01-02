import type { ReactNode } from "react";
import { Data, useResource, type Access } from "../../../src/resources";
import { DataTable } from "../design/operations";

type Relay = {
  role: "primary" | "standard"; observed: boolean;
  interfaces: { name: string; address: string; port_pool: { min: number; max: number } | null }[] | null;
};

function selectableMediaInterfaces(relays: Relay[]): string[] {
  const primary = relays.find(({ role, observed }) => role === "primary" && observed)?.interfaces ?? [];
  const standard = relays.find(({ role, observed }) => role === "standard" && observed)?.interfaces ?? [];
  return primary.filter(({ name, address }) => {
    if (name === "default" || !/^[a-z][a-z0-9_-]{0,31}$/.test(name)) return false;
    const matches = standard.filter((item) => item.name === name);
    return primary.filter((item) => item.name === name).length === 1 && matches.length === 1 && matches[0].address === address;
  }).map(({ name }) => name).sort();
}

export function RelayInventory({ access, refresh, selector }: {
  access: Access; refresh: number; selector?: (names: string[]) => ReactNode;
}) {
  const sample = useResource<Relay[]>(access, "/media/relays", refresh);
  return <>
    {selector?.(sample && "data" in sample ? selectableMediaInterfaces(sample.data) : [])}
    {sample && "error" in sample ? <p className="muted" role="status">Inventário RTP indisponível.</p>
      : <Data resource={sample}>{(relays) => <DataTable label="Faixas RTP observadas" rows={relays} rowKey={(relay) => relay.role}
        columns={[
          { id: "relay", label: "Instância", cell: (relay) => relay.role === "standard" ? "Standard" : "Relay primário" },
          { id: "state", label: "Observação", cell: (relay) => relay.observed ? "NG respondeu" : "Indisponível" },
          { id: "interfaces", label: "Interfaces e portas RTP", cell: (relay) => relay.interfaces?.length
            ? <ul>{relay.interfaces.map((entry) => <li key={entry.name + "/" + entry.address}>
              {entry.name} · {entry.address} · {entry.port_pool
                ? `${entry.port_pool.min}–${entry.port_pool.max}` : "Faixa não observada"}
            </li>)}</ul> : "—" },
        ]} />}</Data>}
  </>;
}
