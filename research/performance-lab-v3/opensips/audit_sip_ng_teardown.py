#!/usr/bin/env python3
"""Relaciona BYE e NG no Bridge PCMA pelas duas pernas e pelos endpoints RTP."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import sys

from audit_ng_drain import WIRE, audit as audit_ng

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))
from rtp_analysis import _ipv4_udp, _iter_pcap

PEER = re.compile(r"^\[(\d+\.\d+)\] \S+: \[([^/]+)/((?:from|to)_tag)/1 port (\d+)\]: "
                  r"\[core\] Confirmed peer address as ([\d.]+):(\d+)\s*$")
TAG = re.compile(r";\s*tag=([^;\s]+)", re.IGNORECASE)
BRANCH = re.compile(r";\s*branch=([^;\s,]+)", re.IGNORECASE)
HEADER_LINK = "x-luminor-inbound-call-id"


@dataclass(frozen=True)
class SIP:
    frame: int
    time: float
    path: tuple
    call: str
    method: str
    code: str
    seq: str
    branch: str
    tags: tuple
    linked_call: str
    sdp: tuple | None

    def transaction(self):
        path = self.path[::-1] if self.code else self.path
        return path, self.call, self.seq, self.branch, self.tags[0]


def parse_sip(frame, timestamp, datagram, *, sdp_parser=None):
    src, dst, sport, dport, body, _ = datagram
    if sport != 5060 or dport != 5060:
        return None
    headers, sep, sdp = body.partition(b"\r\n\r\n")
    if not sep or b"SIP/2.0" not in headers:
        return None
    first, *lines = headers.decode("ascii").split("\r\n")
    fields = {}
    for line in lines:
        name, delim, value = line.partition(":")
        if delim:
            fields.setdefault(name.lower(), value.strip())
    seq, method = fields["cseq"].split()
    if method not in {"INVITE", "BYE"}:
        return None
    code = first.split()[1] if first.startswith("SIP/2.0 ") else ""
    if not code and not first.startswith(method + " "):
        raise ValueError(f"método SIP divergente no quadro {frame}")
    tags = tuple(match[1] if (match := TAG.search(fields[key])) else "" for key in ("from", "to"))
    branch = BRANCH.search(fields["via"])
    audio = None
    if method == "INVITE" and sdp:
        ips = re.findall(rb"^c=IN IP4 ([\d.]+)\r?$", sdp, re.M)
        if len(ips) == 1 and sdp_parser is not None:
            audio = sdp_parser(sdp)
        elif len(ips) == 1:
            media = re.findall(rb"^m=audio (\d+) RTP/AVP 8\r?$", sdp, re.M)
            if len(media) == 1:
                audio = ips[0].decode(), int(media[0])
    return SIP(frame, timestamp, ((src, sport), (dst, dport)), fields["call-id"], method,
               code, seq, branch[1] if branch else "", tags, fields.get(HEADER_LINK, ""), audio)


def leg(messages):
    invites = [m for m in messages if m.method == "INVITE" and not m.code and not m.tags[1]]
    if not invites or len({(m.transaction(), m.sdp, m.linked_call) for m in invites}) != 1:
        return None
    invite = invites[0]
    answers = [m for m in messages if m.method == "INVITE" and m.code == "200" and m.tags[1]
               and m.time >= invite.time and m.transaction() == invite.transaction()]
    if not answers or len({(m.tags, m.sdp) for m in answers}) != 1:
        return None
    answer = answers[0]
    if not invite.branch or not invite.sdp or not answer.sdp or not all(answer.tags):
        return None
    requests = {}
    for msg in messages:
        if (msg.method != "BYE" or msg.time < answer.time or not msg.branch
                or set(msg.tags) != set(answer.tags) or msg.path not in {invite.path, invite.path[::-1]}):
            continue
        key = msg.transaction(), msg.tags[1]
        if not msg.code:
            requests.setdefault(key, msg)
        elif msg.code == "200" and key in requests and msg.time >= requests[key].time:
            return invite, answer, requests[key], msg
    return invite, answer, None, None


def read_peer_log(path):
    confirmed = defaultdict(list)
    offered, deleted = defaultdict(list), defaultdict(list)
    answers, replies = set(), set()
    with path.open(encoding="utf-8") as log:
        for line in log:
            if match := PEER.match(line):
                at, call, side, relay, ip, port = match.groups()
                confirmed[side, ip, int(port), int(relay)].append((float(at), call))
            elif (match := WIRE.match(line)) and match["call"]:
                if match["command"] == "answer":
                    (answers if match["action"] == "Received command" else replies).add(match["call"])
                if match["action"] != "Received command":
                    continue
                target = {"offer": offered, "delete": deleted}.get(match["command"])
                if target is not None:
                    target[match["call"]].append(float(match["epoch"]))
    return confirmed, offered, deleted, answers & replies


def candidates(left, right, confirmed, offered, sbc):
    upstream, downstream = left[0].sdp, right[1].sdp
    relay_a, relay_b = left[1].sdp, right[0].sdp
    if (upstream[0] != left[0].path[0][0] or downstream[0] != right[0].path[1][0]
            or relay_a[0] != sbc or relay_b[0] != sbc):
        return set()
    start = max(left[1].time, right[1].time)
    stop = min((m.time for m in (left[2], right[2]) if m), default=float("inf"))
    a = {call for at, call in confirmed["from_tag", *upstream, relay_a[1]] if start <= at < stop}
    b = {call for at, call in confirmed["to_tag", *downstream, relay_b[1]] if start <= at < stop}
    return {call for call in a & b if len(offered[call]) == 1
            and left[0].time <= offered[call][0] <= right[0].time}


def audit(run, sbc):
    result = json.loads((run / "result.json").read_bytes())
    capture, log = run / "capture.pcap", run / "rtpengine.log"
    with capture.open("rb") as stream:
        sha = hashlib.file_digest(stream, "sha256").hexdigest()
    if result["capture_file"]["sha256"] != sha:
        raise ValueError("SHA-256 do PCAP divergiu do registrado na rodada")
    drop_log = (run / "capture.log").read_text(encoding="utf-8")
    if re.findall(r"^(\d+) packets dropped by kernel\s*$", drop_log, re.M) != ["0"]:
        raise ValueError("PCAP sem comprovação de captura sem descartes")
    ng = audit_ng(run)
    if not ng["counts_agree"]:
        raise ValueError("contagens NG divergentes")
    calls, link = defaultdict(list), defaultdict(set)
    for number, (at, data, kind) in enumerate(_iter_pcap(capture, strict_records=True), 1):
        if (packet := _ipv4_udp(data, kind)) and (msg := parse_sip(number, at, packet)):
            calls[msg.call].append(msg)
            if msg.linked_call and msg.method == "INVITE" and not msg.code and msg.path[0][0] == sbc:
                link[msg.linked_call].add(msg.call)

    confirmed, offered, deleted, answered = read_peer_log(log)
    joined, stats, examples = {}, Counter(), {}
    reverse_links = Counter(call for matches in link.values() for call in matches)
    for inbound, outbound in link.items():
        stats["linked_inbound"] += 1
        if len(outbound) != 1 or reverse_links[(peer := next(iter(outbound)))] != 1:
            stats["ambiguous_sip_links"] += 1
            continue
        left, right = leg(calls[inbound]), leg(calls[peer])
        if (left is None or right is None or left[0].path[1][0] != sbc
                or right[0].path[0][0] != sbc or left[1].linked_call != peer):
            stats["incomplete_sip_legs"] += 1
            continue
        if left[3] and right[3]:
            stats["both_byes_200"] += 1
        choices = candidates(left, right, confirmed, offered, sbc) & answered
        if len(choices) != 1:
            stats["ambiguous_ng" if choices else "no_ng_identity"] += 1
            continue
        call = next(iter(choices))
        joined.setdefault(call, []).append((left, right))

    without_delete = []
    residual_byes = Counter()
    for call, pairs in joined.items():
        if len(pairs) != 1:
            stats["reused_ng_identity"] += 1
            continue
        left, right = pairs[0]
        stats["joined_unique_ng"] += 1
        if not (left[3] and right[3]):
            stats["joined_missing_bye_200"] += 1
            continue
        outcome = "with_delete" if deleted[call] else "without_delete"
        stats[outcome] += 1
        if outcome == "without_delete":
            without_delete.append(call)
            if gap := ng["longest_request_gap"]:
                first_bye = min(left[2].time, right[2].time)
                if first_bye < gap["start_epoch"]:
                    residual_byes["before"] += 1
                elif first_bye < gap["end_epoch"]:
                    residual_byes["during"] += 1
                else:
                    residual_byes["after"] += 1
        examples.setdefault(outcome, {"inbound_invite": left[0].frame, "outbound_invite": right[0].frame,
                                      "inbound_bye_200": [m.frame for m in left[2:]],
                                      "outbound_bye_200": [m.frame for m in right[2:]]})
    residual_hash = hashlib.sha256("\n".join(sorted(without_delete)).encode()).hexdigest()
    return {"scope": "Bridge PCMA, SDP e pares BYE/200 por transação",
            "sip_pcap_sha256": sha, "ng_log_sha256": ng["log_sha256"], "counts": dict(stats),
            "full_identity_coverage": stats["joined_unique_ng"] == stats["linked_inbound"]
            == ng["answered_distinct_calls"] > 0,
            "ng_residual_count": ng["retained_calls_stats"],
            "residual_byes_relative_to_longest_ng_gap": dict(residual_byes),
            "residual_candidates_sha256": residual_hash,
            "residual_set_matches_ng_log": residual_hash == ng["candidate_ids_sha256"],
            "example_frames": examples}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--sbc", default="192.168.56.20")
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.run, args.sbc), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        parser.exit(1, f"Correlação SIP/NG indisponível: {exc}\n")


if __name__ == "__main__":
    main()
