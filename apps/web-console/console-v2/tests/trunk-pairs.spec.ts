import { expect, test } from "@playwright/test";
import type { Profile } from "../../src/routing-v2-model";
import { logicalTrunks, updateTrunkDirection } from "../src/configuration/trunk-pairs";

test("trunk bidirecional preserva o ID existente e recebe ID livre na outra direção", () => {
  const profile: Profile = {
    trunks: [
      { id: "operadora", direction: "outbound" },
      { id: "operadora-in", direction: "inbound" },
    ],
  };
  const outbound = profile.trunks[0];
  const next = updateTrunkDirection(profile, outbound.id, "bidirectional",
    (trunk) => ({ ...trunk, address: "192.168.10.1", port: 5060 }), outbound);
  expect(next.pairs.operadora).toEqual({ ingress: "operadora-in-2", egress: "operadora" });
  expect(next.trunks).toEqual([
    { id: "operadora", direction: "outbound", address: "192.168.10.1", port: 5060 },
    profile.trunks[1],
    { id: "operadora-in-2", direction: "inbound", address: "192.168.10.1", port: 5060 },
  ]);
  expect(logicalTrunks({ trunks: next.trunks, trunk_pairs: next.pairs }).map(({ id, direction }) => ({ id, direction })))
    .toEqual([{ id: "operadora", direction: "bidirectional" }, { id: "operadora-in", direction: "inbound" }]);
});

test("trunks anteriores sem metadado continuam independentes mesmo com nomes parecidos", () => {
  const trunks: Profile["trunks"] = [
    { id: "operadora", direction: "inbound" },
    { id: "operadora-out", direction: "outbound" },
  ];
  expect(logicalTrunks({ trunks }).map((entry) => entry.direction)).toEqual(["inbound", "outbound"]);
});
