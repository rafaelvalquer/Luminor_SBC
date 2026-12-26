#!/usr/bin/env python3
"""Verifica SIP, PCMA e NG com SIPp no guest e com o SBC no host."""

import argparse
from collections import defaultdict
import json
import math
from pathlib import Path
import sys

from audit_virtio_probe import counters, field, verify_topology
from audit_veth_bridge import capture, datagrams
from virtio_bridge_host import DRAIN_PROFILE, SBC_CPUS, QEMU_CPUS, recorded_load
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


def ng_dialogues(path):
    requests, replies = {}, {}
    cycles = defaultdict(list)
    operations = (b"offer", b"answer", b"delete")
    for at, raw, linktype in _iter_pcap(path, strict_records=True):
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


def closed_ingress(cycles):
    sessions = defaultdict(list)
    for offer, answer, delete in cycles.values():
        caller = media_address(offer[2][b"sdp"])
        callee = media_address(answer[2][b"sdp"])
        relay_offer = media_address(offer[3][b"sdp"])
        relay_answer = media_address(answer[3][b"sdp"])
        if (caller[0] != UAC_IP or callee[0] != UAS_IP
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


def verify_load(root, capture_path):
    profile, load = recorded_load(root)
    expected = load.expected_calls
    sip_duration = load.call_seconds
    if profile == DRAIN_PROFILE:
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


def analyze(root):
    proof = verify_topology(root)
    profile, load = recorded_load(root)
    if profile != "c10" and field(proof, "LOAD_PROFILE") != profile:
        raise ValueError("perfil informado pelo guest diverge do host")
    expected = load.expected_calls
    host_path, _, host_count = capture(root, "host")
    guest_path, _, guest_count = capture(root / "guest", "guest")
    window, sip, sipp = verify_load(root, host_path)
    peers = {UAC_IP, UAS_IP}
    wire, active = datagrams(host_path, host_count, window, peers)
    guest, _ = datagrams(guest_path, guest_count, window, peers)
    if wire != guest:
        raise ValueError(f"TAP e VirtIO divergem em {(wire - guest).total()}/{(guest - wire).total()} datagramas")
    records = active.total()
    del wire, active, guest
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
    pcma = audit_payload(host_path, [{"uac_ip": UAC_IP, "uas_ip": UAS_IP}], window=window,
                         closed_ingress_ms=closed_ingress(cycles))
    for row in pcma:
        if (not row["matched"] or any(row[key] for key in (
            "payload_mismatches", "time_inversions", "ingress_only", "egress_only",
            "duplicate_ingress_candidates", "duplicate_egress_candidates"
        ))):
            raise ValueError(f"encaminhamento PCMA divergente em {row['direction']}: {row}")
    rtp = analyze_rtp(host_path, uac_ip=UAC_IP, sbc_ip=SBC_IP, uas_ip=UAS_IP, window=window)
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
    try:
        print(json.dumps(analyze(parser.parse_args().out), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(str(exc))
