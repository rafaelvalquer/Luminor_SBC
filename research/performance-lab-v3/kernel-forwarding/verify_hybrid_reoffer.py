#!/usr/bin/env python3
"""Verifica a reancoragem PCMA do mesmo diálogo no guest P3."""

import argparse
from contextlib import ExitStack
from dataclasses import replace
from pathlib import Path
import select
import time

from rtpengine_ng import summarize_session
from verify_additional_media import (
    CHECK_FRAMES, INSTANCES, PEERS, WARMUP, Call, Codec, calls_on, delete_call,
    describe, emit, kernel_counters, ng, peer, prove_delete, relay_endpoints,
    require_empty, rtcp_round, rtp_batch,
)


CODEC = Codec("PCMA", 8, 160)
CALL_ID = "p3-pcma-hybrid"
TAGS = {"from-tag": "p3-left", "to-tag": "p3-right"}
LEARNING_LIMIT = 2.5


def negotiate(call, evidence, version):
    fields = {"call-id": call.call_id, "endpoint-learning": "delayed", **TAGS}
    offer_fields = dict(fields)
    if version == 1:
        del offer_fields["to-tag"]
    descriptions = []
    for host, sockets in zip(PEERS, call.peers, strict=True):
        sdp = describe(host, [sock.getsockname()[1] for sock in sockets], CODEC)
        descriptions.append(sdp.replace(f"o=- 1 1 IN IP4 {host}",
                                        f"o=- 1 {version} IN IP4 {host}", 1))
    offer = ng(call.instance, "offer", sdp=descriptions[0], **offer_fields)
    answer = ng(call.instance, "answer", sdp=descriptions[1], **fields)
    emit(evidence / f"sdp-{version}.json", {"request_sdp": descriptions, "offer": offer, "answer": answer})
    endpoints = tuple(relay_endpoints(response, CODEC, call.instance) for response in (answer, offer))
    if endpoints[0][0] == endpoints[1][0]:
        raise ValueError("as pernas receberam a mesma porta RTP")
    return replace(call, endpoints=endpoints)


def sample(call, evidence, phase):
    table = call.instance.kernel_list.read_text()
    (evidence / f"{phase}.table.txt").write_text(table, encoding="utf-8")
    reply = ng(call.instance, "query", **{"call-id": call.call_id})
    emit(evidence / f"{phase}.ng.json", reply)
    tags = reply["tags"]
    if tags.keys() != set(TAGS.values()):
        raise RuntimeError(f"{phase}: diálogo NG mudou de tags")
    for tag, peers, endpoints in zip(TAGS.values(), call.peers, call.endpoints, strict=True):
        raw = [stream for media in tags[tag]["medias"] for stream in media["streams"]]
        if len(raw) != 2:
            raise RuntimeError(f"{phase}: esperados RTP e RTCP separados por perna")
        for kind, peer_socket, relay in zip(("RTP", "RTCP"), peers, endpoints, strict=True):
            address, port = peer_socket.getsockname()
            if not any(kind in stream["flags"] and stream["local port"] == relay[1]
                       and stream["advertised endpoint"] == {
                           "family": "IPv4", "address": address, "port": port}
                       for stream in raw):
                raise RuntimeError(f"{phase}: endpoint {kind} divergente para {tag}")
    streams = [s for s in summarize_session(reply, call.call_id)["streams"] if s["rtp"] is True]
    by_port = {s["local_port"]: s for s in streams}
    if (len(streams) != 2 or by_port.keys() != {pair[0][1] for pair in call.endpoints}
            or any(s["errors"] != 0 for s in streams)):
        raise RuntimeError(f"{phase}: streams RTP inválidos")
    return table, by_port


def userspace_total(instance, evidence, phase):
    reply = ng(instance, "statistics")
    emit(evidence / f"{phase}.statistics.json", reply)
    total = reply["statistics"]["totalstatistics"]["relayedpackets_user"]
    if type(total) is not int or total < 0:
        raise ValueError(f"{phase}: contador userspace inválido")
    return total


def require_userspace(before, after, count, elapsed, user_delta):
    table_before, streams_before = before
    table_after, streams_after = after
    if not 0 < elapsed < LEARNING_LIMIT:
        raise RuntimeError(f"lote e consulta fora da janela de aprendizado ({elapsed:.3f} s)")
    if table_before.strip() or table_after.strip() or streams_before.keys() != streams_after.keys():
        raise RuntimeError("alvo residual ou portas divergentes durante aprendizado")
    if len(streams_after) != 2 or user_delta != 2 * count:
        raise RuntimeError("contador global userspace não corresponde às duas pernas")
    for port, stream in streams_after.items():
        former = streams_before[port]
        if (former["kernelized"] is not False or stream["kernelized"] is not False
                or stream["packets"] - former["packets"] != count):
            raise RuntimeError(f"tráfego userspace não comprovado na porta RTP {port}")


def require_kernel(call, before, after, count):
    before_table, before_streams = before
    after_table, after_streams = after
    initial = kernel_counters(before_table, call, CODEC)
    final = kernel_counters(after_table, call, CODEC)
    if any(final[port] - initial[port] != count
           or before_streams[port]["kernelized"] is not True
           or after_streams[port]["kernelized"] is not True
           or not (after_streams[port]["last_kernel_packet"] or 0) > 0
           for port in final):
        raise RuntimeError("delta kernel PT8 divergente em uma das pernas")
    return {"before": initial, "after": final, "packets_per_leg": count}


def require_quiet(call, retired=()):
    sockets = [sock for pair in call.peers for sock in pair] + list(retired)
    if select.select(sockets, [], [], 0.05)[0]:
        raise RuntimeError("mídia residual, duplicada ou entregue ao endpoint antigo")


def run(evidence):
    instance, idle = INSTANCES
    for engine in INSTANCES:
        ng(engine, "ping", expected="pong")
        require_empty(engine)
    with ExitStack() as stack:
        peers = tuple(tuple(peer(stack, host) for _ in range(2)) for host in PEERS)
        moved = tuple(peer(stack, PEERS[0]) for _ in range(2))
        retired = peers[0]
        old_endpoint = [sock.getsockname() for sock in retired]
        new_endpoint = [sock.getsockname() for sock in moved]
        if set(old_endpoint) & set(new_endpoint):
            raise RuntimeError("o endpoint de teste precisa mudar as duas portas")
        stack.callback(delete_call, instance, CALL_ID)
        call = negotiate(Call(instance, CALL_ID, peers, (), (0x12000011, 0x12000012)), evidence, 1)
        rtp_batch([call], CODEC, 1, WARMUP)
        baseline = sample(call, evidence, "kernel-ready")
        rtp_batch([call], CODEC, WARMUP + 1, CHECK_FRAMES)
        sent = WARMUP + CHECK_FRAMES
        prior = require_kernel(call, baseline, sample(call, evidence, "kernel-stable"), CHECK_FRAMES)
        rtcp_round([call], sent, CODEC)
        require_quiet(call)
        require_empty(idle)

        started = time.monotonic()
        call = negotiate(replace(call, peers=(moved, peers[1])), evidence, 2)
        learning_before = sample(call, evidence, "learning-start")
        user_before = userspace_total(instance, evidence, "learning-start")
        rtp_batch([call], CODEC, sent + 1, CHECK_FRAMES)
        sent += CHECK_FRAMES
        learning_after = sample(call, evidence, "learning-end")
        user_delta = userspace_total(instance, evidence, "learning-end") - user_before
        elapsed = time.monotonic() - started
        emit(evidence / "learning-window.json", {"seconds_from_reoffer_start": elapsed,
                                                  "limit_seconds": LEARNING_LIMIT})
        require_userspace(learning_before, learning_after, CHECK_FRAMES, elapsed, user_delta)
        require_quiet(call, retired)
        rtcp_round([call], sent, CODEC)
        require_quiet(call, retired)
        if calls_on(instance) != [CALL_ID]:
            raise RuntimeError("a reoferta não manteve uma sessão NG exclusiva")

        rtp_batch([call], CODEC, sent + 1, WARMUP)
        sent += WARMUP
        reoffload = sample(call, evidence, "reoffload-ready")
        rtp_batch([call], CODEC, sent + 1, CHECK_FRAMES)
        final = require_kernel(call, reoffload, sample(call, evidence, "reoffload-stable"), CHECK_FRAMES)
        require_quiet(call, retired)
        require_empty(idle)
        prove_delete(call, evidence)
        require_quiet(call, retired)
    for engine in INSTANCES:
        require_empty(engine)
    return {"call_id": CALL_ID, "codec": CODEC.name, "kernel_before": prior, "kernel_after": final,
            "userspace_packets_per_leg": CHECK_FRAMES, "userspace_packets_total": user_delta,
            "learning_elapsed_s": elapsed,
            "old_endpoint": old_endpoint, "new_endpoint": new_endpoint,
            "rtcp": "SR/RR e SDES com bytes exatos antes e após reoferta",
            "remaining_sessions": 0, "remaining_kernel_flows": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    try:
        if ("luminor_kernel_proof=1" not in Path("/proc/cmdline").read_text().split()
                or sorted(path.name for path in Path("/sys/class/net").iterdir()) != ["lo"]):
            raise ValueError("execute no guest P3 isolado com loopback apenas")
        args.evidence.mkdir(mode=0o700)
    except (ValueError, OSError) as error:
        parser.exit(2, f"precondição P3.2: {error}\n")
    result = {"schema": 1, "status": "FAIL"}
    try:
        result.update(run(args.evidence), status="PASS")
    except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
        result["error"] = str(error)
    emit(args.evidence / "result.json", result)
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
