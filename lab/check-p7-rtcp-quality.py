"""Compare RTCP receiver reports with the local RTPengine NG response."""

import argparse
from contextlib import ExitStack
from decimal import Decimal
import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import time

from rtpengine_ng import exchange, request


RELAY = "127.0.0.1"
HOSTS = ("127.0.0.2", "127.0.0.3")
TAGS = ("peer-a", "peer-b")
SOURCES = (0x12340101, 0x12340102)
RTP_SAMPLES = 8
NTP = (0xE0080000, 0x12340000)
SCENARIO_ROUNDS = {"none": 0, "no-timestamp": 1, "no-rtt": 1, "rtt": 2, "scoped": 2}
SWITCHED_SOURCE = 0x12340103
SYNTHETIC_CNAME = b"fixture-rtcp-cname.invalid"
DLSR = 1311  # 20 ms in the RTCP 1/65536-second representation.
RTCP_SAMPLES = ((32, 3, 160), (64, 5, 320))


def sources_for(mode, round_index):
    if mode == "source-switch" and round_index == 1:
        return SWITCHED_SOURCE, SOURCES[1]
    return SOURCES


def rtp_batch(peers, relay, sources, base_sequence):
    for seq in range(base_sequence, base_sequence + RTP_SAMPLES):
        for side, ssrc in enumerate(sources):
            packet = struct.pack("!BBHII", 0x80, 8, seq, 160 * seq, ssrc) + bytes([0xD5]) * 160
            forward(peers, relay, side, 0, packet)
        time.sleep(0.02)


def ntp_time(side, round_index):
    return NTP[0], NTP[1] + ((side * 2 + round_index) << 16)


def middle_ntp(seconds, fraction):
    return ((seconds & 0xFFFF) << 16) | (fraction >> 16)


def report_lsr(mode, referenced):
    if mode == "no-timestamp":
        return 0
    return referenced + 100 if mode == "no-rtt" else referenced


def bound_udp(stack, host):
    sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    sock.bind((host, 0))
    sock.settimeout(2)
    return sock


def sdp(host, rtp_port, rtcp_port):
    return "\r\n".join((
        "v=0", f"o=- 1 1 IN IP4 {host}", "s=RTCP proof",
        f"c=IN IP4 {host}", "t=0 0", f"m=audio {rtp_port} RTP/AVP 8",
        f"a=rtcp:{rtcp_port}", "a=sendrecv", "",
    ))


def relay_ports(reply):
    assert reply["result"] == "ok", reply
    audio, = re.findall(r"^m=audio ([0-9]+) RTP/AVP 8\r?$", reply["sdp"], re.MULTILINE)
    rtcp = re.findall(r"^a=rtcp:([0-9]+)", reply["sdp"], re.MULTILINE)
    rtp = int(audio)
    ports = (rtp, int(rtcp[0]) if rtcp else rtp + 1)
    assert all(20000 <= port <= 20099 for port in ports), ports
    return ports


def forward(peers, relay, side, channel, packet):
    peers[side][channel].sendto(packet, (RELAY, relay[side][channel]))
    reply, endpoint = peers[1 - side][channel].recvfrom(2048)
    assert endpoint == (RELAY, relay[1 - side][channel]), endpoint
    assert reply == packet


def collect(call_id, report, *, scoped=False, synthetic_sdes=False):
    common = {"call-id": call_id, "from-tag": TAGS[0]}
    with ExitStack() as stack:
        peers = [
            [bound_udp(stack, host), bound_udp(stack, host)]
            for host in HOSTS
        ]
        descriptions = [sdp(host, *(sock.getsockname()[1] for sock in pair))
                        for host, pair in zip(HOSTS, peers, strict=True)]
        offer = exchange({"command": "offer", **common, "sdp": descriptions[0]})
        assert offer["result"] == "ok", offer
        try:
            answer = exchange({"command": "answer", **common, "to-tag": TAGS[1], "sdp": descriptions[1]})
            relay = (relay_ports(answer), relay_ports(offer))
            rtp_batch(peers, relay, SOURCES, 0)
            rounds = 2 if report == "source-switch" else SCENARIO_ROUNDS[report]
            for round_index in range(rounds):
                sources = sources_for(report, round_index)
                last_seq = RTP_SAMPLES - 1
                if round_index:
                    time.sleep(1.05)
                    if report == "source-switch":
                        rtp_batch(peers, relay, sources, RTP_SAMPLES)
                        last_seq += RTP_SAMPLES
                if report != "no-timestamp":
                    for side, ssrc in enumerate(sources):
                        packets = RTP_SAMPLES * (2 if report == "source-switch" and round_index and side == 1 else 1)
                        sr = struct.pack("!BBH6I", 0x80, 200, 6, ssrc, *ntp_time(side, round_index),
                                         160 * last_seq, packets, packets * 160)
                        forward(peers, relay, side, 1, sr)
                    time.sleep(0.04)
                # These report values are test inputs, independent of the loss-free RTP above.
                for side, (fraction, cumulative, jitter) in enumerate(RTCP_SAMPLES):
                    lsr = report_lsr(report, middle_ntp(*ntp_time(1 - side, round_index)))
                    rr = struct.pack("!BBH7I", 0x81, 201, 7, sources[side], sources[1 - side],
                                     (fraction << 24) | cumulative, last_seq, jitter, lsr, DLSR if lsr else 0)
                    forward(peers, relay, side, 1, rr)
            if synthetic_sdes:
                body = struct.pack("!IBB", SWITCHED_SOURCE, 1, len(SYNTHETIC_CNAME)) + SYNTHETIC_CNAME + b"\0"
                body += bytes(-len(body) % 4)
                forward(peers, relay, 0, 1, struct.pack("!BBH", 0x81, 202, len(body) // 4) + body)
            query = exchange({"command": "query", "call-id": call_id})
        finally:
            # The OpenSIPS delete in this lab has a to-tag and omits from-tag.
            selector = {"from-tag": TAGS[0]} if scoped else {"to-tag": TAGS[1]}
            delete = exchange({"command": "delete", "call-id": call_id, **selector,
                               "flags": ["fatal"], "delete delay": 0})
        assert query["result"] == delete["result"] == "ok", (query, delete)
        assert request("list")["calls"] == []
    return {"relay_ports": relay, "query": query, "delete": delete}


def collect_fanout(*, monologues):
    call = {"call-id": "p7-rtcp-fanout"}
    peer_a, peer_b, monitor = "peer-a", "peer-b", "monitor"
    assert request("list")["calls"] == [], "dedicated relay required"
    with ExitStack() as stack:
        peers = [[bound_udp(stack, host) for _ in range(2)]
                 for host in (*HOSTS, "127.0.0.4")]
        descriptions = [sdp(pair[0].getsockname()[0], *(sock.getsockname()[1] for sock in pair))
                        for pair in peers]
        offer = exchange({"command": "offer", **call, "from-tag": peer_a, "sdp": descriptions[0]})
        try:
            answer = exchange({"command": "answer", **call, "from-tag": peer_a,
                               "to-tag": peer_b, "sdp": descriptions[1]})
            primary_answer = answer
            relay = (relay_ports(answer), relay_ports(offer))
            rtp_batch(peers[:2], relay, SOURCES, 0)

            def send_report(side, marker, expected):
                packet = struct.pack("!BBH6I", 0x80, 200, 6, SOURCES[side], *NTP, marker, 8, 1280)
                peers[side][1].sendto(packet, (RELAY, relay[side][1]))
                for recipient, source_port in expected:
                    payload, endpoint = peers[recipient][1].recvfrom(2048)
                    assert payload == packet and endpoint == (RELAY, source_port)

            def observe_tags(expected_tags):
                result = exchange({"command": "query", **call})
                assert result["result"] == "ok"
                tags = result["tags"]
                assert tags.keys() == set(expected_tags), tags
                if not monologues:
                    assert all("luminor_monologue_id" not in tag for tag in tags.values())
                    return None, {}, None, None
                identifiers = {name: tag["luminor_monologue_id"] for name, tag in tags.items()}
                assert all(type(uid) is int and uid >= 0 for uid in identifiers.values())
                assert len(set(identifiers.values())) == len(identifiers)
                assert result["created"] > 0 and 0 <= result["created_us"] < 1_000_000
                generation = result.get("luminor_rtcp_generation")
                if generation is not None:
                    assert len(generation) == 32 and bytes.fromhex(generation).hex() == generation and int(generation, 16)
                return (result["created"], result["created_us"]), identifiers, generation, result.get("luminor_rtcp_epoch")

            created, first, generation, first_epoch = observe_tags((peer_a, peer_b))
            send_report(0, 101, [(1, relay[1][1])])
            subscription = exchange({"command": "subscribe request", **call, "from-tag": peer_a,
                                     "to-tag": monitor, "flags": ["RTCP-mirror"]})
            monitor_ports = relay_ports(subscription)
            answer = exchange({"command": "subscribe answer", **call, "to-tag": monitor,
                               "flags": ["RTCP-mirror"], "sdp": descriptions[2]})
            assert answer["result"] == "ok", answer
            mirror_created, mirrored, mirror_generation, mirror_epoch = observe_tags((peer_a, peer_b, monitor))
            assert (mirror_created, mirror_generation) == (created, generation)
            if monologues:
                assert all(mirrored[tag] == uid for tag, uid in first.items())
            send_report(0, 102, [(1, relay[1][1]), (2, monitor_ports[1])])
            send_report(1, 103, [(0, relay[0][1])])
            stop = exchange({"command": "unsubscribe", **call, "to-tag": monitor})
            assert stop["result"] == "ok", stop
            after = exchange({"command": "query", **call})
            assert after["result"] == "ok"
            last_epoch = after.get("luminor_rtcp_epoch")
            if first_epoch is not None:
                assert 0 < first_epoch < mirror_epoch < last_epoch
            send_report(0, 104, [(1, relay[1][1])])
        finally:
            delete = exchange({"command": "delete", **call, "flags": ["fatal"], "delete delay": 0})
            assert delete["result"] == "ok", delete
        assert request("list")["calls"] == []
        assert "luminor_rtcp_answer" not in offer
        if generation is None:
            assert "luminor_rtcp_answer" not in primary_answer and "luminor_rtcp_closed_sec" not in delete
        else:
            receipt = primary_answer["luminor_rtcp_answer"]
            assert receipt["generation"] == delete["luminor_rtcp_generation"] == generation
            assert (receipt["from_tag"], receipt["to_tag"]) == (peer_a, peer_b)
            assert (receipt["from_monologue"], receipt["to_monologue"]) == (first[peer_a], first[peer_b])
            opened = receipt["observed_sec"] * 1_000_000 + receipt["observed_usec"]
            closed = delete["luminor_rtcp_closed_sec"] * 1_000_000 + delete["luminor_rtcp_closed_usec"]
            assert created[0] * 1_000_000 + created[1] <= opened < closed

            delayed = {"call-id": "p7-rtcp-delayed"}
            offer = exchange({"command": "offer", **delayed, "from-tag": peer_a, "sdp": descriptions[0]})
            assert offer["result"] == "ok"
            try:
                queued = exchange({"command": "delete", **delayed, "delete delay": 1})
                assert queued["result"] == "ok" and delayed["call-id"] in request("list")["calls"]
                assert "luminor_rtcp_closed_sec" not in queued and "luminor_rtcp_closed_usec" not in queued
            finally:
                immediate = exchange({"command": "delete", **delayed, "delete delay": 0})
                assert immediate["result"] == "ok"
            assert request("list")["calls"] == []

        return {"peers": [pair[1].getsockname() for pair in peers],
                "relay": [(RELAY, ports[1]) for ports in (*relay, monitor_ports)],
                "remaining_ng_sessions": 0,
                "monologues": [mirrored[tag] for tag in (peer_a, peer_b, monitor)] if monologues else None,
                "created": created, "generation": generation,
                "epochs": {101: first_epoch, 102: mirror_epoch, 103: mirror_epoch, 104: last_epoch} if first_epoch else None}


def collect_epochs():
    call = {"call-id": "p7-rtcp-renegotiation"}
    assert request("list")["calls"] == [], "dedicated relay required"
    with ExitStack() as stack:
        peers = [[bound_udp(stack, host) for _ in range(2)] for host in HOSTS]
        descriptions = [sdp(host, *(sock.getsockname()[1] for sock in pair))
                        for host, pair in zip(HOSTS, peers, strict=True)]
        source = {"from-tag": TAGS[0], **call}
        answer_to = {"to-tag": TAGS[1], **source}
        first_offer = exchange({"command": "offer", **source, "sdp": descriptions[0]})
        assert first_offer["result"] == "ok" and "luminor_rtcp_offer" not in first_offer
        try:
            first_answer = exchange({"command": "answer", **answer_to, "sdp": descriptions[1]})
            relay = (relay_ports(first_answer), relay_ports(first_offer))
            rtp_batch(peers, relay, SOURCES, 0)

            def emit_report(marker, side):
                packet = struct.pack("!BBH6I", 0x80, 200, 6, SOURCES[side], *NTP, marker, 8, 1280)
                forward(peers, relay, side, 1, packet)

            def current():
                stats = exchange({"command": "query", **call})
                assert stats["result"] == "ok"
                return stats

            opened = first_answer["luminor_rtcp_answer"]
            before = current()
            assert opened["epoch"] == before["luminor_rtcp_epoch"]
            emit_report(201, 0)
            emit_report(202, 1)
            # Change the SDP version while keeping both peer sockets and codecs.
            changed_sdp = [sdp.replace("o=- 1 1 ", "o=- 1 2 ", 1) for sdp in descriptions]
            offer = exchange({"command": "offer", **answer_to, "sdp": changed_sdp[0]})
            assert relay_ports(offer) == relay[1]
            invalidated = offer["luminor_rtcp_offer"]
            pending = current()
            assert pending["luminor_rtcp_epoch"] == invalidated["epoch"]
            assert invalidated["previous_epoch"] == opened["epoch"] < invalidated["epoch"]
            emit_report(203, 0)
            emit_report(204, 1)
            answer = exchange({"command": "answer", **answer_to, "sdp": changed_sdp[1]})
            assert relay_ports(answer) == relay[0]
            resumed = answer["luminor_rtcp_answer"]
            after = current()
            assert invalidated["epoch"] < resumed["epoch"] == after["luminor_rtcp_epoch"]
            emit_report(205, 0)
            emit_report(206, 1)
            assert (opened["from_monologue"], opened["to_monologue"]) == (
                resumed["from_monologue"], resumed["to_monologue"])
            assert (opened["created_sec"], opened["created_usec"]) == (resumed["created_sec"], resumed["created_usec"])
            assert opened["generation"] == invalidated["generation"] == resumed["generation"]
        finally:
            delete = exchange({"command": "delete", **call, "flags": ["fatal"], "delete delay": 0})
            assert delete["result"] == "ok"
        assert delete["luminor_rtcp_epoch"] == resumed["epoch"]
        assert delete["luminor_rtcp_generation"] == resumed["generation"]
        assert request("list")["calls"] == []
        return {"opened": opened, "invalidated": invalidated, "resumed": resumed,
                "closed_us": delete["luminor_rtcp_closed_sec"] * 1_000_000 + delete["luminor_rtcp_closed_usec"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--mos", choices=("cq", "lq"), required=True)
    parser.add_argument("--capture", type=Path, help="verify an existing result against its PCAP")
    parser.add_argument("--source-switch", action="store_true", help="run only the RTP source-switch case")
    parser.add_argument("--fanout", action="store_true", help="run the live HEP fanout fixture")
    parser.add_argument("--epochs", action="store_true", help="run the live HEP renegotiation fixture")
    parser.add_argument("--synthetic-sdes", action="store_true", help="send a lab-only SDES item in the source switch")
    parser.add_argument("--monologues", action="store_true", help="verify opt-in NG monologue IDs in the fanout fixture")
    args = parser.parse_args()
    if args.epochs:
        if args.capture or args.fanout or args.source_switch or args.synthetic_sdes or args.monologues:
            parser.error("--epochs runs the standalone live scenario")
        with args.output.open("x", encoding="utf-8") as output:
            print(json.dumps(collect_epochs()), file=output)
        return
    if args.monologues and not args.fanout:
        parser.error("--monologues requires --fanout")
    if args.fanout:
        if args.capture or args.source_switch or args.synthetic_sdes:
            parser.error("--fanout runs the standalone live scenario")
        with args.output.open("x", encoding="utf-8") as output:
            print(json.dumps(collect_fanout(monologues=args.monologues)), file=output)
        return
    if args.synthetic_sdes and not args.source_switch:
        parser.error("--synthetic-sdes requires --source-switch")
    if args.source_switch:
        if args.capture:
            evidence = json.loads(args.output.read_text(encoding="utf-8"))
            validate_capture(evidence, args.capture)
        else:
            assert request("list")["calls"] == [], "dedicated relay required"
            evidence = {"source-switch": collect("p7-rtcp-source-switch", "source-switch",
                                                   synthetic_sdes=args.synthetic_sdes)}
            args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
        validate_source_switch(evidence, args.mos)
        return
    if args.capture:
        evidence = json.loads(args.output.read_text(encoding="utf-8"))
        validate(evidence, args.mos)
        validate_capture(evidence, args.capture)
        return
    assert request("list")["calls"] == [], "dedicated relay required"
    evidence = {mode: collect("p7-rtcp-" + mode, mode) for mode in ("none", "no-timestamp", "no-rtt", "rtt")}
    evidence["scoped"] = collect("p7-rtcp-scoped", "rtt", scoped=True)
    args.output.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    validate(evidence, args.mos)
    for mode, values in evidence.items():
        print(mode, json.dumps({
            action: {ssrc: facts["average MOS"] for ssrc, facts in values[action]["SSRC"].items()}
            for action in ("query", "delete")
        }, sort_keys=True))


def validate(evidence, mos):
    assert evidence.keys() == SCENARIO_ROUNDS.keys(), evidence.keys()
    for mode, observed in evidence.items():
        query, delete = observed["query"], observed["delete"]
        quality = query["SSRC"]
        if mode == "scoped":
            assert not delete["tags"] and not delete["SSRC"], delete
        else:
            assert delete["tags"].keys() == query["tags"].keys() and delete["SSRC"] == quality, delete
        verify_legs(query["tags"])
        if mode != "scoped":
            verify_legs(delete["tags"])
        expected = mode in ("rtt", "scoped") or (mode == "no-rtt" and mos == "lq")
        assert quality.keys() == ({str(source) for source in SOURCES} if expected else set()), quality
        for side, source in enumerate(SOURCES):
            if not expected:
                continue
            stats = quality[str(source)]
            average = stats["average MOS"]
            fraction, cumulative, jitter = RTCP_SAMPLES[side]
            assert stats["cumulative loss"] == cumulative, stats
            assert average["jitter"] == jitter // 8, stats
            assert average["packet loss"] == fraction * 100 // 256, stats
            assert 10 <= average["MOS"] <= 50, stats
            if mode == "no-rtt":
                assert average["round-trip time"] == average["round-trip time leg"] == 0, stats
            else:
                assert 0 < average["round-trip time leg"] < 10_000_000, stats
                assert 0 < average["round-trip time"] < 20_000_000, stats


def validate_source_switch(evidence, mos):
    observed = evidence["source-switch"]
    query, delete = observed["query"], observed["delete"]
    assert delete["tags"].keys() == query["tags"].keys() == set(TAGS)
    assert delete["SSRC"] == query["SSRC"]
    leg_sources = ({SOURCES[0], SWITCHED_SOURCE}, {SOURCES[1]})
    for side, tag in enumerate(TAGS):
        media, = delete["tags"][tag]["medias"]
        rtp, = [stream for stream in media["streams"] if "RTP" in stream["flags"]]
        assert rtp["stats"] == {"packets": 2 * RTP_SAMPLES, "bytes": 2 * RTP_SAMPLES * 172, "errors": 0}
        for direction, expected in (("ingress SSRCs", leg_sources[side]), ("egress SSRCs", leg_sources[1 - side])):
            sources = [source["SSRC"] for source in rtp[direction]]
            assert set(sources) == expected and len(sources) == len(expected), (tag, direction, sources)

    reporters = {SOURCES[1]: (1, 2)}
    if mos == "lq":
        reporters.update({source: (0, 1) for source in leg_sources[0]})
    quality = delete["SSRC"]
    assert quality.keys() == {str(source) for source in reporters}, quality.keys()
    for source, (side, count) in reporters.items():
        average = quality[str(source)]["average MOS"]
        fraction, cumulative, jitter = RTCP_SAMPLES[side]
        assert quality[str(source)]["cumulative loss"] == cumulative
        assert (average["samples"], average["jitter"], average["packet loss"]) == (
            count, jitter // 8, fraction * 100 // 256,
        ), average
    counts = {source: count for source, (_, count) in reporters.items()}
    print(f"{mos}: both sources preserved on peer-a, quality reporter samples {counts}")


def verify_legs(tags):
    assert tags.keys() == set(TAGS), tags.keys()
    for side, tag in enumerate(TAGS):
        media, = tags[tag]["medias"]
        rtp, = [stream for stream in media["streams"] if "RTP" in stream["flags"]]
        assert rtp["stats"] == {"packets": RTP_SAMPLES, "bytes": RTP_SAMPLES * 172, "errors": 0}
        ingress, = rtp["ingress SSRCs"]
        egress, = rtp["egress SSRCs"]
        assert ingress["SSRC"] == SOURCES[side] and egress["SSRC"] == SOURCES[1 - side]


def validate_capture(evidence, pcap):
    command = ["tshark", "-nr", str(pcap), "-Y",
               "udp.port == 2223 || (ip.src != 127.0.0.1 && udp.dstport >= 20000 && "
               "udp.dstport <= 20099 && (udp.payload[1:1] == c8 || udp.payload[1:1] == c9))",
               "-T", "fields", "-e", "frame.number", "-e", "frame.time_epoch",
               "-e", "udp.srcport", "-e", "udp.dstport", "-e", "udp.payload"]
    rows = subprocess.check_output(command, text=True, timeout=15)
    pending, responses, reports, session_lists = {}, {}, {}, []
    for row in rows.splitlines():
        number, timestamp, source, destination, raw = row.split("\t")
        packet = bytes.fromhex(raw)
        if destination == "2223" or source == "2223":
            cookie, sep, message = packet.partition(b" ")
            assert sep and cookie, number
            decoded = json.loads(message)
            if destination == "2223":
                pending[(source, cookie)] = decoded
            else:
                sent = pending.pop((destination, cookie))
                if sent["command"] in ("query", "delete"):
                    key = sent["call-id"], sent["command"]
                    assert key not in responses, key
                    responses[key] = int(number), decoded, sent
                elif sent["command"] == "list":
                    session_lists.append((int(number), decoded))
        else:
            reports.setdefault(int(destination), []).append((int(number), Decimal(timestamp), packet))
    assert not pending, "NG request without a response in capture"
    assert len(responses) == len(evidence) * 2
    if "source-switch" in evidence:
        delete_frame = responses["p7-rtcp-source-switch", "delete"][0]
        final_frame, final_list = session_lists[-1]
        assert final_frame > delete_frame and final_list["result"] == "ok" and final_list["calls"] == []
    for mode, result in evidence.items():
        query_frame, query, _ = responses["p7-rtcp-" + mode, "query"]
        delete_frame, delete, delete_request = responses["p7-rtcp-" + mode, "delete"]
        assert query_frame < delete_frame and query == result["query"] and delete == result["delete"]
        if mode == "scoped":
            assert "to-tag" not in delete_request and delete_request["from-tag"] == TAGS[0]
        else:
            assert "from-tag" not in delete_request and delete_request["to-tag"] == TAGS[1]
        relay = result["relay_ports"]
        # Bound by the prior delete as the relay can reuse ports between calls.
        previous_delete = max((frame for (_, command), (frame, _, _) in responses.items()
                               if command == "delete" and frame < query_frame), default=0)
        rounds = 2 if mode == "source-switch" else SCENARIO_ROUNDS[mode]
        sr_rounds = 0 if mode == "no-timestamp" else rounds
        for side, (_, rtcp_port) in enumerate(relay):
            inbound = [(frame, instant, packet) for frame, instant, packet in reports.get(rtcp_port, [])
                       if previous_delete < frame < query_frame]
            assert len(inbound) == rounds + sr_rounds, (mode, side, inbound)
            peer_port = relay[1 - side][1]
            peer_sends = {
                middle_ntp(*struct.unpack("!BBH6I", packet)[4:6]): instant
                for frame, instant, packet in reports.get(peer_port, [])
                if previous_delete < frame < query_frame and packet[1] == 200
            }
            sr = [packet for _, _, packet in inbound if packet[1] == 200]
            assert len(sr) == len(peer_sends) == sr_rounds
            assert [struct.unpack("!BBH6I", packet)[3:6] for packet in sr] == [
                (sources_for(mode, index)[side], *ntp_time(side, index)) for index in range(sr_rounds)
            ]
            rrs = [(frame, instant, packet) for frame, instant, packet in inbound if packet[1] == 201]
            assert len(rrs) == rounds
            rtt_values = {}
            for index, (frame, rr_time, packet) in enumerate(rrs):
                version, kind, length, reporter, subject, loss, seq, jitter, lsr, delay = struct.unpack("!BBH7I", packet)
                sources = sources_for(mode, index)
                last_seq = RTP_SAMPLES - 1 + (RTP_SAMPLES if mode == "source-switch" and index == 1 else 0)
                assert (version, kind, length, reporter, subject, seq) == (
                    0x81, 201, 7, sources[side], sources[1 - side], last_seq,
                ), frame
                fraction, cumulative, expected_jitter = RTCP_SAMPLES[side]
                expected_lsr = report_lsr(mode, middle_ntp(*ntp_time(1 - side, index)))
                assert (loss >> 24, loss & 0xFFFFFF, jitter) == (fraction, cumulative, expected_jitter), frame
                assert (lsr, delay) == (expected_lsr, DLSR if expected_lsr else 0), frame
                if mode in ("rtt", "scoped", "source-switch"):
                    other_sr_time = peer_sends[lsr]
                    assert other_sr_time < rr_time
                    rtt_values.setdefault(reporter, []).append(
                        int((rr_time - other_sr_time) * 1_000_000) - delay * 1_000_000 // 65536
                    )
            for reporter, samples_us in rtt_values.items():
                statistics = query["SSRC"].get(str(reporter))
                if mode == "source-switch" and statistics is None:
                    continue  # Reporter presence is verified separately for CQ and LQ.
                average = statistics["average MOS"]
                samples = average["samples"]
                assert 1 <= samples <= len(samples_us)
                expected_us = sum(samples_us[-samples:]) // samples
                # PCAP ingress and the media worker timestamp are distinct observation points.
                assert abs(average["round-trip time leg"] - expected_us) <= 5_000, (mode, side, average, expected_us)
        print(f"capture {mode}: NG query frame {query_frame}, delete frame {delete_frame}, "
              f"{rounds * 2} receiver reports on ingress")


if __name__ == "__main__":
    main()
