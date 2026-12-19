"""Compare RTPengine HEP RTCP events with the same synthetic loopback PCAP."""

from collections import Counter
from decimal import Decimal
import ipaddress
import json
from pathlib import Path
import struct
import subprocess
import sys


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


def read_wire(pcap):
    command = ["tshark", "-nr", str(pcap), "-Y",
               "udp.dstport == 19063 || (ip.src != 127.0.0.1 && udp.dstport >= 20000 && "
               "udp.dstport <= 20099 && (udp.payload[1:1] == c8 || udp.payload[1:1] == c9 || udp.payload[1:1] == ca))",
               "-T", "fields", "-e", "frame.number", "-e", "frame.time_epoch", "-e", "ip.src", "-e", "ip.dst",
               "-e", "udp.srcport", "-e", "udp.dstport", "-e", "udp.payload"]
    return subprocess.check_output(command, text=True, timeout=15).splitlines()


def verify(pcap):
    ingress, seen = {}, set()
    receivers = Counter()
    subjects = {}
    counts = Counter()
    for row in read_wire(pcap):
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
        assert hep[17] == b"p7-rtcp-source-switch" and int.from_bytes(hep[12], "big") == 271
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
        counts[kind] += 1
        if kind == 201:
            _, _, _, _, subject, loss, seq, jitter, lsr, delay = struct.unpack("!BBH7I", packet)
            assert message["report_count"] == 1
            assert message["report_blocks"] == [{
                "source_ssrc": subject, "highest_seq_no": seq, "fraction_lost": loss >> 24,
                "ia_jitter": jitter, "packets_lost": loss & 0xFFFFFF, "lsr": lsr, "dlsr": delay,
            }]
            pair = reporter, subject
            receivers[pair] += 1
            subjects.setdefault(reporter, set()).add(subject)
        if kind == 202:
            code, size = struct.unpack_from("!BB", packet, 8)
            cname = b"fixture-rtcp-cname.invalid"
            assert code == item["type"] == 1 and size == len(cname)
            assert packet[10:10 + size] == cname and item["text"] == cname.decode("ascii")

    assert len(seen) == sum(map(len, ingress.values())), "RTCP ingress without HEP"
    assert counts == {200: 4, 201: 4, 202: 1}
    assert sorted(map(len, subjects.values())) == [1, 1, 2]
    assert len(receivers) == 4 and set(receivers.values()) == {1}
    print(json.dumps({"sender_reports": counts[200], "receiver_reports": counts[201],
                      "distinct_reporter_source_pairs": len(receivers), "synthetic_sdes_exported": True}))


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
