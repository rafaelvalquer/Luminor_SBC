import type { Profile } from "../../../src/routing-v2-model";

type Trunk = Profile["trunks"][number];
export type TrunkDirection = Trunk["direction"] | "bidirectional";
export type TrunkPair = { ingress: string; egress: string };
export type LogicalTrunk = { id: string; direction: TrunkDirection; trunk: Trunk; pair?: TrunkPair };

export function trunkPairs(profile: Profile): Record<string, TrunkPair> {
  const value = profile.trunk_pairs;
  if (!value || typeof value !== "object" || Array.isArray(value)) return {};
  return Object.fromEntries(Object.entries(value).filter(([, pair]) =>
    !!pair && typeof pair.ingress === "string" && typeof pair.egress === "string"));
}

export function logicalTrunks(profile: Profile): LogicalTrunk[] {
  const byID = new Map(profile.trunks.map((trunk) => [trunk.id, trunk]));
  const used = new Set<string>();
  const rows: LogicalTrunk[] = [];
  for (const [id, pair] of Object.entries(trunkPairs(profile))) {
    const inbound = byID.get(pair.ingress);
    const outbound = byID.get(pair.egress);
    if (!inbound || inbound.direction !== "inbound" || !outbound || outbound.direction !== "outbound") continue;
    used.add(inbound.id);
    used.add(outbound.id);
    rows.push({ id, direction: "bidirectional", trunk: inbound, pair });
  }
  for (const trunk of profile.trunks) {
    if (!used.has(trunk.id)) rows.push({ id: trunk.id, direction: trunk.direction, trunk });
  }
  return rows;
}

export function pairedIDs(profile: Profile, id: string, original?: Trunk): TrunkPair {
  const ids = new Set(profile.trunks.map((item) => item.id));
  for (const pairID of Object.keys(trunkPairs(profile))) ids.add(pairID);
  const other = original?.direction === "outbound" ? "in" : "out";
  const suffix = "-" + other;
  let companion = id.slice(0, 32 - suffix.length) + suffix;
  for (let sequence = 2; ids.has(companion); sequence++) {
    const extension = suffix + "-" + sequence;
    companion = id.slice(0, 32 - extension.length) + extension;
  }
  return other === "in" ? { ingress: companion, egress: id } : { ingress: id, egress: companion };
}

export function updateTrunkDirection(
  profile: Profile,
  id: string,
  direction: TrunkDirection,
  apply: (trunk: Trunk) => Trunk,
  original?: Trunk,
  pair?: TrunkPair,
) {
  const previousIDs = new Set(pair ? [pair.ingress, pair.egress] : original ? [original.id] : []);
  const pairs = trunkPairs(profile);
  const selected = direction === "bidirectional" ? pair ?? pairedIDs(profile, id, original) : undefined;
  const make = (key: string, direction: Trunk["direction"]) => {
    const previous = profile.trunks.find((entry) => entry.id === key);
    return apply({ ...previous, id: key, direction });
  };
  const retained = (direction === "inbound" ? pair?.ingress : pair?.egress) ?? id;
  const replacements = selected
    ? [make(selected.ingress, "inbound"), make(selected.egress, "outbound")]
    : [make(retained, direction === "inbound" ? "inbound" : "outbound")];
  if (selected) pairs[id] = selected;
  else delete pairs[id];

  const pending = new Map(replacements.map((trunk) => [trunk.id, trunk]));
  const trunks = profile.trunks.flatMap((trunk) => {
    if (!previousIDs.has(trunk.id)) return [trunk];
    const replacement = pending.get(trunk.id);
    pending.delete(trunk.id);
    return replacement ? [replacement] : [];
  });
  return { trunks: [...trunks, ...pending.values()], pairs, selected, retained };
}
