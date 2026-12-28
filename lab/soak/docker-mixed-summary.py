"""Verify completion and per-leg RTP coverage for the mixed soak."""

import csv
import json
from pathlib import Path
import struct
import subprocess
import sys


CASES = {("bridge", "uac"): (31000, 8), ("bridge", "uas"): (32000, 8),
         ("transcode", "uac"): (33000, 8), ("transcode", "uas"): (34000, 18)}
MIN_PACKETS_PER_FLOW = 95
MAX_SEQUENCE_SPAN = 100
PAYLOAD_BYTES = {8: 160, 18: 20}


def verify_rtp(lines, expected_calls):
    groups = {port: {} for port, _ in CASES.values()}
    codecs = dict(CASES.values())
    for line in lines:
        port, payload = line.strip().split("\t")
        destination = int(port)
        group = destination // 1000 * 1000
        packet = bytes.fromhex(payload)
        codec = codecs.get(group)
        if len(packet) < 12 or packet[0] >> 6 != 2 or packet[1] & 0x7f != codec:
            continue
        if packet[0] != 0x80 or len(packet) != 12 + PAYLOAD_BYTES[codec]:
            raise ValueError(f"unexpected RTP audio size or header on port {destination}")

        sequence, timestamp, ssrc = struct.unpack_from("!HII", packet, 2)
        stream = (destination, ssrc)
        previous = groups[group].get(stream)
        if previous is None:
            count = span = 1
        else:
            last_sequence, last_timestamp, count, span = previous
            step = (sequence - last_sequence) % (1 << 16)
            if not 0 < step < (1 << 15):
                raise ValueError(f"repeated or out-of-order RTP sequence on port {destination}")
            if (timestamp - last_timestamp) % (1 << 32) != 160 * step:
                raise ValueError(f"unexpected RTP timestamp cadence on port {destination}")
            span += step
            if span > MAX_SEQUENCE_SPAN:
                raise ValueError(f"RTP sequence span exceeds {MAX_SEQUENCE_SPAN} on port {destination}")
            count += 1
        groups[group][stream] = (sequence, timestamp, count, span)

    metrics = {}
    for group, streams in groups.items():
        counts = [count for _, _, count, _ in streams.values()]
        minimum = min(counts, default=0)
        if len(counts) != expected_calls or minimum < MIN_PACKETS_PER_FLOW:
            raise ValueError(f"port group {group}: {len(counts)}/{expected_calls} RTP flows, "
                             f"minimum {minimum} packets per flow")
        metrics[group] = {"matching_rtp": sum(counts), "payload": codecs[group],
                          "rtp_flows": len(counts), "min_rtp_per_flow": minimum}
    return metrics


def main(expected):
    summary = {}
    for scenario, leg in CASES:
        with Path(scenario, f"{leg}.csv").open() as source:
            row = list(csv.DictReader(source, delimiter=";"))[-1]
        data = {"completed": int(row["SuccessfulCall(C)"]), "failed": int(row["FailedCall(C)"]),
                "retransmissions": int(row["Retransmissions(C)"])}
        assert data["completed"] == expected and data["failed"] == 0, (scenario, leg, data)
        summary.setdefault(scenario, {})[leg] = data

    if Path("mixed.pcap").exists():
        command = ["tshark", "-n", "-r", "mixed.pcap", "-Y",
                   "ip.src == 192.168.56.20 && udp.dstport >= 31000 && udp.dstport <= 34999",
                   "-T", "fields", "-e", "udp.dstport", "-e", "udp.payload"]
        with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as tool:
            try:
                media = verify_rtp(tool.stdout, expected)
            except Exception:
                tool.terminate()
                raise
            if tool.wait() != 0:
                raise RuntimeError("could not read the soak RTP capture")
        for (scenario, leg), (port, _) in CASES.items():
            summary[scenario][leg].update(media[port])
        summary["pcap_sha256"] = Path("mixed.pcap.sha256").read_text().split()[0]
    Path("summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary))


if __name__ == "__main__":
    main(int(sys.argv[1]))
