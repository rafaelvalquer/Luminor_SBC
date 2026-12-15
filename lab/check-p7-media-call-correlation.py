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


def packet_counts(pcap, first, last, stats, addresses):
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
            sent = [int(size) - 8 for size, in fields(pcap, incoming, "udp.length")]
            received = [int(size) - 8 for size, in fields(pcap, outgoing, "udp.length")]
            assert observed["errors"] == 0 and observed["packets"] == len(sent) == len(received)
            assert len(sent) == {"RTP": 8, "RTCP": 1}[role], (address, role, len(sent))
            assert observed["bytes"] == sum(sent) == sum(received)
            streams[role] = {"packets": len(sent), "bytes": sum(sent), "captured_in": len(sent), "captured_out": len(received)}
        assert set(streams) == {"RTP", "RTCP"}
        legs[tag] = {"endpoint": address, "streams": streams}
    assert {leg["endpoint"] for leg in legs.values()} == set(addresses)
    return legs


def verify(pcap, cdr_path, routing_path):
    def sip(predicate):
        ((frame, call),) = fields(pcap, predicate, "frame.number", "sip.Call-ID")
        return int(frame), call

    ingress, inbound_id = sip(f'sip.Method == "INVITE" && ip.src == {CALLER} && ip.dst == {SBC}')
    primary, primary_id = sip(f'sip.Method == "INVITE" && ip.src == {SBC} && ip.dst == {PRIMARY}')
    failed, rejected_id = sip(f'sip.Status-Code == 503 && ip.src == {PRIMARY} && ip.dst == {SBC}')
    retry, retry_id = sip(f'sip.Method == "INVITE" && ip.src == {SBC} && ip.dst == {ALTERNATE}')
    answer, confirmed_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.src == {ALTERNATE}')
    inbound_answer, inbound_answer_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "INVITE" && ip.dst == {CALLER}')
    bye, bye_id = sip(f'sip.Method == "BYE" && ip.src == {CALLER}')
    bye_ok, bye_ok_id = sip(f'sip.Status-Code == 200 && sip.CSeq.method == "BYE" && ip.dst == {CALLER}')
    assert len({inbound_id, primary_id, retry_id}) == 3
    assert primary_id == rejected_id and retry_id == confirmed_id and inbound_id == inbound_answer_id == bye_id == bye_ok_id

    exchanges = ng_exchanges(pcap)
    mutations = [row for row in exchanges if row[1]["command"] in {"offer", "answer", "delete"}]
    assert [request["command"] for _, request, _, _ in mutations] == ["offer", "delete", "offer", "answer", "delete"]
    (o1, r1, a1, _), (d1, _, z1, old_stats), (o2, r2, a2, _), (a_req, confirmed, a_ack, _), (d2, _, z2, final_stats) = mutations
    assert ingress < o1 < a1 < primary < failed < d1 < z1 < o2 < a2 < retry
    assert retry < answer < a_req < a_ack < inbound_answer < bye < d2 < z2 and bye < bye_ok
    ids = {request["call-id"] for _, request, _, reply in mutations if reply.get("result") == "ok"}
    assert len(ids) == 1 and all(reply.get("result") == "ok" for _, _, _, reply in mutations)
    ng_id, = ids
    assert ng_id and ng_id not in {inbound_id, primary_id, retry_id}
    retry_branch = r2.get("via-branch")
    assert retry_branch and retry_branch != r1.get("via-branch") and confirmed.get("via-branch") == retry_branch
    assert "warning" not in old_stats and "warning" not in final_stats
    assert all(old_stats["totals"][role]["packets"] == 0 for role in ("RTP", "RTCP"))
    assert {role: stats["packets"] for role, stats in final_stats["totals"].items()} == {"RTP": 16, "RTCP": 2}

    ((query_frame, query, query_reply, sample),) = [row for row in exchanges if row[1]["command"] == "query"]
    assert inbound_answer < query_frame < query_reply < bye and query["call-id"] == ng_id
    assert sample.get("result") == "ok" and sample["totals"] == final_stats["totals"]
    assert exchanges[-1][1]["command"] == "list" and exchanges[-1][3]["calls"] == []
    legs = packet_counts(pcap, inbound_answer, query_frame, final_stats, (CALLER, ALTERNATE))

    cdr = [row.split("|") for row in cdr_path.read_text().splitlines()]
    routing = [row.split("|") for row in routing_path.read_text().splitlines()]
    node, generation, logical = cdr[0][:3]
    ingress_sha = sha256(inbound_id.encode()).hexdigest()
    assert len(cdr) == 7 and all(row[:4] == [node, generation, logical, ingress_sha] for row in cdr), (
        "CDR identity does not match captured ingress INVITE"
    )
    assert len({row[6] for row in cdr}) == 7
    assert {(row[5], row[-1], row[9]) for row in cdr} == {
        ("cdr.started", "0", "0"), ("cdr.answered", "0", "200"), ("cdr.ended", "0", "200"),
        ("cdr.started", "1", "0"), ("cdr.ended", "1", "503"),
        ("cdr.started", "2", "0"), ("cdr.ended", "2", "200"),
    }
    assert len(routing) == 2 and all(row[:4] == ["r1", node, generation, logical] for row in routing)
    assert sorted((int(row[4]), row[11], row[-1]) for row in routing) == [(1, PRIMARY, "0"), (2, ALTERNATE, "503")]

    print(json.dumps({
        "call": {"node": node, "generation": generation, "logical_call": logical},
        "capture_sha256": sha256(pcap.read_bytes()).hexdigest(),
        "sip_ids_sha256": [sha256(value.encode()).hexdigest() for value in (inbound_id, primary_id, retry_id)],
        "ng_id_sha256": sha256(ng_id.encode()).hexdigest(),
        "attempts": [{"attempt": 1, "sip": 503, "ng_delete_reply_frame": z1, "totals": old_stats["totals"]},
                     {"attempt": 2, "sip": 200, "ng_branch": retry_branch, "ng_delete_reply_frame": z2,
                      "totals": final_stats["totals"], "legs": legs}],
        "ng_query_reply_frame": query_reply, "bye_ok_frame": bye_ok,
        "bye_ok_before_final_delete": bye_ok < d2, "remaining_ng_sessions": 0,
    }, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pcap", "cdr", "routing"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    verify(args.pcap, args.cdr, args.routing)
