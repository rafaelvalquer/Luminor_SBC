"""Correlate lab-only SIP, NG, RTP and RTCP evidence for a PCMA failover."""

import argparse
from decimal import Decimal
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import struct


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


def packet_counts(pcap, first, last, stats, addresses, samples, after_delete, rtcp_packets=1):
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
            packets_per_sample = {"RTP": 8, "RTCP": rtcp_packets}[role]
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
    assert (legs["from_tag"]["endpoint"], legs["to_tag"]["endpoint"]) == addresses, "media tags switched endpoints"
    return legs


def verify_quality(pcap, first, last, stats, samples, source_switch=False):
    """Bind quality to the reporting SSRC, then verify the opposite media source."""
    legs, senders = {}, {}
    for tag, leg in stats["tags"].items():
        media, = leg["medias"]
        rtp, = [stream for stream in media["streams"] if "RTP" in stream["flags"]]
        rtcp, = [stream for stream in media["streams"] if "RTCP" in stream["flags"]]
        ingress = rtp["ingress SSRCs"]
        egress = rtp["egress SSRCs"]
        reporters = {stream["SSRC"] for stream in ingress}
        subjects = {stream["SSRC"] for stream in egress}
        assert not reporters & subjects
        count = 2 if source_switch and tag == "from_tag" else 1
        assert len(ingress) == len(reporters) == count
        count = 2 if source_switch and tag == "to_tag" else 1
        assert len(egress) == len(subjects) == count
        endpoint = rtcp["endpoint"]
        predicate = (f"frame.number > {first} && frame.number < {last} && "
                     f"ip.src == {endpoint['address']} && ip.dst == {SBC} && "
                     f"udp.srcport == {endpoint['port']} && udp.dstport == {rtcp['local port']}")
        receivers = []
        for frame, instant, raw in fields(pcap, predicate, "frame.number", "frame.time_epoch", "udp.payload"):
            packet = bytes.fromhex(raw)
            assert len(packet) >= 8 and packet[0] >> 6 == 2, frame
            if packet[1] == 200:
                _, _, length, source, sec, frac, *_ = struct.unpack("!BBH6I", packet)
                assert length == 6 and source in reporters, frame
                lsr = ((sec & 0xFFFF) << 16) | (frac >> 16)
                assert (source, lsr) not in senders, frame
                senders[source, lsr] = Decimal(instant)
            else:
                version, kind, length, source, target, loss, _, jitter, lsr, delay = struct.unpack("!BBH7I", packet)
                assert (version, kind, length) == (0x81, 201, 7), frame
                assert source in reporters and target in subjects, frame
                receivers.append((source, target, Decimal(instant), loss, jitter, lsr, delay))
        assert len(receivers) == samples, (tag, receivers)
        assert {row[0] for row in receivers} == reporters
        assert {row[1] for row in receivers} == subjects
        legs[tag] = receivers
    assert len(senders) == 2 * samples
    for left, right in zip(legs["from_tag"], legs["to_tag"], strict=True):
        assert left[:2] == right[1::-1]
    assert stats["SSRC"].keys() == {str(row[0]) for receivers in legs.values() for row in receivers}
    if source_switch:
        readings = {}
        for receivers in legs.values():
            for reporter, subject, instant, _, _, lsr, delay in receivers:
                sent = senders[subject, lsr]
                assert sent < instant and delay > 0
                readings.setdefault(reporter, []).append(int((instant - sent) * 1_000_000) - delay * 1_000_000 // 65536)
        assert sorted(map(len, readings.values())) == [1, 1, 2]
        for reporter, rtts in readings.items():
            average = stats["SSRC"][str(reporter)]["average MOS"]
            assert average["samples"] == len(rtts)
            assert abs(average["round-trip time leg"] - sum(rtts) // len(rtts)) <= 5_000
        return {str(reporter): len(values) for reporter, values in readings.items()}
    result = {}
    for tag, receivers in legs.items():
        reporter, subject = receivers[0][:2]
        receivers = [row[2:] for row in receivers]
        quality = stats["SSRC"][str(reporter)]
        average = quality["average MOS"]
        assert average["samples"] == samples
        assert quality["cumulative loss"] == (receivers[-1][1] & 0xFFFFFF)
        assert average["jitter"] == sum(row[2] for row in receivers) // (samples * 8)
        assert average["packet loss"] == sum((row[1] >> 24) * 100 // 256 for row in receivers) // samples
        assert 10 <= average["MOS"] <= 50
        rtts = []
        for instant, _, _, lsr, delay in receivers:
            sent = senders[subject, lsr]
            assert sent < instant and delay > 0
            rtts.append(int((instant - sent) * 1_000_000) - delay * 1_000_000 // 65536)
        rtt = average["round-trip time leg"]
        assert rtt > 0 and abs(rtt - sum(rtts) // samples) <= 5_000, (tag, rtt, rtts)
        result[tag] = {
            "reporter_ssrc": reporter, "reported_source_ssrc": subject,
            "jitter_ms": average["jitter"], "reported_loss_percent": average["packet loss"],
            "round_trip_leg_us": rtt, "mos_tenths": average["MOS"], "samples": samples,
        }
    return result


def verify_call(pcap, cdr, routing, exchanges, endpoints, samples, after_delete=None, quality=False, source_switch=False, monologues=False, receipts=False):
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
    rtcp_packets = 2 if quality else 1
    assert {role: stats["packets"] for role, stats in final_stats["totals"].items()} == {
        "RTP": 16 * samples, "RTCP": 2 * rtcp_packets * samples,
    }

    ((query_frame, _, query_reply, sample),) = [row for row in session if row[1]["command"] == "query"]
    assert inbound_answer < query_frame < query_reply < bye
    assert sample.get("result") == "ok" and sample["totals"] == final_stats["totals"]
    legs = packet_counts(pcap, inbound_answer, query_frame, final_stats, (caller, alternate), samples,
                         after_delete, rtcp_packets)
    report = {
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
    if monologues:
        assert (confirmed["from-tag"], confirmed["to-tag"]) == ("from_tag", "to_tag")
        assert set(sample["tags"]) == set(legs)
        assert {value["via-branch"] for value in sample["tags"].values() if "via-branch" in value} == {retry_branch}
        ids = {tag: value["luminor_monologue_id"] for tag, value in sample["tags"].items()}
        assert all(type(uid) is int and uid >= 0 for uid in ids.values()) and len(set(ids.values())) == 2
        assert {tag: final_stats["tags"][tag]["luminor_monologue_id"] for tag in ids} == ids
        created = sample["created"], sample["created_us"]
        assert created == (final_stats["created"], final_stats["created_us"])
        assert created[0] > 0 and 0 <= created[1] < 1_000_000
        report["attempts"][1]["rtcp_monologues"] = {"created": created, "ids": ids}
        generation = sample.get("luminor_rtcp_generation")
        if generation is not None:
            assert len(generation) == 32 and bytes.fromhex(generation).hex() == generation and int(generation, 16)
            assert final_stats["luminor_rtcp_generation"] == generation
            report["attempts"][1]["rtcp_monologues"]["generation"] = generation
        epoch = sample.get("luminor_rtcp_epoch")
        if epoch is not None:
            assert type(epoch) is int and epoch > 0 and final_stats["luminor_rtcp_epoch"] == epoch
            report["attempts"][1]["rtcp_monologues"]["epoch"] = epoch
        if receipts:
            assert generation is not None
            assert all("luminor_rtcp_answer" not in reply for _, request, _, reply in session
                       if request["command"] != "answer")
            assert all("luminor_rtcp_closed_sec" not in reply and "luminor_rtcp_closed_usec" not in reply
                       for _, request, _, reply in session if request["command"] != "delete")
            receipt = mutations[3][3]["luminor_rtcp_answer"]
            assert generation == final_stats["luminor_rtcp_generation"] == receipt["generation"]
            if epoch is not None:
                assert receipt["epoch"] == epoch
            assert created == (receipt["created_sec"], receipt["created_usec"])
            assert (receipt["from_tag"], receipt["to_tag"], receipt["via_branch"]) == (
                confirmed["from-tag"], confirmed["to-tag"], retry_branch)
            assert (receipt["from_monologue"], receipt["to_monologue"]) == (ids["from_tag"], ids["to_tag"])
            opened = receipt["observed_sec"] * 1_000_000 + receipt["observed_usec"]
            closed = final_stats["luminor_rtcp_closed_sec"] * 1_000_000 + final_stats["luminor_rtcp_closed_usec"]
            bounds = (a_req, a_ack, d2, z2)
            timestamps = {int(number): int(Decimal(instant) * 1_000_000) for number, instant in fields(
                pcap, " || ".join(f"frame.number == {number}" for number in bounds), "frame.number", "frame.time_epoch")}
            assert created[0] * 1_000_000 + created[1] <= timestamps[a_req]
            assert timestamps[a_req] <= opened <= timestamps[a_ack] < timestamps[d2] <= closed <= timestamps[z2]
            report["attempts"][1]["rtcp_monologues"].update(generation=generation, start_us=opened, end_us=closed)
    if quality:
        assert not old_stats["SSRC"], "the refused attempt contained quality from another session"
        assert sample["SSRC"] == final_stats["SSRC"]
        readings = verify_quality(pcap, inbound_answer, query_frame, final_stats, samples, source_switch)
        report["attempts"][1]["rtcp_source_switch" if source_switch else "rtcp_quality"] = readings
    return report


def verify(pcap, cdr_path, routing_path, concurrent=False, quality=False, source_switch=False, monologues=False, receipts=False):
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
        calls.append(verify_call(pcap, cdr, routing, exchanges, lane, samples, after_delete=first_delete, quality=quality, source_switch=source_switch and bool(calls), monologues=monologues, receipts=receipts))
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
        if source_switch:
            control = calls[0]["attempts"][1]["rtcp_quality"]
            switched = calls[1]["attempts"][1]["rtcp_source_switch"]
            assert {str(leg["reporter_ssrc"]) for leg in control.values()}.isdisjoint(switched)
        elif quality:
            per_call = [row["attempts"][1]["rtcp_quality"].values() for row in calls]
            assert len({leg["reporter_ssrc"] for pair in per_call for leg in pair}) == 4
            assert len({(leg["jitter_ms"], leg["reported_loss_percent"]) for pair in per_call for leg in pair}) == 4
        report.update(calls=calls, overlapping_ng_list_reply_frame=overlapping_lists[0])
    else:
        report.update(calls[0])
    print(json.dumps(report, indent=2))

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("pcap", "cdr", "routing"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--concurrent", action="store_true", help="verify the overlapping two-lane fixture")
    parser.add_argument("--rtcp-quality", action="store_true", help="verify SR/RR quality in the concurrent fixture")
    parser.add_argument("--rtcp-source-switch", action="store_true", help="verify the source change in the surviving call")
    parser.add_argument("--rtcp-monologues", action="store_true", help="map candidate monologue IDs to confirmed NG tags")
    parser.add_argument("--rtcp-receipts", action="store_true", help="require matching RTPengine answer and delete receipts")
    args = parser.parse_args()
    if args.rtcp_receipts and not args.rtcp_monologues:
        parser.error("--rtcp-receipts requires --rtcp-monologues")
    if args.rtcp_monologues and not args.rtcp_quality:
        parser.error("--rtcp-monologues requires --rtcp-quality")
    if args.rtcp_source_switch and not args.rtcp_quality:
        parser.error("--rtcp-source-switch requires --rtcp-quality")
    if args.rtcp_quality and not args.concurrent:
        parser.error("--rtcp-quality requires --concurrent")
    verify(args.pcap, args.cdr, args.routing, args.concurrent, args.rtcp_quality, args.rtcp_source_switch, args.rtcp_monologues, args.rtcp_receipts)
