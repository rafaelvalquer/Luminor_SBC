import { useState, type ReactNode } from "react";
import type { Revision } from "../../../src/api";
import { Data, useResource, type Access } from "../../../src/resources";
import type { Profile } from "../../../src/routing-v2-model";
import { Pagination, Select } from "../design/controls";
import { Panel, ResourceState } from "../design/operations";

export type ProfileRevision = Revision & { profile: Profile };

function ProfileRead({ access, revision, refresh, children }: {
  access: Access; revision: number; refresh: number; children: (item: ProfileRevision) => ReactNode;
}) {
  const resource = useResource<ProfileRevision>(access, `/config/versions/${revision}`, refresh);
  return <Data resource={resource}>{children}</Data>;
}

export function ProfilePicker({ access, refresh, children }: {
  access: Access; refresh: number; children: (item: ProfileRevision) => ReactNode;
}) {
  const [cursors, setCursors] = useState<number[]>([]);
  const [selected, setSelected] = useState("");
  const cursor = cursors.at(-1);
  const list = useResource<Revision[]>(access, `/config/versions${cursor ? `?before=${cursor}` : ""}`, refresh);
  return <Data resource={list}>{(revisions) => {
    const options = revisions.map(({ id, description }) => ({ value: String(id), label: `#${id} · ${description}` }));
    const revision = options.some((option) => option.value === selected) ? selected : options[0]?.value;
    const last = revisions.at(-1);
    return <>
      <Panel title="Configuração por revisão">
        {revision ? <Select label="Revisão" value={revision} options={options} onChange={setSelected} /> : <ResourceState state="empty" />}
        <Pagination previous={cursor ? () => { setSelected(""); setCursors(cursors.slice(0, -1)); } : undefined}
          next={last && revisions.length === 50 ? () => { setSelected(""); setCursors([...cursors, last.id]); } : undefined} />
      </Panel>
      {revision && <ProfileRead access={access} revision={Number(revision)} refresh={refresh}>{children}</ProfileRead>}
    </>;
  }}</Data>;
}

export function record(value: unknown): Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value) ? value as Record<string, unknown> : {};
}

export function scalar(value: unknown): string {
  return typeof value === "string" || typeof value === "number" ? String(value) : "—";
}

export function privateIPv4(address: string) {
  const octets = address.split(".");
  if (octets.length !== 4 || octets.some((value) => !/^(?:0|[1-9][0-9]{0,2})$/.test(value) || Number(value) > 255)) return false;
  const [network, subnet] = octets.map(Number);
  return network === 10 || (network === 172 && subnet >= 16 && subnet <= 31) || (network === 192 && subnet === 168);
}
