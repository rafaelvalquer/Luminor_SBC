"""Build the V2 fixture with a distinct number policy for each probed trunk."""

import json
from pathlib import Path
import sys


source, destination = map(Path, sys.argv[1:])
profile = json.loads(source.read_text())
profile["trunks"][0]["caller_id"] = {"allowed": ["6000"]}
profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a", "operator_b"]}
profile["route_groups"] = {"operators": {
    "strategy": "priority", "availability": "probe", "currency": "BRL",
    "members": [
        {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10},
        {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 20},
    ],
    "failover": {"retries": 1, "responses": [503]},
}}
profile["media_profiles"] = {"plain": {"caller": "rtp", "callee": "rtp"}}
profile["routes"] = []
profile["routing_v2"] = {"routes": [{
    "id": "probe-dynamic", "name": "Probe dynamic", "description": "", "enabled": True, "priority": 10,
    "period": {},
    "direction": "outbound", "inbound": "pbx", "target": {"group": "operators"}, "media_profile": "plain",
    "a": {"filter": {"source": "original", "kind": "any"},
          "manipulation": {"source": "original", "kind": "keep"}},
    "b": {"filter": {"source": "normalized", "kind": "prefix", "value": "70"},
          "manipulation": {"source": "normalized", "kind": "keep"}},
}]}
profile["egress_number_policies"] = {
    trunk: {"b": {"mode": "compose", "manipulation": {"kind": "affix", "strip": 0, "prepend": prefix, "append": ""}}}
    for trunk, prefix in (("operator_a", "82"), ("operator_b", "83"))
}
destination.write_text(json.dumps(profile))
