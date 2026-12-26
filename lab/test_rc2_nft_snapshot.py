from copy import deepcopy
from ipaddress import IPv4Address, IPv4Network
import json
import unittest
from unittest.mock import patch

from rc2_nft_snapshot import compare


BIND = "192.168.56.20"


def compare_fixture(raw):
    return compare(raw, bind=IPv4Address(BIND), ports=(10000, 39999),
                   sip_peers=[IPv4Network("192.0.2.10/32")],
                   media_peers=[IPv4Network("198.51.100.0/26")])


def fixture():
    family = {"family": "inet", "table": "luminor_sbc"}
    objects = [
        {"metainfo": {"version": "1.1.3", "release_name": "fixture", "json_schema_version": 1}},
        {"table": {"family": "inet", "name": "luminor_sbc", "handle": 1}},
        {"set": {**family, "name": "sip_peers", "type": "ipv4_addr", "flags": ["interval"], "handle": 1,
                 "elem": ["192.0.2.10"]}},
        {"set": {**family, "name": "media_peers", "type": "ipv4_addr", "flags": ["interval"], "handle": 2,
                 "elem": [{"prefix": {"addr": "198.51.100.0", "len": 26}}]}},
        {"chain": {**family, "name": "input", "type": "filter", "hook": "input", "prio": 0, "policy": "accept",
                   "handle": 3}},
    ]
    for handle, expressions in enumerate((
        [("ip", "daddr", "==", BIND), ("udp", "dport", "==", 5060), ("ip", "saddr", "!=", "@sip_peers")],
        [("ip", "daddr", "==", BIND), ("tcp", "dport", "==", {"set": [5061, 5060]}),
         ("ip", "saddr", "!=", "@sip_peers")],
        [("ip", "daddr", "==", BIND), ("udp", "dport", "==", {"range": [10000, 39999]}),
         ("ip", "saddr", "!=", "@media_peers")],
        [("meta", "iifname", "!=", "lo"), ("ip", "daddr", "==", {"set": [BIND, "127.0.0.1"]}),
         ("udp", "dport", "==", 2223)],
    ), start=4):
        expr = []
        for protocol, field, op, right in expressions:
            left = {"meta": {"key": field}} if protocol == "meta" else {"payload": {"protocol": protocol, "field": field}}
            expr.append({"match": {"left": left, "right": right, "op": op}})
        expr.extend(({"counter": {"packets": 43, "bytes": 8004}}, {"drop": None}))
        objects.append({"rule": {**family, "chain": "input", "handle": handle, "expr": expr}})
    return {"nftables": objects}


def encode(document):
    return json.dumps(document).encode()


class NftSnapshotTest(unittest.TestCase):
    def test_accepts_equivalent_static_serializations_with_distinct_raw_hashes(self):
        data = fixture()
        first = compare_fixture(encode(data))
        data["nftables"][3]["set"]["elem"] = [{"range": ["198.51.100.0", "198.51.100.63"]}]
        data["nftables"][7]["rule"]["expr"][-2]["counter"]["packets"] = 245
        data["nftables"][7]["rule"]["handle"] = 256
        second = compare_fixture(encode(data))
        self.assertEqual(first["rule_count"], 4)
        self.assertEqual(first["scope"], "offline_ruleset_snapshot")
        self.assertIs(first["startup_attested"], False)
        self.assertEqual(first["rendered_policy_sha256"], second["rendered_policy_sha256"])
        self.assertNotEqual(first["ruleset_sha256"], second["ruleset_sha256"])

    def test_rejects_coverage_and_peer_changes(self):
        for target, value in (("port", [10000, 39998]), ("bind", "192.168.56.21"), ("op", "=="),
                              ("peers", [{"prefix": {"addr": "198.51.100.0", "len": 25}}])):
            with self.subTest(target=target):
                doc = fixture()
                objects = doc["nftables"]
                media = objects[7]["rule"]["expr"]
                if target == "port":
                    media[1]["match"]["right"]["range"] = value
                elif target == "bind":
                    media[0]["match"]["right"] = value
                elif target == "op":
                    media[2]["match"]["op"] = value
                else:
                    objects[3]["set"]["elem"] = value
                with self.assertRaises(ValueError):
                    compare_fixture(encode(doc))

    def test_rejects_dynamic_sets_extra_hooks_and_reordered_rules(self):
        original = fixture()
        for change in ("expiry", "redirect", "extra_chain", "extra_table", "reorder", "missing", "schema"):
            with self.subTest(change=change):
                doc = deepcopy(original)
                objects = doc["nftables"]
                if change == "expiry":
                    objects[3]["set"]["elem"] = [{"elem": {"val": "198.51.100.20", "expires": 20}}]
                elif change == "redirect":
                    objects[7]["rule"]["expr"].insert(0, {"redirect": {"port": 32200}})
                elif change == "extra_chain":
                    objects.append({"chain": {**objects[4]["chain"], "name": "prerouting", "hook": "prerouting"}})
                elif change == "extra_table":
                    objects.append({"table": {"family": "ip", "name": "nat"}})
                elif change == "reorder":
                    objects[6], objects[7] = objects[7], objects[6]
                elif change == "missing":
                    del objects[7]
                else:
                    objects[0]["metainfo"]["json_schema_version"] = 99
                with self.assertRaises(ValueError):
                    compare_fixture(encode(doc))

    def test_rejects_duplicate_json_keys_and_truncation(self):
        with self.assertRaisesRegex(ValueError, "duplicada"):
            compare_fixture(b'{"nftables":[], "nftables":[]}')
        with self.assertRaises(ValueError):
            compare_fixture(encode(fixture())[:-5])
        with self.assertRaises(ValueError):
            compare_fixture(b"[" * 3000 + b"]" * 3000)
        with patch("rc2_nft_snapshot.json.loads", side_effect=RecursionError):
            with self.assertRaisesRegex(ValueError, "aninhamento"):
                compare_fixture(b"[]")
