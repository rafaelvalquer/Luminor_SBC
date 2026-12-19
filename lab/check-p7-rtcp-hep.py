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
    counts, receivers = {}, {}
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
            assert key[0] in {leg["endpoint"] for leg in answered["legs"].values()} and key[1] == relay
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
        print(json.dumps({"answered_attempts": len(calls), "rr_by_call": sorted(row[201] for row in counts.values()),
                          "rejected_attempts_with_rtcp": 0}))
    else:
        observed, = counts.values()
        pairs, = receivers.values()
        assert observed == {200: 4, 201: 4, 202: 1}
        assert_switch_pairs(pairs)
        print(json.dumps({"sender_reports": observed[200], "receiver_reports": observed[201],
                          "distinct_reporter_source_pairs": len(pairs), "synthetic_sdes_exported": True}))


def assert_switch_pairs(pairs):
    subjects = {}
    for reporter, subject in pairs:
        subjects.setdefault(reporter, set()).add(subject)
    assert sorted(map(len, subjects.values())) == [1, 1, 2]
    assert len(pairs) == 4 and set(pairs.values()) == {1}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pcap", type=Path, nargs="?")
    parser.add_argument("--correlation", type=Path)
    parser.add_argument("--discard", action="store_true")
    args = parser.parse_args()
    if args.discard and args.pcap is None and args.correlation is None:
        discard_loopback()
    elif args.pcap and not args.discard:
        verify(args.pcap, args.correlation)
    else:
        parser.error("provide a capture or use --discard")
