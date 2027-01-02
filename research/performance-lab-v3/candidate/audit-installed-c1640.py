"""Auditoria independente do G.729 c1640 executado no pacote RC.1."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import sys


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT / "benchmarks/capacity-cps10/generator"), str(HERE.parent / "multi-instance"),
               str(HERE.parent / "network"), str(HERE.parent / "regression-tests")]

from audit_clock_lifecycle import BEGIN, END, MARKER_PORT, lifecycle_datagrams, media_replay, sip_setup
from audit_docker_pair import reject_observed_host_contention
from audit_pcma_payload import audit as audit_payload
from bridge_capture import Daemon
from canary import pcap_records
from capacity_config import CapacityLayout
from capacity_media import sample_complete, verify_flow_bindings
from capacity_wire import audit_records
from experiment import digest, generator_cpu_limited
from p4_cdr import parse_journal
from protocol_canary import MAX_FRAME, MIN_FRAME, control_records, parse_udp, parser_sip, verify
from rtp_analysis import analyze_rtp
from scenarios import CODEC_PROFILE, SBC_IP
from sharding import Shard
from system_sampler import summarize


REFERENCE = "b3167179092692878ae10e90332a9e9a9ab93abff41d6c218b88272aebec0912"
CODEC = "G729"


def read(path):
    return json.loads(path.read_bytes())


def selective_records(proof, measure, layout, shards):
    control = proof / "clock-control"
    ports = {daemon.ng_port for daemon in layout.daemons}
    peers = {peer: shard.index for shard in shards for peer in (shard.uac_ip, shard.uas_ip)}
    protocol = verify(control, sbc_ip=SBC_IP, sip_port=5060, ng_ports=ports, rtp_pt=18,
                      control_only=True, marker_ports={MARKER_PORT}, independent_sip_peers=peers)
    wall = {frame: epoch / 1e9 for epoch, frame in pcap_records(
        control / "wall.pcap", minimum=MIN_FRAME, maximum=MAX_FRAME, full=True)}
    start, stop = measure["observation"]["window_epoch"]
    records = sorted(control_records(control / "monotonic.bin"), key=lambda row: row[0])
    first, last = map(parse_udp, (records[0][1], records[-1][1]))
    if (first.dport, last.dport, first.payload, last.payload) != (MARKER_PORT, MARKER_PORT, BEGIN, END):
        raise ValueError("marcadores reais não delimitam a captura do pacote")
    if not wall[records[0][1]] < start < stop < wall[records[-1][1]]:
        raise ValueError("a captura de controle não cobre a carga")
    selected = [records[0], *(item for item in records if start <= wall[item[1]] <= stop), records[-1]]
    original = proof / "rc1-mixed.pcap"
    stats = (proof / "capture.log").read_text()
    counts = re.findall(r"^(\d+) packets captured$", stats, re.M)
    if len(counts) != 1 or "0 packets dropped by kernel" not in stats.splitlines():
        raise ValueError("PCAP SIP/NG sem contadores válidos")
    frames = list(pcap_records(original, minimum=MIN_FRAME, maximum=MAX_FRAME, full=True))
    if len(frames) != int(counts[0]):
        raise ValueError("contagem do PCAP SIP/NG diverge do tcpdump")
    wall_counts = lifecycle_datagrams((parse_udp(frame) for epoch, frame in frames if start <= epoch / 1e9 <= stop), ports)
    mono_counts = lifecycle_datagrams((parse_udp(frame) for _, frame in selected), ports)
    if not all(mono_counts[key] and mono_counts[key] == wall_counts[key] for key in mono_counts):
        raise ValueError("datagramas SIP/NG não coincidem nas duas capturas")
    return selected, wall, protocol, digest(original)


def audit_samples(proof, window, plan, shards, sessions):
    directory = proof / "rtp-samples"
    captured = read(directory / "report.json")["samples"]
    if len(captured) != 3:
        raise ValueError("a campanha exige três amostras RTP completas")
    peer_pairs = [(shard.uac_ip, shard.uas_ip) for shard in shards]
    minimum = (plan["target_calls"] // len(shards) * 9 + 9) // 10
    result = []
    for index, sample in enumerate(captured):
        item = sample["capture_file"]
        path = directory / item["path"]
        active = tuple(sample["payload_window_epoch"])
        third = (window["end_epoch"] - window["start_epoch"]) / 3
        segment = window["start_epoch"] + index * third
        if (path.parent != directory or digest(path) != item["sha256"] or path.stat().st_size != item["bytes"]
                or sample["capture_log_dropped"] or not segment <= active[0] < active[1] <= segment + third):
            raise ValueError(f"metadados ou posição do recorte inválidos em {path.name}")
        rows = audit_payload(path, shards, stream_delays=True, codec=CODEC, window=active)
        binding = verify_flow_bindings(path, sessions, payload_type=18, window=active)
        metrics = analyze_rtp(path, uac_ip=[a for a, _ in peer_pairs], uas_ip=[b for _, b in peer_pairs],
                              sbc_ip=SBC_IP, window=active, shard_pairs=peer_pairs)
        delay = metrics["forwarding_delay_by_direction_ms"]
        valid = sample_complete(rows, binding["same_dialogue_pairs"], delay, minimum, len(shards))
        result.append({"complete": valid, "sha256": item["sha256"], "metrics": metrics})
    return result


def cdr_binding(proof, records, completed):
    journal = proof / "cdr/calls.log"
    fingerprint = digest(journal)
    queue = read(proof / "queue-result.json")["runtime_evidence"]
    _, rows = parse_journal(journal.read_bytes())
    origins = set()
    for _, frame in records:
        packet = parse_udp(frame)
        if packet.dst == SBC_IP and packet.sport == packet.dport == 5060:
            call, _, method, status = parser_sip(packet.payload)
            if method == b"INVITE" and status is None:
                origins.add(sha256(call).hexdigest())
    recorded = {row["origin"] for row in rows}
    if (len(origins) != completed or not origins <= recorded or len(recorded - origins) != 9
            or queue["cdr"]["sha256"] != fingerprint or queue["cdr_spool"]["status"] != "PASS"):
        raise ValueError("origens SIP da carga não conferem com os CDRs reconciliados")
    return {"completed": completed, "fixture_calls": len(recorded - origins), "journal_sha256": fingerprint,
            "postgres": queue["cdr_spool"]["postgres"]}


def call_rate(records, wall, window):
    attempts = {}
    established = {}
    for _, frame in records:
        packet = parse_udp(frame)
        if not (packet.sport == packet.dport == 5060 and SBC_IP in (packet.src, packet.dst)):
            continue
        call, cseq, method, status = parser_sip(packet.payload)
        if method != b"INVITE":
            continue
        if packet.dst == SBC_IP and status is None:
            attempts.setdefault((call, cseq), wall[frame])
        elif packet.src == SBC_IP and status == 200:
            established.setdefault((call, cseq), wall[frame])
    duration = window["end_epoch"] - window["start_epoch"]
    counters = {label: sum(window["start_epoch"] <= stamp < window["end_epoch"] for stamp in values.values())
                for label, values in (("attempted", attempts), ("established", established))}
    return {"count": counters, "caps": {label: count / duration for label, count in counters.items()}}


def audit(proof, reference):
    if digest(reference) != REFERENCE or (proof / "package-result.txt").read_text().strip() != (
            "PASS package installed, selected and removed"
    ):
        raise ValueError("referência c1640, transição ou rollback sem prova")
    archive = read(reference)
    measure = read(proof / "c1640-load/measurement.json")
    plan_path = proof / "c1640-load/plan.json"
    plan = read(plan_path)
    if digest(plan_path) != measure["plan_sha256"] or plan["reference_sha256"] != REFERENCE:
        raise ValueError("manifesto do plano de chamadas divergente")
    p4 = archive["p4"]
    layout = CapacityLayout(tuple(Daemon(**row) for row in p4["daemons"]), p4["ingress_trunk_sets"],
                            {int(key): value for key, value in p4["calls_target_by_ng_port"].items()}, True)
    shards = [Shard(**row) for row in archive["parameters"]["shards"]]
    expected = plan["schedule"]["calls_per_shard"]
    window = measure["window"]
    for file, external in (("native-host-observations.tsv", False), ("native-external-host-observations.tsv", True)):
        reject_observed_host_contention(proof / file, window, require_coverage=True, native=True, external=external)
    records, wall, protocol, sip_pcap_hash = selective_records(proof, measure, layout, shards)
    origin = records[0][0]
    packets = (((tick - origin) / 1e9, frame, 1) for tick, frame in records)
    lifecycle = audit_records(packets, layout, shards, expected, END, expected_packets=len(records),
                              payload_type=18, rtpmap=CODEC_PROFILE[CODEC]["rtpmap"], marker_port=MARKER_PORT,
                              marker_source_port=None, include_bye_frames=True)
    sessions = lifecycle.pop("media_sessions")
    cdr = cdr_binding(proof, records, sum(expected))
    ticks = {tick for tick, frame in records if window["start_epoch"] <= wall[frame] < window["end_epoch"]}
    latency = sip_setup(records, sum(expected), invite_ticks=ticks)
    wall_bound = []
    epochs = {tick - origin: wall[frame] for tick, frame in records}
    for session in sessions:
        projected = {**session, **{key: epochs[round(session[key] * 1e9)]
                                   for key in ("offered", "answered", "deleted", "delete_request")}}
        projected["closed"] = max(projected["deleted"], *(wall[records[index - 1][1]]
                                  for index in session["bye_reply_frames"])) + 0.25
        wall_bound.append(projected)
    samples = audit_samples(proof, window, plan, shards, wall_bound)
    instances = {int(port): (value["pid"], value["start_ticks"]) for port, value in measure["generation"]["media"].items()}
    system = summarize(proof / "c1640-load/sampler.jsonl", [16, 18, 20, 22], plan["cpus"],
                       window_epoch=(window["start_epoch"], window["end_epoch"]), rtpengine_instances=instances)
    media = media_replay(proof, {"schedule": plan["schedule"], "window": window}, proof / "clock-control",
                         records, origin, sessions, CODEC)
    resources_valid = (
        system["valid"] and system["process_scope"] == "pid_start_ticks_tree_session"
        and system["cpu"]["allocated_wall_s"] >= window["end_epoch"] - window["start_epoch"] - 2.5
        and system["cpu"]["host_selected_avg_steal_pct"] <= 5
        and not generator_cpu_limited({
            "sipp_max_process_core_pct": system["cpu"].get("sipp_max_process_core_avg_pct"),
            "gen_sipp_cpu_avg_pct": system["cpu"].get("generator_process_cpu_avg_pct_of_allocated"),
        })
    )
    return {"status": "COMPONENTS_PASS_PENDING_CAPACITY_COMPARISON"
            if media["status"] == "PASS" and all(row["complete"] for row in samples)
            and all(row["p99_ms"] <= 200 for row in latency.values()) and resources_valid else "FAIL",
            "capacity_eligible": False, "window": window, "sip_p99": latency, "cdr": cdr,
            "call_rate": call_rate(records, wall, window), "sessions": system["ng_max"],
            "sbc_process_scope": "media_and_signaling_without_management_process_cpu",
            "media": media, "payload_samples": samples, "resources": system, "lifecycle": lifecycle,
            "control_sha256": protocol["inputs_sha256"], "sip_capture_sha256": sip_pcap_hash}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proof", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    result = audit(args.proof, args.reference)
    with args.output.open("x") as output:
        json.dump(result, output, indent=2)
        output.write("\n")
    if result["status"] == "FAIL":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
