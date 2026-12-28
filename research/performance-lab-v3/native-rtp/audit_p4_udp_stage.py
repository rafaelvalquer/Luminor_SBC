#!/usr/bin/env python3
"""Concilia os eventos UDP de uma instância P4 com a primeira amostra RTP."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import struct
import sys

from audit_bridge_udp_stage import (
    BUFFER_CAPACITY, BUFFER_HEADER, BUFFER_MAGIC, BUFFER_RECORD, BUFFER_STAGES,
    Event, RTP_BYTES, WALL_TOLERANCE_NS, WirePacket, _ipv4_udp, digest, pcap_records,
    rtp_id, summarize,
)

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "network"))
from audit_virtio_sched_trace import checked_cpus, checked_tasks, clock_window, integer, time_ns

MAX_BUFFER_CAPACITY = 131072
TARGET_NG = 22252
G729_NG = 22253
SCOPES = {
    ("bridge", "PCMA", TARGET_NG): "first_bridge_p4_pcma_window_ng22252",
    ("passthrough_g729", "G729", G729_NG): "first_g729_p4_window_ng22253",
}
RTP_FORMATS = {"PCMA": (8, RTP_BYTES), "G729": (18, 32)}
TARGET_IP = "192.168.56.20"
EDGE_NS = 10_000_000
EDGE_PAIR_LIMIT_NS = 1_000_000
MAX_PAIRING_CELLS = 65_536


@dataclass(frozen=True)
class P4WirePacket(WirePacket):
    peer: str


def checked_rtp_id(packet, codec):
    if codec == "PCMA":
        return rtp_id(packet)
    pt, size = RTP_FORMATS[codec]
    if len(packet) != size or packet[0] != 0x80 or packet[1] & 127 != pt:
        raise ValueError(f"RTP incompatível com {codec}")
    return struct.unpack_from("!HII", packet, 2)


def manifest(directory):
    result = json.loads((directory / "result.json").read_bytes())
    arm = result["bridge_udp_stage"]
    scope = (result["mode"], arm.get("codec", "PCMA"), arm["ng_port"])
    if (scope not in SCOPES or arm["sample"] != 1
            or arm["events_file"] != "bridge-udp-events.bin" or arm["address"] != TARGET_IP):
        raise ValueError("primeira amostra UDP P4 com modo, codec ou instância incompatível")
    daemons = result["p4"]["daemons"]
    target = [daemon for daemon in daemons if daemon["ng_port"] == arm["ng_port"]]
    if len(target) != 1:
        raise ValueError("instância P4 ausente ou ambígua no manifesto")
    target = target[0]
    port_min, port_max = (integer(target[key], key, 1) for key in ("port_min", "port_max"))
    if (not port_min <= port_max <= 65535 or arm["relay_port_min"] != port_min
            or arm["relay_port_max"] != port_max or any(
                daemon != target and max(port_min, daemon["port_min"]) <= min(port_max, daemon["port_max"])
                for daemon in daemons
            )):
        raise ValueError("faixa de portas do arm não é exclusiva da instância P4")
    assignments = result["p4"]["ingress_trunk_sets"]
    pairs = [(shard["uac_ip"], shard["uas_ip"]) for shard in result["parameters"]["shards"]
             if assignments[f"pbx_{shard['index']}"] == target["set_id"]]
    peers = {peer for pair in pairs for peer in pair}
    if not pairs or len(peers) != 2 * len(pairs) or TARGET_IP in peers:
        raise ValueError("pares P4 da instância ausentes ou ambíguos")
    opposite_peers = {side: other for pair in pairs for side, other in (pair, pair[::-1])}
    return result, arm, range(port_min, port_max + 1), opposite_peers


def capture_manifest(directory, result):
    sample = result["rtp_samples"][0]
    attempt = result["rtp_capture_attempts"][0]
    evidence = sample["capture_file"]
    if (sample["available"] is not True or sample["packet_cap_hit"] is not False
            or sample["capture_log_dropped"] != "0 packets dropped by kernel"
            or attempt["exit_status"] != 0 or attempt.get("error")
            or evidence["path"] != "rtp_sample.pcap" or attempt["path"] != evidence["path"]
            or attempt["log"] != "rtp_capture.log"):
        raise ValueError("primeira captura RTP não corresponde ao manifesto ou contém perdas")
    pcap = directory / evidence["path"]
    if pcap.stat().st_size != evidence["bytes"] or digest(pcap) != evidence["sha256"]:
        raise ValueError("tamanho ou SHA-256 da amostra RTP diverge do manifesto")
    bounds = tuple(map(time_ns, sample["payload_window_epoch"]))
    start, end = bounds
    if (end - start <= 2 * EDGE_NS or time_ns(attempt["start"]) > start
            or end > time_ns(attempt["end"])):
        raise ValueError("janela útil fora da primeira captura RTP ou curta demais")
    return pcap, directory / attempt["log"], bounds


def wire_observations(pcap, capture_log, ports, peers, codec="PCMA"):
    pt, size = RTP_FORMATS[codec]
    indexed = defaultdict(list)
    records = 0
    for records, (at, frame) in enumerate(pcap_records(pcap, minimum=14, maximum=65535), 1):
        udp = _ipv4_udp(frame, 1)
        if udp is None:
            continue
        src, dst, sport, dport, payload, ip_total = udp
        if dst == TARGET_IP and dport in ports:
            stage, port, peer = "recv", dport, src
        elif src == TARGET_IP and sport in ports:
            stage, port, peer = "send", sport, dst
        else:
            continue
        # RTCP e mensagens auxiliares na faixa não são registradas pela sonda do codec.
        if len(payload) < 2 or payload[0] >> 6 != 2 or payload[1] & 127 != pt:
            continue
        if (peer not in peers or frame[12:15] != b"\x08\x00\x45"
                or int.from_bytes(frame[20:22], "big") & 0x3FFF or ip_total != 28 + size
                or int.from_bytes(frame[38:40], "big") != 8 + size):
            raise ValueError(f"PCAP registro {records}: datagrama {codec} fora do escopo P4")
        checked_rtp_id(payload, codec)
        indexed[stage, port, payload].append(P4WirePacket(at, records, peer))
    lines = capture_log.read_text(encoding="utf-8", errors="replace").splitlines()
    dropped = [line for line in lines if line.endswith(" packets dropped by kernel")]
    captured = [line for line in lines if line.endswith(" packets captured")]
    if not records or dropped != ["0 packets dropped by kernel"] or captured != [f"{records} packets captured"]:
        raise ValueError("registro final do tcpdump diverge do PCAP ou contém descartes")
    return indexed, records


def event_observations(path, arm, ports):
    codec = arm.get("codec", "PCMA")
    _, rtp_size = RTP_FORMATS[codec]
    # O leitor do canário de par único indexa pelo payload e rejeita repetição.
    # No P4 o mesmo payload pode ocorrer em múltiplas chamadas e portas.
    first, last = (integer(arm[key], key, 1) for key in ("arm_start_monotonic_ns", "arm_end_monotonic_ns"))
    if last <= first:
        raise ValueError("envelope monotônico inválido")
    expected_capacity = integer(arm.get("buffer_capacity", BUFFER_CAPACITY), "buffer_capacity", BUFFER_CAPACITY)
    if expected_capacity > MAX_BUFFER_CAPACITY:
        raise ValueError("capacidade do buffer UDP P4 acima do limite")
    indexed = defaultdict(list)
    offsets, tids = [], set()
    with path.open("rb") as stream:
        header = stream.read(BUFFER_HEADER.size)
        if len(header) != BUFFER_HEADER.size:
            raise ValueError("cabeçalho do buffer UDP truncado")
        magic, version, stride, capacity, reserved, overflow, zero = BUFFER_HEADER.unpack(header)
        if ((magic, version, stride, capacity, zero)
                != (BUFFER_MAGIC, 1, BUFFER_RECORD.size, expected_capacity, 0)):
            raise ValueError("cabeçalho do buffer UDP P4 inválido")
        if not 0 < reserved <= capacity or overflow:
            raise ValueError("buffer UDP vazio, excedeu a capacidade ou registrou perdas")
        size = stride * capacity
        records = stream.read(size + 1)
        if len(records) != size or records.count(0, reserved * stride) != size - reserved * stride:
            raise ValueError("buffer UDP truncado ou com dados em slots não reservados")
    for slot in range(reserved):
        before, after, realtime, tid, fd, published, stage, zero, port, payload, padding = (
            BUFFER_RECORD.unpack_from(records, slot * stride)
        )
        if (published != 1 or stage not in BUFFER_STAGES or not first <= before <= after <= last
                or not realtime or not 0 < tid < 2**31 or fd >= 2**31
                or zero or any(padding) or port not in ports):
            raise ValueError(f"buffer UDP, slot {slot}: evento inválido ou fora do arm")
        if any(payload[rtp_size:]):
            raise ValueError(f"buffer UDP, slot {slot}: preenchimento inválido")
        payload = payload[:rtp_size]
        checked_rtp_id(payload, codec)
        event = Event(before, after, realtime, tid, fd, port)
        indexed[BUFFER_STAGES[stage], port, payload].append(event)
        offsets.append(event.offset_ns)
        tids.add(tid)
    buffer = {"version": version, "capacity": capacity, "reserved_slots": reserved, "overflow": overflow}
    return indexed, buffer, (min(offsets), max(offsets)), tids, (first, last)


def trace_bindings(meta, arm, bounds, tids):
    pid = integer(arm["relay_pid"], "relay_pid", 1)
    start_ticks = integer(arm["relay_start_ticks"], "relay_start_ticks", 1)
    eligible = [row for row in meta["engines"]["rtpengine"] if row["local_pid"] == pid]
    if (len(eligible) != 1 or eligible[0]["start_ticks"] != start_ticks or meta["clock"] != "mono"
            or meta["relay_ports"].get(str(pid)) != arm["ng_port"]):
        raise ValueError("identidade do daemon no tracefs diverge do arm")
    checked_cpus(meta["overruns"])
    roster = checked_tasks(meta["tasks"])
    local_threads = {task["local_tid"]: task["start_ticks"] for task in eligible[0]["tasks"]}
    observed = {
        task["local_tid"]: {"local_tid": task["local_tid"], "host_tid": host_tid, "comm": task["comm"]}
        for host_tid, task in roster.items()
        if (task["process_pid"] == pid and task["role"] == "rtpengine" and task.get("ng_port") == arm["ng_port"]
            and task["start_ticks"] == local_threads.get(task["local_tid"]))
    }
    if not tids <= observed.keys():
        raise ValueError("TID observado na sonda não está vinculado ao daemon selecionado")
    _, mapped, uncertainty = clock_window(
        meta["anchors"],
        {"host_window_start": _epoch_seconds(bounds[0]), "host_window_end": _epoch_seconds(bounds[1])},
        meta["tracing_start_ns"], meta["tracing_end_ns"],
    )
    return [observed[tid] for tid in sorted(tids)], list(mapped), list(uncertainty)


def _epoch_seconds(ns):
    seconds, fraction = divmod(ns, 10**9)
    return f"{seconds}.{fraction:09d}"


def compatible(stage, wire, event):
    if wire.realtime_ns > event.realtime_ns + WALL_TOLERANCE_NS:
        return False
    return stage == "recv" or wire.realtime_ns >= event.before_ns + event.offset_ns - WALL_TOLERANCE_NS


def pair_group(stage, wires, events, inside, *, full_window=None):
    """Pareia em ordem por porta, admitindo sobra somente fora do interior."""
    wire_inner = [inside(row.realtime_ns) for row in wires]
    event_inner = [inside(row.realtime_ns) for row in events]
    n, m = len(wires), len(events)
    # Uma identidade única pode atravessar o limite interno pela própria latência.
    # As duas observações ainda precisam pertencer à janela útil original.
    unique_inside_window = n == m == 1 and full_window is not None and all(
        full_window[0] <= stamp < full_window[1]
        for stamp in (wires[0].realtime_ns, events[0].realtime_ns)
    )
    if (n + 1) * (m + 1) > MAX_PAIRING_CELLS:
        raise ValueError("multiplicidade RTP excessiva para pareamento conservador")

    def can_pair(i, j):
        # Não permita que um payload repetido distante na guarda substitua um
        # evento interior ausente. Só relacione observações próximas na borda.
        return (compatible(stage, wires[i], events[j]) and (
            (wire_inner[i] and event_inner[j]) or unique_inside_window
            or abs(wires[i].realtime_ns - events[j].realtime_ns) <= EDGE_PAIR_LIMIT_NS
        ))

    impossible = -1
    scores = [[impossible] * (m + 1) for _ in range(n + 1)]
    scores[n][m] = 0
    for i in range(n, -1, -1):
        for j in range(m, -1, -1):
            best = scores[i][j]
            if i < n and not wire_inner[i]:
                best = max(best, scores[i + 1][j])
            if j < m and not event_inner[j]:
                best = max(best, scores[i][j + 1])
            if (i < n and j < m and scores[i + 1][j + 1] != impossible
                    and can_pair(i, j)):
                best = max(best, 1 + scores[i + 1][j + 1])
            scores[i][j] = best
    if scores[0][0] == impossible:
        raise ValueError("PCAP e buffer divergem no interior da janela útil")
    pairs = []
    wire_extra, event_extra = [], []
    i = j = 0
    while i < n or j < m:
        if (i < n and j < m and scores[i][j] == 1 + scores[i + 1][j + 1]
                and scores[i + 1][j + 1] != impossible and can_pair(i, j)):
            pairs.append((wires[i], events[j], wire_inner[i] or event_inner[j]))
            i += 1
            j += 1
        elif i < n and not wire_inner[i] and scores[i][j] == scores[i + 1][j]:
            wire_extra.append(wires[i])
            i += 1
        else:
            event_extra.append(events[j])
            j += 1
    return pairs, wire_extra, event_extra


def payload_counts(observations):
    counts = Counter()
    for (stage, _, payload), rows in observations.items():
        counts[stage, payload] += len(rows)
    return counts


def match_observations(wires, events, bounds, opposite_peers, codec="PCMA"):
    counts = {}
    metrics = defaultdict(list)
    recv_outliers = []
    unique_payloads = {}
    wire_payload_counts = payload_counts(wires)
    event_payload_counts = payload_counts(events)
    start, end = bounds

    # Uma faixa de borda em cada extremidade evita exigir o par de um
    # datagrama apenas parcialmente capturado durante o arm.
    def inside(stamp):
        return start + EDGE_NS <= stamp < end - EDGE_NS

    for stage in ("recv", "send"):
        keys = [key for key in wires.keys() | events.keys() if key[0] == stage]
        totals = Counter()
        for key in keys:
            wire_rows = sorted(wires.get(key, ()), key=lambda row: (row.realtime_ns, row.record))
            event_rows = sorted(events.get(key, ()), key=lambda row: (row.realtime_ns, row.after_ns))
            pairs, wire_extra, event_extra = pair_group(
                stage, wire_rows, event_rows, inside, full_window=bounds if codec == "G729" else None)
            totals["wire_outside_interior_unpaired"] += len(wire_extra)
            totals["events_outside_interior_unpaired"] += len(event_extra)
            for wire, event, relevant in pairs:
                if not relevant:
                    totals["outside_interior_matched"] += 1
                    continue
                totals["interior_matched"] += 1
                if len(wire_rows) != 1 or len(event_rows) != 1:
                    totals["interior_repeated_identity_matched"] += 1
                    continue
                totals["interior_unique_identity_measured"] += 1
                payload_key = (stage, key[2])
                if wire_payload_counts[payload_key] == event_payload_counts[payload_key] == 1:
                    unique_payloads[payload_key] = (wire, event)
                if stage == "recv":
                    elapsed = event.realtime_ns - wire.realtime_ns
                    metrics["ingress_to_recv_return"].append(elapsed)
                    metrics["recv_syscall"].append(event.after_ns - event.before_ns)
                    seq, _, ssrc = checked_rtp_id(key[2], codec)
                    recv_outliers.append({
                        "delay_ns": elapsed, "ingress_realtime_ns": wire.realtime_ns, "pcap_record": wire.record,
                        "recv_enter_monotonic_ns": event.before_ns, "recv_return_monotonic_ns": event.after_ns,
                        "recv_return_realtime_ns": event.realtime_ns, "local_tid": event.tid,
                        "local_port": key[1], "ssrc": ssrc, "sequence": seq,
                    })
                else:
                    metrics["send_entry_to_egress"].append(
                        wire.realtime_ns - event.before_ns - event.offset_ns)
                    metrics["egress_to_send_return"].append(event.realtime_ns - wire.realtime_ns)
                    metrics["send_syscall"].append(event.after_ns - event.before_ns)
        if not totals["interior_matched"]:
            raise ValueError(f"nenhum evento {stage} conciliado no interior da janela útil")
        counts[stage] = dict(totals)

    pipeline = Counter()
    pipeline_outliers = []
    for (stage, payload), (wire_in, recv) in unique_payloads.items():
        if stage != "recv" or ("send", payload) not in unique_payloads:
            continue
        wire_out, send = unique_payloads["send", payload]
        pipeline["unique_in_both_stages"] += 1
        if opposite_peers[wire_in.peer] != wire_out.peer:
            pipeline["different_shard_ignored"] += 1
            continue
        if (recv.after_ns > send.before_ns or wire_in.record >= wire_out.record
                or wire_in.realtime_ns > wire_out.realtime_ns):
            pipeline["incompatible_order_ignored"] += 1
            continue
        processing_ns = send.before_ns - recv.after_ns
        forwarding_ns = wire_out.realtime_ns - wire_in.realtime_ns
        metrics["recv_return_to_send_entry"].append(processing_ns)
        metrics["ingress_to_egress"].append(forwarding_ns)
        if codec == "G729":
            pipeline_outliers.append({
                "ingress_to_egress_ns": forwarding_ns,
                "ingress_to_recv_return_ns": recv.realtime_ns - wire_in.realtime_ns,
                "recv_return_to_send_entry_ns": processing_ns,
                "ingress_realtime_ns": wire_in.realtime_ns,
                "recv_return_monotonic_ns": recv.after_ns,
                "send_enter_monotonic_ns": send.before_ns,
                "ingress_record": wire_in.record, "egress_record": wire_out.record,
                "recv_local_tid": recv.tid, "send_local_tid": send.tid,
                "recv_rtp_port": recv.local_port, "send_rtp_port": send.local_port,
            })
        pipeline["measured"] += 1
    summarized = {name: {"samples": len(values), **summarize(values)} for name, values in metrics.items()}
    return (counts, summarized, dict(pipeline),
            sorted(recv_outliers, key=lambda row: (-row["delay_ns"], row["pcap_record"]))[:5],
            sorted(pipeline_outliers, key=lambda row: (-row["ingress_to_egress_ns"], row["ingress_record"]))[:5])


def audit(directory):
    result, arm, ports, opposite_peers = manifest(directory)
    pcap, capture_log, bounds = capture_manifest(directory, result)
    events_path = directory / arm["events_file"]
    if digest(events_path) != arm["events_sha256"]:
        raise ValueError("SHA-256 do buffer UDP diverge do manifesto")
    events, buffer, offsets, tids, clock = event_observations(events_path, arm, ports)
    first, last = clock
    low_offset, high_offset = offsets
    if high_offset - low_offset > WALL_TOLERANCE_NS:
        raise ValueError("offset entre relógios varia além do limite da sonda")
    if not first + high_offset <= bounds[0] < bounds[1] <= last + low_offset:
        raise ValueError("envelope monotônico da sonda não cobre toda a janela útil do PCAP")
    meta_path = directory / "bridge-sched-meta.json"
    meta = json.loads(meta_path.read_bytes())
    tid_mapping, mapped, uncertainty = trace_bindings(meta, arm, bounds, tids)
    codec = arm.get("codec", "PCMA")
    wires, records = wire_observations(pcap, capture_log, ports, opposite_peers, codec)
    stages, delays, pipeline, outliers, pipeline_outliers = match_observations(
        wires, events, bounds, opposite_peers, codec)
    host_tid = {row["local_tid"]: row["host_tid"] for row in tid_mapping}
    for row in outliers:
        row["host_tid"] = host_tid[row["local_tid"]]
    pipeline_report = {}
    if codec == "G729":
        for row in pipeline_outliers:
            row["recv_host_tid"] = host_tid[row["recv_local_tid"]]
            row["send_host_tid"] = host_tid[row["send_local_tid"]]
        pipeline_report["longest_unique_forwarding"] = pipeline_outliers
    return {
        **pipeline_report,
        "status": "PASS", "scope": SCOPES[result["mode"], codec, arm["ng_port"]],
        "capacity_eligible": False,
        "ng_port": arm["ng_port"], "address": TARGET_IP, "port_range": [ports.start, ports.stop - 1],
        "event_buffer": buffer, "pcap_records": records, "capture_kernel_drops_verified": True,
        "payload_window_realtime_ns": bounds, "edge_margin_ns": EDGE_NS,
        "edge_policy": "sobra permitida fora da janela útil menos 10 ms em cada extremidade",
        "edge_pair_limit_ns": EDGE_PAIR_LIMIT_NS,
        "repeated_identity_policy": "multiplicidade por etapa, porta local e payload; sem medição por repetição",
        "armed_window_monotonic_ns": clock, "wall_clock_offset_ns": offsets,
        "trace_payload_window_monotonic_ns": mapped, "trace_clock_uncertainty_ns": uncertainty,
        "tid_mapping": tid_mapping, "stages": stages, "delays_ns": delays,
        "unique_payload_pipeline": pipeline, "longest_unique_ingress_to_recv_return": outliers,
        "inputs_sha256": {path.name: digest(path)
                          for path in (directory / "result.json", pcap, capture_log, events_path, meta_path)},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge_dir", type=Path)
    args = parser.parse_args()
    try:
        report = audit(args.bridge_dir)
    except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
