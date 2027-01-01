#!/usr/bin/env python3
"""Valida somente o plano 1×4 para futura comparação G.729 com a RC.1 4×1."""

import argparse
from dataclasses import asdict
from hashlib import sha256
import json
from pathlib import Path

from bridge_config import Daemon, render_sets
from capacity_config import RC1_EXPANDED_POOLS, capacity_layout
from plan import allocate
from rc1_admission import render_closed
from rc1_revision import MARKER


def preview(run):
    bridge = run / "bridge"
    raw = (bridge / "result.json").read_bytes()
    checksum = sha256(raw).hexdigest()
    if f"{checksum}  result.json" not in (bridge / "manifest.sha256").read_text().splitlines():
        raise ValueError("Resultado fora do manifesto")
    result = json.loads(raw)
    params = result["parameters"]
    if (result["mode"] != "passthrough_g729" or result["machine"] != "ryzen-wsl2-native"
            or not result.get("sipp_receive_stats") or params["target_calls"] != 1720
            or params["caps"] != 10 or params["sbc_cpus"] != [16, 18, 20, 22]):
        raise ValueError("A referência deve ser o c1720 do Ryzen com recepção SIPp")
    sealed = (bridge / "rc1-revision.json").read_bytes()
    if sha256(sealed).hexdigest() != result["p4"]["rc1_revision_sha256"]:
        raise ValueError("Selo RC.1 fora do resultado verificado")
    base = (bridge / "opensips.base.cfg").read_bytes()
    if sha256(base).hexdigest() != json.loads(sealed)["base_opensips_sha256"]:
        raise ValueError("Base OpenSIPS diferente da revisão selada")

    calls = params["target_calls"]
    cpus = params["sbc_cpus"]
    reference = capacity_layout(cpus, 4, calls, shards=4, rc1_ports=True)
    configured = result["p4"]["daemons"]
    if json.loads(json.dumps(reference.evidence()["daemons"])) != configured:
        raise ValueError("Layout 4×1 reproduzido diferente da rodada")

    first, last = RC1_EXPANDED_POOLS[calls]
    data = allocate(cpus, 1, calls, first=first, last=last, reserve_pct=25)
    planned, = data["instances"]
    if planned["port_min"] != first or planned["port_max"] > last:
        raise ValueError("O pool de uma instância excede a reserva da referência")
    # Preserve the complete port budget. Per-shard rounding used eight extra
    # ports in 4×1, so the 1×4 control explicitly retains that slack.
    single = Daemon(planned["set"], planned["ng_port"], first, last, tuple(cpus))
    mapping = dict.fromkeys(reference.trunk_sets, single.set_id)
    draft = render_closed(
        MARKER + render_sets(base.decode("utf-8"), (single,), mapping).encode("utf-8"),
        before_cdr_overlay=True,
    )
    return {
        "scope": "offline_g729_c1720_single_relay_plan",
        "load_admitted": False,
        "capacity_eligible": False,
        "reference_result_sha256": checksum,
        "sbc_cpus": cpus,
        "caps": params["caps"],
        "requested_calls": calls,
        "sip_shards": len(mapping),
        "worker_count": len(single.cpus),
        "control": asdict(single),
        "reference_pool": [first, last],
        "reference_instances": configured,
        "reserved_calls": (last - first + 1) // 4 - calls,
        "port_slack_vs_minimum_single_plan": last - planned["port_max"],
        "draft_opensips_sha256": sha256(draft).hexdigest(),
        "trunk_sets": mapping,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    args = parser.parse_args()
    print(json.dumps(preview(args.reference), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
