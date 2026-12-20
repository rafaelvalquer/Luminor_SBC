"""Compare RTPengine HEP RTCP events with the same synthetic loopback PCAP."""

import argparse
from collections import Counter
from decimal import Decimal
from hashlib import sha256
import ipaddress
import json
from pathlib import Path
import socket
import struct
import subprocess


def chunks(datagram):
    assert len(datagram) >= 6 and datagram[:4] == b"HEP3"
    assert int.from_bytes(datagram[4:6], "big") == len(datagram)
    result = {}
    offset = 6
    while offset < len(datagram):
        assert len(datagram) - offset >= 6
        vendor, kind, length = struct.unpack_from("!HHH", datagram, offset)
        assert 6 <= length <= len(datagram) - offset
        if vendor == 0:
            assert kind not in result
            result[kind] = datagram[offset + 6:offset + length]
        offset += length
    return result


def discard_loopback():
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sink:
        sink.bind(("127.0.0.1", 19063))
        print("ready", flush=True)
        while True:
            sink.recv(65535)


def read_wire(pcap, relay):
    command = ["tshark", "-nr", str(pcap), "-Y",
               f"udp.dstport == 19063 || (ip.dst == {relay} && ip.src != {relay} && udp.dstport >= 20000 && "
               "udp.dstport <= 20199 && (udp.payload[1:1] == c8 || udp.payload[1:1] == c9 || udp.payload[1:1] == ca))",
               "-T", "fields", "-e", "frame.number", "-e", "frame.time_epoch", "-e", "ip.src", "-e", "ip.dst",
               "-e", "udp.srcport", "-e", "udp.dstport", "-e", "udp.payload"]
    return subprocess.check_output(command, text=True, timeout=15).splitlines()


def verify(pcap, correlation=None):
    ingress, seen = {}, set()
    counts, receivers, paths = {}, {}, Counter()
    calls = {}
    if correlation:
        report = json.loads(correlation.read_text())
        assert report["capture_sha256"] == sha256(pcap.read_bytes()).hexdigest()
        calls = {row["ng_id_sha256"]: row for row in report["calls"]}
        assert len(calls) == 2 and report["remaining_ng_sessions"] == 0
    relay = "192.168.56.20" if correlation else "127.0.0.1"
    for row in read_wire(pcap, relay):
        frame, timestamp, src, dst, sport, dport, raw = row.split("\t")
        payload = bytes.fromhex(raw)
        instant = Decimal(timestamp)
        if dport != "19063":
            key = src, dst, int(sport), int(dport)
            ingress.setdefault(key, []).append((int(frame), instant, payload))
            continue

        assert dst == "127.0.0.1" and src == "127.0.0.1"
        hep = chunks(payload)
        assert hep[1] == b"\x02" and hep[2] == b"\x11" and hep[11] == b"\x05"
        assert int.from_bytes(hep[12], "big") == 271
        call_id = sha256(hep[17]).hexdigest()
        if not correlation:
            assert hep[17] == b"p7-rtcp-source-switch"
        call_counts = counts.setdefault(call_id, Counter())
        call_receivers = receivers.setdefault(call_id, Counter())
        key = (str(ipaddress.IPv4Address(hep[3])), str(ipaddress.IPv4Address(hep[4])),
               int.from_bytes(hep[7], "big"), int.from_bytes(hep[8], "big"))
        report_time = Decimal(int.from_bytes(hep[9], "big")) + Decimal(int.from_bytes(hep[10], "big")) / 1_000_000
        message = json.loads(hep[15])
        kind = message.get("type", 202)
        if kind == 202:
            item, = message["sdes_information"]
            assert message["sdes_report_count"] == 1
            reporter = item["sdes_chunk_ssrc"]
        else:
            assert kind in (200, 201)
            reporter = message["ssrc"]
        candidates = [
            (number, packet) for number, start, packet in ingress[key]
            if number not in seen and number < int(frame)
            and abs(start - report_time) < Decimal("0.05")
            and packet[1] == kind and struct.unpack_from("!I", packet, 4)[0] == reporter
        ]
        assert len(candidates) == 1, f"HEP frame {frame}: {len(candidates)} matching ingress packets"
        number, packet = candidates[0]
        assert report_time <= instant + Decimal("0.05")
        seen.add(number)
        call_counts[kind] += 1
        if correlation:
            call = calls[call_id]
            rejected, answered = call["attempts"]
            assert rejected["sip"] == 503 and answered["sip"] == 200
            assert rejected["ng_delete_reply_frame"] < call["ingress_answer_frame"] < number
            assert int(frame) < call["ng_query_reply_frame"] < answered["ng_delete_reply_frame"]
            assert key[1] == relay
            source, = [tag for tag, leg in answered["legs"].items() if leg["endpoint"] == key[0]]
            if "rtcp_monologues" in answered:
                expected = answered["rtcp_monologues"]
                other, = set(expected["ids"]) - {source}
                path = message["luminor_path"]
                expected_path = {"version": 1, "created_sec": expected["created"][0],
                                 "created_usec": expected["created"][1], "source_monologue": expected["ids"][source],
                                 "destination_monologue": expected["ids"][other]}
                if "generation" in expected:
                    expected_path.update(version=2, generation=expected["generation"])
                if "epoch" in expected:
                    expected_path.update(version=3, epoch=expected["epoch"])
                if "start_us" in expected:
                    assert expected["start_us"] <= int(report_time * 1_000_000) < expected["end_us"]
                assert path == expected_path
                assert all(type(value) is int for key, value in path.items() if key != "generation")
                paths[call_id, source] += 1
            else:
                assert "luminor_path" not in message
        if kind == 201:
            _, _, _, _, subject, loss, seq, jitter, lsr, delay = struct.unpack("!BBH7I", packet)
            assert message["report_count"] == 1
            assert message["report_blocks"] == [{
                "source_ssrc": subject, "highest_seq_no": seq, "fraction_lost": loss >> 24,
                "ia_jitter": jitter, "packets_lost": loss & 0xFFFFFF, "lsr": lsr, "dlsr": delay,
            }]
            pair = reporter, subject
            call_receivers[pair] += 1
        if kind == 202:
            code, size = struct.unpack_from("!BB", packet, 8)
            cname = b"fixture-rtcp-cname.invalid"
            assert code == item["type"] == 1 and size == len(cname)
            assert packet[10:10 + size] == cname and item["text"] == cname.decode("ascii")

    assert len(seen) == sum(map(len, ingress.values())), "RTCP ingress without HEP"
    if correlation:
        assert counts.keys() == calls.keys()
        assert len(set.union(*(set(pairs) for pairs in receivers.values()))) == sum(map(len, receivers.values()))
        for identity, call in calls.items():
            answered = call["attempts"][1]
            pairs = receivers[identity]
            if "rtcp_source_switch" in answered:
                assert counts[identity] == {200: 4, 201: 4}
                assert_switch_pairs(pairs)
                assert Counter(source for source, _ in pairs) == {
                    int(source): samples for source, samples in answered["rtcp_source_switch"].items()
                }
            else:
                assert counts[identity] == {200: 2, 201: 2}
                assert pairs == {(row["reporter_ssrc"], row["reported_source_ssrc"]): 1
                                 for row in answered["rtcp_quality"].values()}
        expected_paths = {(identity, leg): counts[identity][200] for identity, call in calls.items()
                          if "rtcp_monologues" in call["attempts"][1] for leg in call["attempts"][1]["legs"]}
        assert paths == expected_paths, paths
        print(json.dumps({"answered_attempts": len(calls), "rr_by_call": sorted(row[201] for row in counts.values()),
                          "rejected_attempts_with_rtcp": 0, "hep_paths_verified_against_ng": sum(paths.values())}))
    else:
        observed, = counts.values()
        pairs, = receivers.values()
        assert observed == {200: 4, 201: 4, 202: 1}
        assert_switch_pairs(pairs)
        print(json.dumps({"sender_reports": observed[200], "receiver_reports": observed[201],
                          "distinct_reporter_source_pairs": len(pairs), "synthetic_sdes_exported": True}))


def verify_fanout(pcap, fixture_path):
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    assert fixture["remaining_ng_sessions"] == 0
    command = ["tshark", "-nr", str(pcap), "-Y", "udp.payload", "-T", "fields",
               "-e", "ip.src", "-e", "ip.dst", "-e", "udp.srcport", "-e", "udp.dstport", "-e", "udp.payload"]
    rows = subprocess.check_output(command, text=True, timeout=15)
    peers, relay = ([tuple(endpoint) for endpoint in fixture[key]] for key in ("peers", "relay"))
    reporters = {101: 0, 102: 0, 103: 1, 104: 0}
    identities = fixture.get("monologues")
    destinations = {101: (1,), 102: (1, 2), 103: (0,), 104: (1,)}
    sent, forwarded, exported, paths = {}, {}, {}, {}
    for row in rows.splitlines():
        src, dst, sport, dport, raw = row.split("\t")
        source, destination = (src, int(sport)), (dst, int(dport))
        payload = bytes.fromhex(raw)
        if destination == ("127.0.0.1", 19063):
            hep = chunks(payload)
            assert source[0] == "127.0.0.1"
            assert hep[17] == b"p7-rtcp-fanout" and hep[11] == b"\x05"
            assert hep[1] == b"\x02" and hep[2] == b"\x11"
            assert int.from_bytes(hep[12], "big") == 271
            message = json.loads(hep[15])
            marker = message["sender_information"]["rtp_timestamp"]
            assert message["type"] == 200 and marker in sent
            side = reporters[marker]
            assert (str(ipaddress.IPv4Address(hep[3])), int.from_bytes(hep[7], "big")) == peers[side]
            assert (str(ipaddress.IPv4Address(hep[4])), int.from_bytes(hep[8], "big")) == relay[side]
            ssrc, seconds, fraction, timestamp, packets, octets = struct.unpack_from("!6I", sent[marker], 4)
            assert message["ssrc"] == ssrc and message["report_count"] == 0 and message["report_blocks"] == []
            assert message["sender_information"] == {
                "ntp_timestamp_sec": seconds, "ntp_timestamp_usec": fraction, "rtp_timestamp": timestamp,
                "packets": packets, "octets": octets,
            }
            if identities is None:
                assert "luminor_path" not in message
            else:
                path = message["luminor_path"]
                expected = {"version": 1, "created_sec": fixture["created"][0],
                            "created_usec": fixture["created"][1], "source_monologue": identities[side],
                            "destination_monologue": path["destination_monologue"]}
                if fixture.get("generation"):
                    expected.update(version=2, generation=fixture["generation"])
                if fixture.get("epochs"):
                    expected.update(version=3, epoch=fixture["epochs"][str(marker)])
                assert path == expected
                assert all(type(value) is int for key, value in path.items() if key != "generation")
                paths.setdefault(marker, Counter())[path["destination_monologue"]] += 1
            exported.setdefault(marker, []).append(payload)
        elif len(payload) == 28 and payload[:4] == b"\x80\xc8\x00\x06":
            marker, = struct.unpack_from("!I", payload, 16)
            assert marker in reporters
            side = reporters[marker]
            if (source, destination) == (peers[side], relay[side]):
                assert marker not in sent
                sent[marker] = payload
            else:
                assert payload == sent[marker]
                forwarded.setdefault(marker, Counter())[source, destination] += 1

    assert sent.keys() == reporters.keys(), sent
    assert forwarded == {101: {(relay[1], peers[1]): 1},
                         102: {(relay[1], peers[1]): 1, (relay[2], peers[2]): 1},
                         103: {(relay[0], peers[0]): 1}, 104: {(relay[1], peers[1]): 1}}, forwarded
    expected = {101: 1, 102: 2, 103: 1, 104: 1}
    assert {marker: len(packets) for marker, packets in exported.items()} == expected
    identical = len(set(exported[102])) == 1
    if identities is None:
        assert identical, "copies carry different HEP bytes"
    else:
        assert not identical
        assert paths == {marker: Counter(identities[leg] for leg in legs)
                         for marker, legs in destinations.items()}, paths
    print(json.dumps({"ingress_sender_reports": len(sent), "hep_sender_reports": sum(expected.values()),
                      "mirrored_hep_byte_identical": identical, "paths_verified_against_ng": identities is not None,
                      "remaining_ng_sessions": 0}))


def verify_epochs(pcap, fixture_path):
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    opened, invalidated, resumed = (fixture[key] for key in ("opened", "invalidated", "resumed"))

    def instant(receipt):
        return receipt["observed_sec"] * 1_000_000 + receipt["observed_usec"]

    phases = ((opened, instant(invalidated)), (invalidated, instant(resumed)), (resumed, fixture["closed_us"]))
    command = ["tshark", "-nr", str(pcap), "-Y", "udp.dstport == 19063", "-T", "fields", "-e", "udp.payload"]
    seen = set()
    for raw in subprocess.check_output(command, text=True, timeout=15).splitlines():
        hep = chunks(bytes.fromhex(raw))
        assert hep[11] == b"\x05" and hep[17] == b"p7-rtcp-renegotiation"
        message = json.loads(hep[15])
        marker = message["sender_information"]["rtp_timestamp"]
        assert marker in range(201, 207) and marker not in seen
        seen.add(marker)
        index = marker - 201
        phase, closed_us = phases[index // 2]
        ids = opened["from_monologue"], opened["to_monologue"]
        source, destination = ids[index % 2], ids[1 - index % 2]
        assert message["luminor_path"] == {
            "version": 3, "generation": phase["generation"], "epoch": phase["epoch"],
            "created_sec": opened["created_sec"], "created_usec": opened["created_usec"],
            "source_monologue": source, "destination_monologue": destination,
        }
        observed = int.from_bytes(hep[9], "big") * 1_000_000 + int.from_bytes(hep[10], "big")
        assert instant(phase) <= observed < closed_us
    assert seen == set(range(201, 207))
    print(json.dumps({"reports_before_offer": 2, "reports_pending_answer": 2, "reports_after_answer": 2,
                      "stable_monologue_ids": True, "distinct_epochs": 3}))


def assert_switch_pairs(pairs):
    subjects = {}
    for reporter, subject in pairs:
        subjects.setdefault(reporter, set()).add(subject)
    assert sorted(map(len, subjects.values())) == [1, 1, 2]
    assert len(pairs) == 4 and set(pairs.values()) == {1}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path, nargs="?")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--correlation", type=Path)
    group.add_argument("--fanout", type=Path, help="verify the fanout capture against its live fixture")
    group.add_argument("--epochs", type=Path, help="verify the renegotiation capture against its live fixture")
    parser.add_argument("--discard", action="store_true")
    args = parser.parse_args()
    if args.discard and args.pcap is None and args.correlation is None and args.fanout is None and args.epochs is None:
        discard_loopback()
    elif args.pcap and not args.discard:
        if args.fanout:
            verify_fanout(args.pcap, args.fanout)
        elif args.epochs:
            verify_epochs(args.pcap, args.epochs)
        else:
            verify(args.pcap, args.correlation)
    else:
        parser.error("provide a capture or use --discard")
