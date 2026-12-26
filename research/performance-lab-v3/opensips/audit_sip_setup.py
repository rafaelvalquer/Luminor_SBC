#!/usr/bin/env python3
"""Decompõe o setup do Bridge nos saltos SIP e nos intervalos NG observáveis."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re

from audit_sip_ng_teardown import WIRE, candidates, leg, parse_sip, read_peer_log, _ipv4_udp, _iter_pcap
from sip_analysis import _percentiles


SIP_FIELDS = ("before_outbound_invite", "downstream_setup", "after_downstream_answer")
NG_FIELDS = ("before_offer", "offer_processing", "after_offer", "before_answer", "answer_processing", "after_answer")
DELETE_CORE = re.compile(r"^\[(\d+\.\d+)\] \S+: \[([^\]]+)\]: \[core\] "
                         r"(Deleting entire call|Final packet stats:|--------- Port\s)")


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def sip_packets(pcap):
    for number, (at, data, kind) in enumerate(_iter_pcap(pcap, strict_records=True), 1):
        if (packet := _ipv4_udp(data, kind)) and (msg := parse_sip(number, at, packet)):
            yield msg


def ng_intervals(path):
    times = defaultdict(lambda: defaultdict(list))
    with path.open(encoding="utf-8") as log:
        for line in log:
            match = WIRE.match(line)
            if match and (match["command"] in {"statistics", "ping"}
                          or match["call"] and match["command"] in {"offer", "answer", "delete"}):
                times[match["call"]][match["command"], match["action"]].append(float(match["epoch"]))
    return times


def milliseconds(times, keys):
    return {key: (b - a) * 1000 for key, a, b in zip(keys, times, times[1:])}


def summarize(rows):
    measurements = {"setup": [row["setup"] for row in rows]}
    for field in SIP_FIELDS:
        measurements[field] = [row["sip"][field] for row in rows]
    for field in NG_FIELDS:
        measurements[field] = [row["ng"][field] for row in rows if row["ng"] is not None]
    measurements["first_trying"] = [row["trying_ms"] for row in rows if row["trying_ms"] is not None]
    slow = [row for row in rows if row["setup"] > 200]
    return {"dialogs": len(rows), "with_ng_intervals": len(measurements["offer_processing"]),
            "elapsed_ms": {field: _percentiles(values) for field, values in measurements.items()},
            "over_200ms": len(slow), "over_200ms_longest_sip_interval": dict(Counter(
                max(row["sip"], key=row["sip"].get) for row in slow)),
            "over_200ms_longest_ng_annotated_interval": dict(Counter(
                max(row["ng"], key=row["ng"].get) for row in slow if row["ng"] is not None))}


def count_relative_to_boundary(rows, boundary):
    counts = Counter({"before": 0, "crossing": 0, "after": 0})
    for row in rows:
        if row["at"] >= boundary:
            counts["after"] += 1
        elif row["answer_at"] <= boundary:
            counts["before"] += 1
        else:
            counts["crossing"] += 1
    return dict(counts)


def activity_during_trying(row, byes, bye_replies, ng_times):
    if row["trying_ms"] is None:
        return None
    start, stop = row["at"], row["at"] + row["trying_ms"] / 1000
    sip = {
        label: sum(start <= msg.time < stop for msg in messages)
        for label, messages in (("paired_bye_requests", byes), ("paired_bye_replies", bye_replies))
    }
    ng = Counter()
    for events in ng_times.values():
        for (command, action), epochs in events.items():
            ng[f"{action} {command}"] += sum(start <= at < stop for at in epochs)
    return {"epoch": [start, stop], "sip": sip, "ng": dict(ng)}


def first_delete_transaction(deleted, ng_times):
    earliest = min(((at, call) for call, epochs in deleted.items() for at in epochs), default=None)
    if earliest is None:
        return None
    start, call = earliest
    times = ng_times[call]
    requests, replies = times["delete", "Received command"], times["delete", "Replying to"]
    reply = replies[0] if requests == [start] and len(replies) == 1 and replies[0] >= start else None
    return {"call": call, "request_epoch": start, "reply_epoch": reply,
            "duration_ms": None if reply is None else (reply - start) * 1000}


def delete_core_intervals(lines, call, start, stop):
    if stop is None:
        return None
    deleting, stats, ports = [], [], []
    for line in lines:
        match = DELETE_CORE.match(line)
        if match and match[2] == call and start <= (at := float(match[1])) <= stop:
            target = {"Deleting entire call": deleting, "Final packet stats:": stats}.get(match[3], ports)
            target.append(at)
    if len(deleting) != 1 or len(stats) != 1 or not ports or not deleting[0] <= stats[0] <= min(ports):
        return None
    return {"port_lines": len(ports), **milliseconds(
        [start, deleting[0], stats[0], max(ports), stop],
        ("request_to_deleting", "deleting_to_final_stats", "final_stats_to_last_port", "last_port_to_reply"))}


def linked_bye_timing(legs, start, stop):
    if legs is None:
        return None
    return {
        name: {"request_frame": request.frame, "reply_frame": reply.frame,
               "request_to_ng_delete_ms": (start - request.time) * 1000,
               "ng_reply_to_sip_reply_ms": None if stop is None else (reply.time - stop) * 1000}
        for name, (_, _, request, reply) in zip(("inbound_leg", "outbound_leg"), legs)
    }


def audit(run, sbc):
    result = json.loads((run / "result.json").read_bytes())
    pcap, log = run / "capture.pcap", run / "rtpengine.log"
    capture_hash = sha256(pcap)
    if capture_hash != result["capture_file"]["sha256"]:
        raise ValueError("SHA-256 do PCAP SIP divergente")
    tcpdump = (run / "capture.log").read_text(encoding="utf-8")
    drops = [line.strip() for line in tcpdump.splitlines() if line.strip().endswith("packets dropped by kernel")]
    if drops != ["0 packets dropped by kernel"]:
        raise ValueError("PCAP SIP sem comprovação de captura sem descartes")
    calls, links = defaultdict(list), defaultdict(set)
    for msg in sip_packets(pcap):
        calls[msg.call].append(msg)
        if msg.linked_call and not msg.code and msg.method == "INVITE" and msg.path[0][0] == sbc:
            links[msg.linked_call].add(msg.call)
    for messages in calls.values():
        messages.sort(key=lambda msg: (msg.time, msg.frame))
    inbound = {call for call, messages in calls.items() if any(
        msg.method == "INVITE" and not msg.code and not msg.tags[1] and msg.path[1][0] == sbc for msg in messages)}
    if inbound != set(links):
        raise ValueError(f"Vínculos SIP incompletos: {len(inbound)} entradas e {len(links)} vínculos")
    reverse = Counter(call for peers in links.values() for call in peers)
    confirmed, offered, deleted, answered = read_peer_log(log)
    ng_times = ng_intervals(log)
    exchanges = [(command, action) for command in ("offer", "answer")
                 for action in ("Received command", "Replying to")]
    rows, ng_legs, byes, bye_replies = [], {}, [], []
    for inbound, peers in links.items():
        if len(peers) != 1 or reverse[(outbound := next(iter(peers)))] != 1:
            raise ValueError("Vínculo SIP ambíguo")
        left, right = leg(calls[inbound]), leg(calls[outbound])
        if (not left or not right or left[0].path[1][0] != sbc or right[0].path[0][0] != sbc
                or left[1].linked_call != outbound or not left[3] or not right[3]):
            raise ValueError("Transações SIP ou encerramento incompletos")
        invite, forwarded, response, answer = left[0], right[0], right[1], left[1]
        events = [invite.time, forwarded.time, response.time, answer.time]
        if events != sorted(events):
            raise ValueError("Ordem temporal das pernas SIP inválida")
        byes.extend((left[2], right[2]))
        bye_replies.extend((left[3], right[3]))
        trying = next((msg for msg in calls[inbound] if msg.method == "INVITE" and msg.code == "100"
                       and msg.transaction() == invite.transaction() and invite.time <= msg.time <= answer.time), None)
        row = {"at": invite.time, "answer_at": answer.time, "setup": (answer.time - invite.time) * 1000,
               "sip": milliseconds(events, SIP_FIELDS), "ng": None,
               "trying_ms": None if trying is None else (trying.time - invite.time) * 1000,
               "frames": [msg.frame for msg in (invite, forwarded, response, answer)]}
        matches = candidates(left, right, confirmed, offered, sbc) & answered
        if len(matches) == 1:
            call = next(iter(matches))
            if call in ng_legs:
                raise ValueError("Identidade NG reutilizada")
            ng_legs[call] = left, right
            ng = ng_times[call]
            if all(len(ng[key]) == 1 for key in exchanges):
                times = [invite.time, ng[exchanges[0]][0], ng[exchanges[1]][0], forwarded.time,
                         response.time, ng[exchanges[2]][0], ng[exchanges[3]][0], answer.time]
                if times == sorted(times):
                    all_fields = (*NG_FIELDS[:3], "downstream_setup", *NG_FIELDS[3:])
                    row["ng"] = milliseconds(times, all_fields)
        rows.append(row)
    first, last = result["window"]["start_epoch"], result["window"]["end_epoch"]
    sustained = [row for row in rows if first <= row["at"] < last]
    original = result["sip_pcap"]["pairs"]["uac_sbc"]
    complete = summarize(rows)
    if (len(rows) != original["completed_total"] or len(sustained) != original["invites_in_window"]
            or complete["elapsed_ms"]["setup"] != original["setup_latency_ms"]):
        raise ValueError("Inventário ou distribuição SIP diverge do relatório original")
    tail = sorted(rows, key=lambda row: row["setup"], reverse=True)[:5]
    attempts = result.get("rtp_capture_attempts", [])
    first_attempt = min((attempt["requested"] for attempt in attempts), default=None)
    bye = min(byes, key=lambda msg: (msg.time, msg.frame))
    first_delete = first_delete_transaction(deleted, ng_times)
    if first_delete:
        call = first_delete.pop("call")
        start, stop = first_delete["request_epoch"], first_delete["reply_epoch"]
        first_delete["sip_bye_timing"] = linked_bye_timing(ng_legs.get(call), start, stop)
        with log.open(encoding="utf-8") as lines:
            first_delete["core_log_intervals_ms"] = delete_core_intervals(lines, call, start, stop)
    slow = [row for row in rows if row["setup"] > 200]
    return {"run_id": result["run_id"], "classification": result["classification"],
            "sip_capture_sha256": capture_hash, "ng_log_sha256": sha256(log),
            "all": complete, "sustained": summarize(sustained),
            "outside_sustained": summarize([row for row in rows if not first <= row["at"] < last]),
            "first_rtp_capture_request": first_attempt,
            "over_200ms_finished_before_first_rtp_capture_request": None if first_attempt is None else sum(
                row["answer_at"] < first_attempt for row in slow),
            "teardown_boundaries": {
                "first_paired_bye": {"epoch": bye.time, "frame": bye.frame},
                "first_ng_delete": first_delete,
                "over_200ms_relative_to_bye": count_relative_to_boundary(slow, bye.time),
                "over_200ms_relative_to_ng_delete": (
                    count_relative_to_boundary(slow, first_delete["request_epoch"]) if first_delete else None),
            },
            "activity_during_worst_first_trying": activity_during_trying(tail[0], byes, bye_replies, ng_times),
            "worst_examples": tail}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--sbc", default="192.168.56.20")
    args = parser.parse_args()
    print(json.dumps(audit(args.run, args.sbc), indent=2))


if __name__ == "__main__":
    main()
