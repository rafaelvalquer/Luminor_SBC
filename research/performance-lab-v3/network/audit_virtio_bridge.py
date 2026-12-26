#!/usr/bin/env python3
"""Verifica SIP, PCMA e NG com SIPp no guest e com o SBC no host."""

import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
import sys

from audit_virtio_probe import counters, field, verify_topology
from audit_veth_bridge import capture, datagrams
from virtio_bridge_host import DRAIN_PROFILES, SHARDED_PROFILES, SBC_CPUS, QEMU_CPUS, recorded_load, recorded_shards
from audit_pcma_payload import audit as audit_payload
from analyze_ng_capture import ng_commands
from bridge_capture import media_address, read_ng
from experiment import parse_sipp_csv
from rtp_analysis import _ipv4_udp, _iter_pcap, analyze_rtp
from scenarios import SBC_IP, UAC_IP, UAS_IP
import sip_analysis
import system_sampler


def data(path):
    return json.loads(path.read_text())


def sip_dialogues(messages, caller, callee):
    dialogues = defaultdict(list)
    for msg in messages:
        dialogues[msg.call_id].append(msg)
    confirmed = 0
    for messages in dialogues.values():
        sent = [msg for msg in messages if msg.src == caller and msg.kind == "request"]
        received = [msg for msg in messages if msg.src == callee and msg.status == 200]
        invite = next((msg for msg in sent if msg.method == msg.cseq_method == "INVITE" and not msg.to_tag), None)
        if invite is None or not invite.from_tag or not invite.branch:
            continue
        answer = next((msg for msg in received if msg.cseq_method == "INVITE"
                       and msg.cseq == invite.cseq and msg.branch == invite.branch
                       and msg.from_tag == invite.from_tag and msg.to_tag and msg.at >= invite.at), None)
        if answer is None:
            continue
        tags = answer.from_tag, answer.to_tag
        ack = next((msg for msg in sent if msg.method == msg.cseq_method == "ACK" and msg.cseq == invite.cseq
                    and (msg.from_tag, msg.to_tag) == tags and msg.at >= answer.at), None)
        if ack is None:
            continue
        bye = next((msg for msg in sent if msg.method == msg.cseq_method == "BYE" and msg.cseq > invite.cseq
                    and msg.branch and (msg.from_tag, msg.to_tag) == tags and msg.at >= ack.at), None)
        if bye is not None and any(msg.cseq_method == "BYE" and msg.cseq == bye.cseq and msg.branch == bye.branch
                                   and (msg.from_tag, msg.to_tag) == tags and msg.at >= bye.at for msg in received):
            confirmed += 1
    return confirmed


def ng_dialogues(path, expected_records=None):
    requests, replies = {}, {}
    cycles = defaultdict(list)
    operations = (b"offer", b"answer", b"delete")
    records = 0
    for records, (at, raw, linktype) in enumerate(_iter_pcap(path, strict_records=True), 1):
        packet = _ipv4_udp(raw, linktype)
        if packet is None:
            raise ValueError("captura NG contém datagrama inválido")
        src, dst, sport, dport, payload, _ = packet
        if src != "127.0.0.1" or dst != "127.0.0.1":
            raise ValueError("controle NG fora do loopback")
        cookie, message = read_ng(payload)
        if dport == 2223 and message.get(b"command") in operations:
            key = sport, cookie
            _, original = requests.setdefault(key, (at, message))
            if message != original:
                raise ValueError("retransmissão NG divergente")
        elif sport == 2223 and (dport, cookie) in requests:
            if message.get(b"result") != b"ok":
                raise ValueError("resposta NG sem confirmação")
            response_key = dport, cookie
            _, original = replies.setdefault(response_key, (at, message))
            if message != original:
                raise ValueError("retransmissão de resposta NG divergente")
    if expected_records is not None and records != expected_records:
        raise ValueError("contagem do PCAP NG diverge do log de captura")
    for key, (sent, request) in requests.items():
        reply = replies.get(key)
        call_id = request.get(b"call-id")
        if reply is None or reply[0] < sent or not isinstance(call_id, bytes) or not call_id:
            raise ValueError("operação NG sem identidade ou resposta em ordem")
        cycles[call_id].append((sent, reply[0], request, reply[1]))
    for cycle in cycles.values():
        cycle.sort(key=lambda event: event[0])
        if (tuple(req[b"command"] for _, _, req, _ in cycle) != operations
                or any(first[1] > second[0] for first, second in zip(cycle, cycle[1:]))):
            raise ValueError("operações NG fora de ordem no mesmo Call-ID")
    return cycles


def closed_ingress(cycles, pairs=((UAC_IP, UAS_IP),)):
    sessions = defaultdict(list)
    for offer, answer, delete in cycles.values():
        caller = media_address(offer[2][b"sdp"])
        callee = media_address(answer[2][b"sdp"])
        relay_offer = media_address(offer[3][b"sdp"])
        relay_answer = media_address(answer[3][b"sdp"])
        if ((caller[0], callee[0]) not in pairs
                or relay_offer[0] != SBC_IP or relay_answer[0] != SBC_IP):
            raise ValueError("endereços do plano de mídia NG incompatíveis com o Bridge")
        sessions[(*caller, *relay_answer)].append((offer[0], delete[1]))
        sessions[(*callee, *relay_offer)].append((offer[0], delete[1]))

    def elapsed_ms(flow, when):
        owners = [(opened, deleted) for opened, deleted in sessions.get(flow, ()) if opened <= when]
        if not owners:
            return None
        opened, deleted = max(owners)
        if any(previous_start < opened <= previous_end for previous_start, previous_end in owners):
            raise ValueError("reuso simultâneo da tupla NG")
        # Exclua o ingresso somente se o NG confirmou o DELETE da alocação
        # mais recente desta mesma tupla.
        return (when - deleted) * 1000 if when >= deleted else None

    return elapsed_ms


def negotiated_media_owner(cycles):
    routes = {}
    for call_id, (offer, answer, _) in cycles.items():
        caller = media_address(offer[2][b"sdp"])
        callee = media_address(answer[2][b"sdp"])
        relay_offer = media_address(offer[3][b"sdp"])
        relay_answer = media_address(answer[3][b"sdp"])
        for flow in ((*caller, *relay_answer), (*relay_offer, *callee),
                     (*callee, *relay_offer), (*relay_answer, *caller)):
            if flow in routes:
                raise ValueError("reuso de tupla RTP impede prova por diálogo NG")
            routes[flow] = call_id, offer[0]

    def owner(flow, at):
        record = routes.get(flow)
        if record is None or at < record[1]:
            raise ValueError(f"tupla RTP sem alocação NG no instante da captura: {flow}")
        return record[0]

    return owner


def verify_load(root, capture_path):
    profile, load = recorded_load(root)
    if profile in SHARDED_PROFILES:
        return verify_sharded_load(root, capture_path, profile, load, recorded_shards(root))
    expected = load.expected_calls
    sip_duration = load.call_seconds
    if profile in DRAIN_PROFILES:
        sip_duration += data(root / "bridge-inputs.json")["rtp_quiet_ms"] / 1000
    target = round(load.target_caps * sip_duration)
    pairs = {"ingress": (UAC_IP, SBC_IP), "egress": (SBC_IP, UAS_IP)}
    messages = {leg: sip_analysis.read_messages(capture_path, *endpoints) for leg, endpoints in pairs.items()}
    invites = [msg.at for msg in messages["ingress"] if msg.src == UAC_IP and msg.method == "INVITE" and not msg.to_tag]
    if not invites:
        raise ValueError("captura no TAP sem INVITE")
    start = min(invites) + load.call_seconds + load.settle_seconds
    window = start, start + load.window_seconds
    observed = {leg: sip_analysis.analyze_leg(messages[leg], *endpoints, window) for leg, endpoints in pairs.items()}
    exits = data(root / "guest/sipp-status.json")
    for leg, role in (("ingress", "uac"), ("egress", "uas")):
        stats = parse_sipp_csv(root / f"guest/{role}.csv")
        wire = observed[leg]
        wire["confirmed_dialogues"] = sip_dialogues(messages[leg], *pairs[leg])
        active = wire["active_calls"]
        sustained = active["avg"] >= 9 if profile == "c10" else (
            abs(active["avg"] - target) <= 2 and active["min"] >= math.ceil(0.9 * target)
        )
        if (exits[role + "_exit"] not in (0, 253) or stats.get("successful_cumulative") != expected
                or stats.get("failed_cumulative") != 0
                or any(wire[key] != expected for key in ("attempts_total", "established_total", "completed_total"))
                or not load.target_caps - 0.1 <= wire["caps_observed"] <= load.target_caps + 0.1
                or not sustained
                or wire["confirmed_dialogues"] != expected):
            raise ValueError(f"carga ou ciclo SIP divergente na perna {leg}")
    return window, observed, exits


def check_phases(observed_ms, shards, tolerance_ms):
    if len(observed_ms) != len(shards) or not observed_ms or any(
        right <= left for left, right in zip(observed_ms, observed_ms[1:])
    ):
        raise ValueError("fases SIPp sem quatro lançamentos em ordem")
    first = observed_ms[0]
    offsets = [round(at - first, 3) for at in observed_ms]
    if any(abs(offset - row["offset_ms"]) > tolerance_ms for offset, row in zip(offsets, shards)):
        raise ValueError(f"fases SIPp divergentes do plano de quatro shards: {offsets} ms")
    return offsets


def sustained_stagger(invites, window, shards):
    start, end = window
    period_ms = shards[0]["period_ms"]
    cohorts = [cohort for cohort in zip(*invites) if start <= min(cohort) and max(cohort) < end]
    expected = round((end - start) * 1000 / period_ms)
    if len(cohorts) < expected - 2:
        raise ValueError(f"coortes SIPp completas insuficientes na janela: {len(cohorts)}/{expected}")
    offsets = [check_phases([at * 1000 for at in cohort], shards, 50) for cohort in cohorts]
    max_period_error = max(
        abs((after - before) * 1000 - period_ms) for previous, following in zip(cohorts, cohorts[1:])
        for before, after in zip(previous, following)
    )
    if max_period_error > 100:
        raise ValueError(f"período SIPp na janela divergiu até {max_period_error:.3f} ms")
    return {
        "complete_cohorts": len(cohorts),
        "phase_range_by_shard_ms": [[min(values), max(values)] for values in zip(*offsets)],
        "max_period_error_ms": round(max_period_error, 3),
    }


def verify_sharded_load(root, capture_path, profile, load, shards):
    callers = [row["uac_ip"] for row in shards]
    callees = [row["uas_ip"] for row in shards]
    pairs = {"ingress": (callers, SBC_IP), "egress": (SBC_IP, callees)}
    messages = {leg: sip_analysis.read_messages(capture_path, *endpoints) for leg, endpoints in pairs.items()}
    initial_invites = {caller: {} for caller in callers}
    for msg in messages["ingress"]:
        if msg.src in initial_invites and msg.kind == "request" and msg.method == msg.cseq_method == "INVITE" and not msg.to_tag:
            initial_invites[msg.src].setdefault(msg.call_id, msg.at)
    if not all(initial_invites.values()):
        raise ValueError("INVITE inicial ausente em um dos shards")
    invites = [list(initial_invites[caller].values()) for caller in callers]
    wire_offsets = check_phases([times[0] * 1000 for times in invites], shards, 50)
    proof = (root / "guest-proof.log").read_text()
    if field(proof, "LOAD_PROFILE") != profile:
        raise ValueError("perfil do guest diverge do manifesto de shards")
    launch = json.loads(field(proof, "SHARD_LAUNCH"))
    if [row["index"] for row in launch] != [row["index"] for row in shards]:
        raise ValueError("ordem de lançamento dos shards divergente")
    launch_offsets = check_phases([row["launch_ns"] / 1_000_000 for row in launch], shards, 25)
    start = invites[0][0] + load.call_seconds + shards[-1]["offset_ms"] / 1000 + load.settle_seconds
    window = start, start + load.window_seconds
    cadence = sustained_stagger(invites, window, shards)
    observed = {leg: sip_analysis.analyze_leg(messages[leg], *endpoints, window) for leg, endpoints in pairs.items()}
    exits = data(root / "guest/sipp-status.json")
    per_shard = []
    counts = ("attempts_total", "established_total", "completed_total")
    shard_caps = load.target_caps / len(shards)
    sip_duration = load.call_seconds
    if profile in DRAIN_PROFILES:
        sip_duration += data(root / "bridge-inputs.json")["rtp_quiet_ms"] / 1000
    for row in shards:
        index = row["index"]
        report = {"index": index, "wire_phase_ms": wire_offsets[index], "guest_launch_phase_ms": launch_offsets[index]}
        endpoints = {"ingress": (row["uac_ip"], SBC_IP), "egress": (SBC_IP, row["uas_ip"])}
        for leg, role in (("ingress", "uac"), ("egress", "uas")):
            start_ip, end_ip = endpoints[leg]
            peer = start_ip if role == "uac" else end_ip
            shard_messages = [msg for msg in messages[leg] if peer in (msg.src, msg.dst)]
            wire = sip_analysis.analyze_leg(shard_messages, start_ip, end_ip, window)
            wire["confirmed_dialogues"] = sip_dialogues(shard_messages, start_ip, end_ip)
            label = f"{role}_{index}"
            stats = parse_sipp_csv(root / f"guest/{label}.csv")
            target = round(shard_caps * sip_duration)
            if (exits[f"{label}_exit"] not in (0, 253) or stats.get("successful_cumulative") != row["calls"]
                    or stats.get("failed_cumulative") != 0 or wire["confirmed_dialogues"] != row["calls"]
                    or any(wire[key] != row["calls"] for key in counts)
                    or abs(wire["caps_observed"] - shard_caps) > 0.1
                    or abs(wire["active_calls"]["avg"] - target) > 1
                    or wire["active_calls"]["min"] < math.ceil(0.9 * target)):
                raise ValueError(f"carga ou ciclo SIP divergente no {label}: {wire['active_calls']}")
            report[leg] = wire
        per_shard.append(report)
    target = round(load.target_caps * sip_duration)
    for leg, wire in observed.items():
        if (any(wire[key] != load.expected_calls for key in counts)
                or abs(wire["caps_observed"] - load.target_caps) > 0.1
                or abs(wire["active_calls"]["avg"] - target) > 2
                or wire["active_calls"]["min"] < math.ceil(0.9 * target)):
            raise ValueError(f"carga agregada SIP divergente na perna {leg}")
    return window, {**observed, "shards": per_shard, "stagger": cadence}, exits


def verify_ng(root, window, shards, expected):
    ng_path, ng_log, _ = capture(root, "ng")
    control = ng_commands(ng_path, ng_log, window=window)
    cycles = ng_dialogues(ng_path)
    control["confirmed_call_ids"] = len(cycles)
    if (control["confirmed_call_ids"] != expected or control["orphan_reply_cookies"]
            or control["unanswered_in_window"]
            or any(row.get("no_reply") for op, row in control["commands"].items() if op != "ping")
            or any(control["commands"].get(op, {}).get("requests") != expected
                   or control["commands"].get(op, {}).get("ok") != expected
                   for op in ("offer", "answer", "delete"))):
        raise ValueError("ciclo NG incompleto")
    if (data(root / "ng-drain.json") != {"calls": [], "count": 0, "limit_reached": False}
            or data(root / "ng-stopped.json") != {"listening": False}):
        raise ValueError("sessões NG ou listener residuais")
    if len(shards) > 1:
        control["shard_call_ids"] = verify_shard_routes(cycles, shards)
    return control, cycles


def verify_shard_routes(cycles, shards):
    planned = {(row["uac_ip"], row["uas_ip"]): row for row in shards}
    counts = Counter()
    for offer, answer, _ in cycles.values():
        caller = media_address(offer[2][b"sdp"])
        callee = media_address(answer[2][b"sdp"])
        pair = caller[0], callee[0]
        row = planned.get(pair)
        relays = [media_address(operation[3][b"sdp"]) for operation in (offer, answer)]
        if (row is None or not row["uac_rtp_min"] <= caller[1] <= row["uac_rtp_max"]
                or not row["uas_rtp_min"] <= callee[1] <= row["uas_rtp_max"]
                or any(ip != SBC_IP or not 12000 <= port <= 14512 for ip, port in relays)):
            raise ValueError(f"par ou faixa RTP fora do plano NG: {caller}, {callee}, {relays}")
        counts[pair] += 1
    if any(counts[pair] != row["calls"] for pair, row in planned.items()):
        raise ValueError("quantidade de ciclos NG por par diverge do plano")
    return [counts[pair] for pair in planned]


def analyze_load(root):
    verify_topology(root)
    _, load = recorded_load(root)
    shards = recorded_shards(root)
    host_path, _, _ = capture(root, "host")
    window, sip, sipp = verify_load(root, host_path)
    control, _ = verify_ng(root, window, shards, load.expected_calls)
    return {"status": "PASS", "window": window, "sip": sip, "SIPp_exit_codes": sipp, "ng": control}


def analyze(root):
    proof = verify_topology(root)
    profile, load = recorded_load(root)
    if profile != "c10" and field(proof, "LOAD_PROFILE") != profile:
        raise ValueError("perfil informado pelo guest diverge do host")
    expected = load.expected_calls
    shards = recorded_shards(root)
    pairs = [(row["uac_ip"], row["uas_ip"]) for row in shards]
    host_path, _, host_count = capture(root, "host")
    guest_path, _, guest_count = capture(root / "guest", "guest")
    window, sip, sipp = verify_load(root, host_path)
    peers = {ip for pair in pairs for ip in pair}
    wire, active = datagrams(host_path, host_count, window, peers)
    guest, _ = datagrams(guest_path, guest_count, window, peers)
    if wire != guest:
        raise ValueError(f"TAP e VirtIO divergem em {(wire - guest).total()}/{(guest - wire).total()} datagramas")
    records = active.total()
    del wire, active, guest
    control, cycles = verify_ng(root, window, shards, expected)
    media_owner = negotiated_media_owner(cycles) if profile in SHARDED_PROFILES else None
    pcma = audit_payload(host_path, shards, window=window, closed_ingress_ms=closed_ingress(cycles, pairs),
                         packet_owner=media_owner)
    for row in pcma:
        if (not row["matched"] or any(row[key] for key in (
            "payload_mismatches", "time_inversions", "ingress_only", "egress_only",
            "duplicate_ingress_candidates", "duplicate_egress_candidates"
        ))):
            raise ValueError(f"encaminhamento PCMA divergente em {row['direction']}: {row}")
    callers, callees = zip(*pairs)
    rtp = analyze_rtp(host_path, uac_ip=list(callers), sbc_ip=SBC_IP, uas_ip=list(callees),
                      window=window, shard_pairs=pairs)
    rtp.pop("flows_sample", None)
    if not rtp["available"] or any(
        row["payload_types"] != [8] or not row["adjacent_packets"]
        or row["adjacent_packets"] != row["adjacent_160_ticks"]
        or row["lost_estimate"] or row["duplicates"] or row["out_of_order"]
        for row in rtp["directions"].values()
    ):
        raise ValueError("descontinuidade de RTP nas capturas do TAP")
    guest_pre = json.loads(field(proof, "BEFORE"))
    guest_post = json.loads(field(proof, "AFTER"))
    if any(len(rows) != 1 or rows[0].get("parentbus") != "virtio" for rows in (guest_pre, guest_post)):
        raise ValueError("inventário do guest sem barramento VirtIO")
    if int(field(proof, "END_NS")) <= int(field(proof, "START")):
        raise ValueError("execução SIPp sem intervalo positivo no relógio do guest")
    system = system_sampler.summarize(root / "sampler.jsonl", list(SBC_CPUS), list(QEMU_CPUS), window_epoch=window)
    if not system["valid"] or system["window_samples"] < load.window_seconds - 5:
        raise ValueError("amostragem do SBC insuficiente na janela")
    return {
        "status": "PASS", "calls": expected, "SIPp_exit_codes": sipp,
        "host_window_start": window[0], "host_window_end": window[1],
        "capture_packets_each_side": host_count, "host_window_packets": records,
        "sip": sip, "ng": control, "pcma": pcma, "rtp": rtp,
        "host_tap": counters(data(root / "host-link-before.json"), data(root / "host-link-after.json"), "p5tap"),
        "guest": counters(guest_pre, guest_post, "p5guest"), "system": system,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--load-only", action="store_true")
    options = parser.parse_args()
    try:
        print(json.dumps((analyze_load if options.load_only else analyze)(options.out), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(str(exc))
