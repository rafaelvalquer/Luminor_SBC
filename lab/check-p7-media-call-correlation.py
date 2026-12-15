"""Correlate lab-only SIP, NG, RTP and RTCP evidence for a PCMA failover."""

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess


CALLER, SBC, PRIMARY, ALTERNATE = ("192.168.56." + x for x in ("10", "20", "30", "31"))


def fields(pcap, display_filter, *names):
    command = ["tshark", "-nr", str(pcap), "-Y", display_filter, "-T", "fields", "-E", "occurrence=f"]
    command.extend(part for name in names for part in ("-e", name))
    return [line.split("\t") for line in subprocess.check_output(command, text=True, timeout=20).splitlines()]


def decode(data):
    if data.startswith(b"{"):
        return json.loads(data)

    def item(offset, depth=0):
        if depth >= 16:
            raise ValueError("unexpected NG nesting")
        kind = data[offset:offset + 1]
        if kind == b"d":
            result = {}
            offset += 1
            while data[offset:offset + 1] != b"e":
                key, offset = item(offset, depth + 1)
                if not isinstance(key, str) or key in result:
                    raise ValueError("invalid NG dictionary key")
                result[key], offset = item(offset, depth + 1)
            return result, offset + 1
        if kind == b"l":
            result = []
            offset += 1
            while data[offset:offset + 1] != b"e":
                value, offset = item(offset, depth + 1)
                result.append(value)
            return result, offset + 1
        if kind == b"i":
            end = data.index(b"e", offset + 1)
            return int(data[offset + 1:end]), end + 1
        colon = data.index(b":", offset)
        count = int(data[offset:colon])
        end = colon + 1 + count
        if count < 0 or end > len(data):
            raise ValueError("invalid NG string length")
        return data[colon + 1:end].decode("utf-8"), end

    message, end = item(0)
    if end != len(data) or not isinstance(message, dict):
        raise ValueError("incomplete NG message")
    return message


def ng_exchanges(pcap):
    wire = fields(pcap, "udp.port == 2223", "frame.number", "udp.srcport", "udp.dstport", "udp.payload")
    requests, replies = {}, {}
    for frame, src, dst, raw in wire:
        cookie, separator, body = bytes.fromhex(raw).partition(b" ")
        assert cookie and separator
        pending = dst == "2223"
        storage = requests if pending else replies
        key = cookie, src if pending else dst
        assert key not in storage, "ambiguous NG transaction"
        storage[key] = int(frame), decode(body)
    assert requests.keys() == replies.keys(), "NG request/reply coverage differs"
    exchanges = [(frame, message, *replies[key]) for key, (frame, message) in requests.items()]
    assert all(request < response for request, _, response, _ in exchanges)
    return exchanges


def packet_counts(pcap, first, last, stats, addresses, samples, after_delete):
    legs = {}
    tags = stats["tags"]
    assert set(tags) == {"from_tag", "to_tag"}
    for tag in tags:
        media, = tags[tag]["medias"]
        assert media["protocol"] == "RTP/AVP"
        address = media["streams"][0]["endpoint"]["address"]
        streams = {}
        for stream in media["streams"]:
            role, = {"RTP", "RTCP"}.intersection(stream["flags"])
            assert role not in streams
            endpoint = stream["endpoint"]
            assert endpoint["address"] == address
            local = stream["local port"]
            remote = endpoint["port"]
            base = f"frame.number > {first} && frame.number < {last}"
            incoming = f"{base} && ip.src == {address} && ip.dst == {SBC} && udp.srcport == {remote} && udp.dstport == {local}"
            outgoing = f"{base} && ip.src == {SBC} && ip.dst == {address} && udp.srcport == {local} && udp.dstport == {remote}"
            observed = stream["stats"]
            sent = fields(pcap, incoming, "frame.number", "udp.length")
            received = fields(pcap, outgoing, "frame.number", "udp.length")
            packets_per_sample = {"RTP": 8, "RTCP": 1}[role]
            sent_bytes = sum(int(size) - 8 for _, size in sent)
            received_bytes = sum(int(size) - 8 for _, size in received)
            assert observed["errors"] == 0 and observed["packets"] == len(sent) == len(received)
            assert len(sent) == samples * packets_per_sample, (address, role, len(sent))
            assert observed["bytes"] == sent_bytes == received_bytes
            evidence = {"packets": len(sent), "bytes": sent_bytes, "captured_in": len(sent), "captured_out": len(received)}
            if after_delete is not None:
                later_in = sum(int(frame) > after_delete for frame, _ in sent)
                later_out = sum(int(frame) > after_delete for frame, _ in received)
                assert later_in == later_out == packets_per_sample, "surviving lane did not forward after first delete"
                evidence.update(after_first_delete_in=later_in, after_first_delete_out=later_out)
            streams[role] = evidence
        assert set(streams) == {"RTP", "RTCP"}
        legs[tag] = {"endpoint": address, "streams": streams}
    assert {leg["endpoint"] for leg in legs.values()} == set(addresses)
    return legs


def verify_call(pcap, cdr, routing, exchanges, endpoints, samples, after_delete=None):
    caller, primary_peer, alternate = endpoints

    def sip(predicate):
        ((frame, call),) = fields(pcap, predicate, "frame.number", "sip.Call-ID")
        return int(frame), call

    ingress, inbound_id = sip(f'sip.Method == "INVITE" && ip.src == {caller} && ip.dst == {SBC}')
    primary, primary_id = sip(f'sip.Method == "INVITE" && ip.src == {SBC} && ip.dst == {primary_peer}')
    failed, rejected_id = sip(f'sip.Status-Code == 503 && ip.src == {primary_peer} && ip.dst == {SBC}')
    retry, retry_id = sip(f'sip.Method == "INVITE" && ip.src == {SBC} && ip.dst == {alternate}')
    answer, confirmed_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.src == {alternate}')
    inbound_answer, inbound_answer_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.dst == {caller}')
    bye, bye_id = sip(f'sip.Method == "BYE" && ip.src == {caller}')
    bye_ok, bye_ok_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "BYE" && ip.dst == {caller}')
    assert len({inbound_id, primary_id, retry_id}) == 3
    assert primary_id == rejected_id and retry_id == confirmed_id and inbound_id == inbound_answer_id == bye_id == bye_ok_id

    ingress_sha = sha256(inbound_id.encode()).hexdigest()
    cdr = [row for row in cdr if row[3] == ingress_sha]
    assert len(cdr) == 7, "CDR identity does not match captured ingress INVITE"
    node, generation, logical = cdr[0][:3]
    assert all(row[:3] == [node, generation, logical] for row in cdr), "split CDR identity"
    assert len({row[6] for row in cdr}) == 7
    assert {(row[5], row[-1], row[9]) for row in cdr} == {
        ("cdr.started", "0", "0"), ("cdr.answered", "0", "200"), ("cdr.ended", "0", "200"),
        ("cdr.started", "1", "0"), ("cdr.ended", "1", "503"),
        ("cdr.started", "2", "0"), ("cdr.ended", "2", "200"),
    }
    routing = [row for row in routing if row[1:4] == [node, generation, logical]]
    assert len(routing) == 2 and all(row[0] == "r1" for row in routing)
    assert sorted((int(row[4]), row[11], row[-1]) for row in routing) == [
        (1, primary_peer, "0"), (2, alternate, "503"),
    ], "routing attempts do not match captured SIP destinations"

    # In this fixture each lane has its own source address. Match the original SDP
    # on the first offer before relating the retry and delete exchanges through NG.
    sdp_connection = f"c=IN IP4 {caller}"
    (ng_id,) = {request["call-id"] for frame, request, response, _ in exchanges
                if request["command"] == "offer" and ingress < frame < response < primary
                and sdp_connection in request["sdp"].splitlines()}
    assert ng_id and ng_id not in {inbound_id, primary_id, retry_id}
    session = [row for row in exchanges if row[1].get("call-id") == ng_id]
    mutations = [row for row in session if row[1]["command"] in {"offer", "answer", "delete"}]
    assert [request["command"] for _, request, _, _ in mutations] == ["offer", "delete", "offer", "answer", "delete"]
    (o1, r1, a1, _), (d1, _, z1, old_stats), (o2, r2, a2, _), (a_req, confirmed, a_ack, _), (d2, _, z2, final_stats) = mutations
    assert all(reply.get("result") == "ok" and "warning" not in reply for _, _, _, reply in mutations)
    assert ingress < o1 < a1 < primary < failed < d1 < z1 < o2 < a2 < retry
    assert retry < answer < a_req < a_ack < inbound_answer < bye < d2 < z2 and bye < bye_ok
    retry_branch = r2.get("via-branch")
    assert retry_branch and retry_branch != r1.get("via-branch") and confirmed.get("via-branch") == retry_branch
    assert sdp_connection in r2["sdp"].splitlines()
    assert f"c=IN IP4 {alternate}" in confirmed["sdp"].splitlines()
    assert all(old_stats["totals"][role]["packets"] == 0 for role in ("RTP", "RTCP"))
    assert {role: stats["packets"] for role, stats in final_stats["totals"].items()} == {
        "RTP": 16 * samples, "RTCP": 2 * samples,
    }

    ((query_frame, _, query_reply, sample),) = [row for row in session if row[1]["command"] == "query"]
    assert inbound_answer < query_frame < query_reply < bye
    assert sample.get("result") == "ok" and sample["totals"] == final_stats["totals"]
    legs = packet_counts(pcap, inbound_answer, query_frame, final_stats, (caller, alternate), samples, after_delete)
    return {
        "call": {"node": node, "generation": generation, "logical_call": logical},
        "sip_ids_sha256": [sha256(value.encode()).hexdigest() for value in (inbound_id, primary_id, retry_id)],
        "ng_id_sha256": sha256(ng_id.encode()).hexdigest(),
        "attempts": [{"attempt": 1, "sip": 503, "ng_delete_reply_frame": z1, "totals": old_stats["totals"]},
                     {"attempt": 2, "sip": 200, "ng_branch": retry_branch, "ng_delete_reply_frame": z2,
                      "totals": final_stats["totals"], "legs": legs}],
        "primary_invite_frame": primary, "primary_503_frame": failed,
        "ingress_answer_frame": inbound_answer, "ingress_bye_frame": bye,
        "ng_query_reply_frame": query_reply, "bye_ok_frame": bye_ok,
        "bye_ok_before_final_delete": bye_ok < d2,
    }


def verify(pcap, cdr_path, routing_path, concurrent=False):
    cdr = [row.split("|") for row in cdr_path.read_text().splitlines()]
    routing = [row.split("|") for row in routing_path.read_text().splitlines()]
    exchanges = ng_exchanges(pcap)
    assert exchanges[-1][1]["command"] == "list" and exchanges[-1][3]["calls"] == []
    lanes = [(CALLER, PRIMARY, ALTERNATE)]
    if concurrent:
        lanes.append(("192.168.56.11", "192.168.56.32", "192.168.56.33"))
    calls = []
    for samples, lane in enumerate(lanes, 1):
        first_delete = calls[0]["attempts"][1]["ng_delete_reply_frame"] if calls else None
        calls.append(verify_call(pcap, cdr, routing, exchanges, lane, samples, after_delete=first_delete))
    assert len(cdr) == 7 * len(calls) and len(routing) == 2 * len(calls)
    assert len({row["call"]["logical_call"] for row in calls}) == len(calls)
    assert len({row["ng_id_sha256"] for row in calls}) == len(calls)
    assert len({(row["call"]["node"], row["call"]["generation"]) for row in calls}) == 1
    assert sum(row[1]["command"] in {"offer", "answer", "delete"} for row in exchanges) == 5 * len(calls)
    report = {"capture_sha256": sha256(pcap.read_bytes()).hexdigest(), "remaining_ng_sessions": 0}
    if concurrent:
        first, second = calls
        assert max(row["primary_invite_frame"] for row in calls) < min(row["primary_503_frame"] for row in calls)
        both_answered = max(row["ingress_answer_frame"] for row in calls)
        assert both_answered < first["ingress_bye_frame"]
        first_delete = first["attempts"][1]["ng_delete_reply_frame"]
        assert first_delete < second["ng_query_reply_frame"] < second["ingress_bye_frame"]
        active_ids = {row["ng_id_sha256"] for row in calls}
        overlapping_lists = [
            response for frame, request, response, reply in exchanges
            if request["command"] == "list" and both_answered < frame < response < first["ingress_bye_frame"]
            and {sha256(call.encode()).hexdigest() for call in reply["calls"]} == active_ids
        ]
        assert overlapping_lists, "the two NG sessions were never observed active together"
        report.update(calls=calls, overlapping_ng_list_reply_frame=overlapping_lists[0])
    else:
        report.update(calls[0])
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pcap", "cdr", "routing"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--concurrent", action="store_true", help="verify the overlapping two-lane fixture")
    args = parser.parse_args()
    verify(args.pcap, args.cdr, args.routing, args.concurrent)
