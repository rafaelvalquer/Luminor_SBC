#!/usr/bin/env python3
"""Prova funcional PCMU/RTCP, ou transporte G.729, no guest P3 já preparado."""

import argparse
from contextlib import ExitStack
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import select
import socket
import struct
import time

from rtpengine_ng import exchange, summarize_session


RELAY = "127.0.0.1"
PEERS = ("192.0.2.10", "192.0.2.30")
WARMUP = 240
CHECK_FRAMES = 20
PERIOD = 0.02


@dataclass(frozen=True)
class Instance:
    name: str
    ng_port: int
    table: int
    first: int
    last: int

    @property
    def kernel_list(self):
        return Path(f"/proc/rtpengine/{self.table}/list")


INSTANCES = (Instance("reference", 22230, 43, 30000, 30099),
             Instance("optimized", 22231, 44, 30100, 30199))


@dataclass(frozen=True)
class Codec:
    name: str
    payload_type: int
    payload_size: int
    fixture: bytes = b""

    def packet(self, sequence, ssrc):
        if self.fixture:
            offset = (sequence - 1) * self.payload_size
            payload = self.fixture[offset:offset + self.payload_size]
            if len(payload) != self.payload_size:
                raise ValueError("fixture G.729 sem os frames solicitados")
        else:
            # Padrão sintético definido para exercitar preservação de bytes.
            payload = bytes((ssrc + sequence + index) & 0xff for index in range(self.payload_size))
        return struct.pack("!BBHII", 0x80, self.payload_type, sequence,
                           160 * sequence, ssrc) + payload


@dataclass(frozen=True)
class Call:
    instance: Instance
    call_id: str
    peers: tuple
    endpoints: tuple
    sources: tuple


def emit(path, data):
    with path.open("x", encoding="utf-8") as file:
        json.dump(data, file, indent=2, ensure_ascii=False)
        file.write("\n")


def ng(instance, command, *, expected="ok", **fields):
    response = exchange({"command": command, **fields}, port=instance.ng_port)
    if response.get("result") != expected:
        raise RuntimeError(f"{instance.name}: resposta NG inesperada a {command}")
    return response


def calls_on(instance):
    result = ng(instance, "list", limit=64)
    calls = result.get("calls")
    if not isinstance(calls, list) or any(not isinstance(call, str) for call in calls):
        raise ValueError(f"{instance.name}: lista NG inválida")
    return calls


def require_empty(instance):
    if calls_on(instance) or instance.kernel_list.read_text().strip():
        raise RuntimeError(f"{instance.name}: sessão ou fluxo residual")


def delete_call(instance, call_id):
    if call_id in calls_on(instance):
        ng(instance, "delete", **{"call-id": call_id, "delete delay": 0})


def prove_delete(call, evidence):
    if calls_on(call.instance) != [call.call_id]:
        raise RuntimeError(f"{call.instance.name}: sessão ausente antes de DELETE")
    response = ng(call.instance, "delete", **{"call-id": call.call_id, "delete delay": 0})
    emit(evidence / f"{call.instance.name}-delete.json", response)
    require_empty(call.instance)


def peer(stack, host):
    sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    sock.bind((host, 0))
    sock.settimeout(2)
    addr = sock.getsockname()[1]
    if any(i.first <= addr <= i.last or addr == i.ng_port for i in INSTANCES):
        raise RuntimeError("socket de teste conflita com faixa de mídia do guest")
    return sock


def describe(host, ports, codec):
    lines = [
        "v=0", f"o=- 1 1 IN IP4 {host}", "s=Prova P3", f"c=IN IP4 {host}", "t=0 0",
        f"m=audio {ports[0]} RTP/AVP {codec.payload_type}",
        f"a=rtpmap:{codec.payload_type} {codec.name}/8000",
        f"a=rtcp:{ports[1]}", "a=sendrecv", "a=ptime:20",
    ]
    if codec.payload_type == 18:
        lines.append("a=fmtp:18 annexb=no")
    return "\r\n".join(lines) + "\r\n"


def relay_endpoints(response, codec, instance):
    lines = response["sdp"].splitlines()
    media = [line for line in lines if line.startswith("m=")]
    match = re.fullmatch(rf"m=audio ([0-9]+) RTP/AVP {codec.payload_type}", media[0]) if len(media) == 1 else None
    connections = [line for line in lines if line.startswith("c=")]
    if not match or not connections or any(line != f"c=IN IP4 {RELAY}" for line in connections):
        raise ValueError(f"{instance.name}: endereço ou codec SDP inesperado")
    if any(line.startswith("a=rtcp-mux") for line in lines):
        raise ValueError("a prova exige RTP e RTCP em sockets separados")
    rtp_port = int(match[1])
    rtcp_lines = [line for line in lines if line.startswith("a=rtcp:")]
    rtcp_port = rtp_port + 1
    if rtcp_lines and rtcp_lines != [f"a=rtcp:{rtcp_port}"] and rtcp_lines != [
        f"a=rtcp:{rtcp_port} IN IP4 {RELAY}"
    ]:
        raise ValueError("SDP retornou porta ou endereço RTCP inesperado")
    if rtp_port % 2 or not instance.first <= rtp_port < rtcp_port <= instance.last:
        raise ValueError(f"{instance.name}: portas negociadas fora da faixa de pares")
    return (RELAY, rtp_port), (RELAY, rtcp_port)


def open_call(stack, call_cleanup, instance, codec, index, evidence, *, suffix=""):
    peers = tuple(tuple(peer(stack, host) for _ in range(2)) for host in PEERS)
    descriptions = [describe(host, [sock.getsockname()[1] for sock in sockets], codec)
                    for host, sockets in zip(PEERS, peers, strict=True)]
    label = f"{instance.name}{suffix}"
    call_id = f"p3-{codec.name.lower()}-{label}"
    common = {"call-id": call_id, "from-tag": "p3-left"}
    call_cleanup.callback(delete_call, instance, call_id)
    offer = ng(instance, "offer", sdp=descriptions[0], **common)
    answer = ng(instance, "answer", sdp=descriptions[1], **{"to-tag": "p3-right", **common})
    endpoints = relay_endpoints(answer, codec, instance), relay_endpoints(offer, codec, instance)
    if endpoints[0][0] == endpoints[1][0]:
        raise ValueError(f"{instance.name}: as pernas receberam a mesma porta RTP")
    emit(evidence / f"{label}-negotiation.json", {"offer": offer, "answer": answer})
    return Call(instance, call_id, peers, endpoints, (0x12000001 + 2 * index, 0x12000002 + 2 * index))


def transfer(frames, channel):
    for call, side, packet in frames:
        call.peers[side][channel].sendto(packet, call.endpoints[side][channel])
    for call, side, packet in frames:
        received, sender = call.peers[1 - side][channel].recvfrom(2048)
        if received != packet or sender != call.endpoints[1 - side][channel]:
            kind = ("RTP", "RTCP")[channel]
            raise RuntimeError(f"{call.instance.name}: bytes ou origem {kind} divergentes na direção {side}")


def rtp_batch(calls, codec, first, count):
    for sequence in range(first, first + count):
        transfer([(call, side, codec.packet(sequence, ssrc))
                  for call in calls for side, ssrc in enumerate(call.sources)], 0)
        time.sleep(PERIOD)


def sdes(ssrc):
    cname = b"luminor-p3-test.invalid"
    body = struct.pack("!IBB", ssrc, 1, len(cname)) + cname + b"\0"
    body += bytes(-len(body) % 4)
    return struct.pack("!BBH", 0x81, 202, len(body) // 4) + body


def rtcp_packets(call, side, sequence, payload_size):
    source, remote = call.sources[side], call.sources[1 - side]
    ntp_s, ntp_f = 0xE0080000, (sequence + side) << 16
    lsr = ((ntp_s & 0xffff) << 16) | (sequence + 1 - side)
    sr = struct.pack("!BBH6I", 0x80, 200, 6, source, ntp_s, ntp_f,
                     160 * sequence, sequence, sequence * payload_size)
    rr = struct.pack("!BBH7I", 0x81, 201, 7, source, remote, 0, sequence, 0, lsr, 1311)
    return sr + sdes(source), rr + sdes(source)


def rtcp_round(calls, sequence, codec):
    controls = [(call, side, *rtcp_packets(call, side, sequence, codec.payload_size))
                for call in calls for side in range(2)]
    transfer([(call, side, sr) for call, side, sr, _ in controls], 1)
    time.sleep(0.04)
    transfer([(call, side, rr) for call, side, _, rr in controls], 1)


def check_quiet(calls):
    sockets = [sock for call in calls for pair in call.peers for sock in pair]
    readable, _, _ = select.select(sockets, [], [], 0.05)
    if readable:
        raise RuntimeError("datagrama inesperado ou duplicado após o lote")


def kernel_counters(table_dump, call, codec):
    return kernel_counts_for_calls(table_dump, (call,), codec)


def kernel_counts_for_calls(table_dump, calls, codec, *, permitted_calls=None):
    instance = calls[0].instance
    entries = {}
    for block in re.split(r"(?m)^local inet4 ", table_dump)[1:]:
        header = re.fullmatch(r"127\.0\.0\.1:(\d+)", block.partition("\n")[0].strip())
        if not header:
            raise ValueError(f"{instance.name}: endereço IPv4 inesperado na tabela")
        port = int(header[1])
        if not instance.first <= port <= instance.last or port in entries:
            raise ValueError(f"{instance.name}: porta duplicada ou estrangeira na tabela")
        entries[port] = block
    if re.search(r"(?m)^local (?!inet4 )", table_dump):
        raise ValueError(f"{instance.name}: outra família na tabela exclusiva IPv4")
    expected = {pair[0][1] for call in calls for pair in call.endpoints}
    permitted = calls if permitted_calls is None else permitted_calls
    allowed = {port for call in permitted for pair in call.endpoints for _, port in pair}
    if not expected <= entries.keys() <= allowed:
        raise ValueError(f"{instance.name}: portas kernel não correspondem às sessões negociadas")
    pattern = rf"RTP payload type\s+{codec.payload_type}:\s+\d+ bytes,\s+([1-9]\d*) packets"
    counts = {}
    for port in sorted(expected):
        values = re.findall(pattern, entries[port])
        if len(values) != 1:
            raise ValueError(f"{instance.name}: sem contador kernel PT {codec.payload_type} na porta {port}")
        counts[port] = int(values[0])
    return counts


def snapshot(evidence, phase, call, codec, expected_packets, expected_rtcp, *, active_calls=None):
    base = evidence / f"{call.instance.name}-{phase}"
    raw_table = call.instance.kernel_list.read_text()
    (base.with_suffix(".table.txt")).write_text(raw_table, encoding="utf-8")
    rtp_ports = {pair[0][1] for pair in call.endpoints}
    rtcp_ports = {pair[1][1] for pair in call.endpoints}
    expected_rtcp_bytes = expected_rtcp // 2 * sum(
        map(len, rtcp_packets(call, 0, expected_packets, codec.payload_size)))
    deadline = time.monotonic() + 3
    while True:
        response = ng(call.instance, "query", **{"call-id": call.call_id})
        streams = summarize_session(response, call.call_id)["streams"]
        rtp = [s for s in streams if s["rtp"] is True]
        rtcp = [s for tag in response["tags"].values() for media in tag["medias"]
                for s in media["streams"] if "RTCP" in s.get("flags", [])]
        if (len(rtp) == len(rtcp) == 2 and {s["local_port"] for s in rtp} == rtp_ports
                and {s["local port"] for s in rtcp} == rtcp_ports
                and all(s["packets"] == expected_packets and s["kernelized"]
                        and (s["last_kernel_packet"] or 0) > 0 and s["errors"] == 0 for s in rtp)
                and all(s["stats"]["packets"] >= expected_rtcp and s["stats"]["errors"] == 0
                        and (expected_rtcp > 0 or s["stats"]["packets"] == 0)
                        and s["stats_out"] == {"packets": expected_rtcp, "bytes": expected_rtcp_bytes, "errors": 0}
                        for s in rtcp)):
            break
        if time.monotonic() >= deadline:
            emit(base.with_suffix(".ng.json"), response)
            raise RuntimeError(f"{call.instance.name}: streams/contadores NG divergentes em {phase}: {streams}")
        time.sleep(0.2)
    emit(base.with_suffix(".ng.json"), response)
    counters = kernel_counts_for_calls(raw_table, (call,), codec, permitted_calls=active_calls)
    return {"rtp_kernel_packets": counters, "streams": streams,
            "rtcp_by_port": {s["local port"]: {"ingress": s["stats"], "egress": s["stats_out"]}
                             for s in rtcp}}


def require_delta(previous, following, expected):
    before = previous["rtp_kernel_packets"]
    after = following["rtp_kernel_packets"]
    if before.keys() != after.keys() or any(after[port] - before[port] != expected for port in before):
        raise RuntimeError("delta de pacotes kernel por fluxo RTP divergente")


def run(evidence, codec):
    for instance in INSTANCES:
        ng(instance, "ping", expected="pong")
        require_empty(instance)
    with ExitStack() as stack:
        cleanup = [stack.enter_context(ExitStack()) for _ in INSTANCES]
        calls = [open_call(stack, cleanup[index], instance, codec, index, evidence)
                 for index, instance in enumerate(INSTANCES)]
        for call, other in zip(calls, reversed(calls), strict=True):
            if calls_on(call.instance) != [call.call_id]:
                raise RuntimeError(f"{call.instance.name}: lista de sessões divergente")
            ng(other.instance, "query", expected="error", **{"call-id": call.call_id})
        rtp_batch(calls, codec, 1, WARMUP)
        initial = {call.instance.name: snapshot(evidence, "warmup", call, codec, WARMUP, 0) for call in calls}
        sent = WARMUP + CHECK_FRAMES
        rtp_batch(calls, codec, WARMUP + 1, CHECK_FRAMES)
        rtcp_round(calls, sent, codec)
        check_quiet(calls)
        paired = {call.instance.name: snapshot(evidence, "paired", call, codec, sent, 2) for call in calls}
        for name in paired:
            require_delta(initial[name], paired[name], CHECK_FRAMES)
        prove_delete(calls[0], evidence)
        cleanup[0].close()
        survivor = calls[1]
        if calls_on(survivor.instance) != [survivor.call_id]:
            raise RuntimeError("sessão sobrevivente ausente após exclusão independente")
        rtp_batch([survivor], codec, sent + 1, CHECK_FRAMES)
        rtcp_round([survivor], sent + CHECK_FRAMES, codec)
        check_quiet(calls)
        continued = snapshot(evidence, "continued", survivor, codec, sent + CHECK_FRAMES, 4)
        require_delta(paired[survivor.instance.name], continued, CHECK_FRAMES)
        require_empty(INSTANCES[0])
        prove_delete(survivor, evidence)
    for instance in INSTANCES:
        require_empty(instance)
    return {"initial": initial, "paired": paired, "continued": continued, "sessions_residual": 0}


def load_codec(args):
    if args.codec == "pcmu":
        if args.g729_fixture or args.g729_sha256:
            raise ValueError("fixture de G.729 não se aplica ao caso PCMU")
        return Codec("PCMU", 0, 160), {}
    if args.g729_fixture is None or not re.fullmatch(r"[0-9a-fA-F]{64}", args.g729_sha256 or ""):
        raise ValueError("G.729 exige --g729-fixture e --g729-sha256")
    size = args.g729_fixture.stat().st_size
    if not (WARMUP + 2 * CHECK_FRAMES) * 20 <= size <= 1_048_576 or size % 20:
        raise ValueError("fixture G.729 deve conter pares de frames de 10 bytes e dados suficientes")
    data = args.g729_fixture.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != size or digest != args.g729_sha256.lower():
        raise ValueError("SHA-256 da fixture G.729 diverge")
    return Codec("G729", 18, 20, data), {"name": args.g729_fixture.name, "sha256": digest, "bytes": size}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--codec", choices=("pcmu", "g729"), default="pcmu")
    parser.add_argument("--g729-fixture", type=Path, help="payloads G.729 10 bytes sem Annex B")
    parser.add_argument("--g729-sha256")
    args = parser.parse_args()
    try:
        if ("luminor_kernel_proof=1" not in Path("/proc/cmdline").read_text().split()
                or sorted(path.name for path in Path("/sys/class/net").iterdir()) != ["lo"]):
            raise ValueError("execute no guest P3 isolado com loopback apenas")
        codec, fixture = load_codec(args)
        args.evidence.mkdir(mode=0o700)
    except (ValueError, OSError) as error:
        parser.exit(2, f"precondição P3: {error}\n")
    summary = {
        "schema": 1, "status": "FAIL", "codec": codec.name, "payload_type": codec.payload_type,
        "payload_bytes": codec.payload_size, "fixture": fixture,
        "scope": "RTP e RTCP sintéticos com bytes exatos; sem validação de áudio",
        "proof_of_kernel_forwarding": "deltas por fluxo RTP",
        "rtcp_evidence": "SR/RR/SDES em fio, contagem e bytes de egresso NG por stream",
    }
    try:
        summary.update(run(args.evidence, codec))
        summary["status"] = "PASS"
    except (RuntimeError, ValueError, OSError, KeyError, TypeError) as error:
        summary["error"] = str(error)
    emit(args.evidence / "result.json", summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return int(summary["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
