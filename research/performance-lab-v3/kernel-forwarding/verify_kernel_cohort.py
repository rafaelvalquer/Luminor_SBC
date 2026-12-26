#!/usr/bin/env python3
"""Verifica RTP e RTCP PCMA simultâneos no guest P3 de loopback."""

import argparse
from contextlib import ExitStack
import json
from pathlib import Path

from rtpengine_ng import summarize_session
from verify_additional_media import (
    CHECK_FRAMES, INSTANCES, WARMUP, Codec, calls_on, check_quiet, emit, kernel_counts_for_calls,
    ng, open_call, require_empty, rtp_batch, rtcp_round,
)


CALLS_PER_TABLE = 8
PCMA = Codec("PCMA", 8, 160)


def snapshot(evidence, phase, instance, calls, packets):
    if sorted(calls_on(instance)) != sorted(call.call_id for call in calls):
        raise RuntimeError(f"{instance.name}: inventário NG divergente em {phase}")
    prefix = evidence / f"{instance.name}-{phase}"
    table = instance.kernel_list.read_text()
    prefix.with_suffix(".table.txt").write_text(table, encoding="utf-8")
    counters = kernel_counts_for_calls(table, calls, PCMA)
    if len(counters) != 2 * len(calls) or set(counters.values()) != {packets}:
        raise RuntimeError(f"{instance.name}: contador RTP kernel divergente em {phase}")
    inventory = {}
    for call in calls:
        response = ng(instance, "query", **{"call-id": call.call_id})
        rtp = [stream for stream in summarize_session(response, call.call_id)["streams"] if stream["rtp"]]
        expected_ports = {pair[0][1] for pair in call.endpoints}
        if (len(rtp) != 2 or {stream["local_port"] for stream in rtp} != expected_ports
                or any(stream["packets"] != packets or not stream["kernelized"] or stream["errors"] for stream in rtp)):
            raise RuntimeError(f"{call.call_id}: RTP NG divergente em {phase}")
        inventory[call.call_id] = rtp
    emit(prefix.with_suffix(".ng.json"), inventory)
    return counters


def run(evidence):
    for instance in INSTANCES:
        require_empty(instance)

    with ExitStack() as stack:
        table_calls = []
        for table_index, instance in enumerate(INSTANCES):
            table_calls.append([
                open_call(stack, stack, instance, PCMA, table_index * CALLS_PER_TABLE + index,
                          evidence, suffix=f"-{index + 1:02d}") for index in range(CALLS_PER_TABLE)
            ])
        calls = [call for group in table_calls for call in group]
        for group, other in zip(table_calls, reversed(INSTANCES), strict=True):
            for call in group:
                ng(other, "query", expected="error", **{"call-id": call.call_id})

        rtp_batch(calls, PCMA, 1, WARMUP)
        initial = {i.table: snapshot(evidence, "warmup", i, group, WARMUP)
                   for i, group in zip(INSTANCES, table_calls, strict=True)}
        rtp_batch(calls, PCMA, WARMUP + 1, CHECK_FRAMES)
        before_delete = WARMUP + CHECK_FRAMES
        rtcp_round(calls, before_delete, PCMA)
        check_quiet(calls)
        paired = {i.table: snapshot(evidence, "all-active", i, group, before_delete)
                  for i, group in zip(INSTANCES, table_calls, strict=True)}

        survivors = [group[1::2] for group in table_calls]
        retired = [call for group in table_calls for call in group[::2]]
        deleted = {call.call_id: ng(call.instance, "delete", **{"call-id": call.call_id, "delete delay": 0})
                   for call in retired}
        emit(evidence / "delete-half.json", deleted)
        for i, group in zip(INSTANCES, survivors, strict=True):
            snapshot(evidence, "after-delete", i, group, before_delete)

        live = [call for group in survivors for call in group]
        rtp_batch(live, PCMA, before_delete + 1, CHECK_FRAMES)
        rtcp_round(live, before_delete + CHECK_FRAMES, PCMA)
        check_quiet(calls)
        after = {i.table: snapshot(evidence, "survivors", i, group, before_delete + CHECK_FRAMES)
                 for i, group in zip(INSTANCES, survivors, strict=True)}
        for call in live:
            ng(call.instance, "delete", **{"call-id": call.call_id, "delete delay": 0})
    for instance in INSTANCES:
        require_empty(instance)
    return {"status": "PASS", "calls": len(calls), "streams": 2 * len(calls), "surviving_calls": len(live),
            "verified_rtp_packets": 2 * (len(calls) * before_delete + len(live) * CHECK_FRAMES),
            "verified_rtcp_packets": 4 * (len(calls) + len(live)), "residual_calls": 0,
            "initial": initial, "paired": paired, "survivors": after}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    if ("luminor_kernel_proof=1" not in Path("/proc/cmdline").read_text().split()
            or sorted(path.name for path in Path("/sys/class/net").iterdir()) != ["lo"]):
        parser.error("execute no guest P3 isolado com loopback apenas")
    args.evidence.mkdir(mode=0o700)
    result = run(args.evidence)
    emit(args.evidence / "result.json", result)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
