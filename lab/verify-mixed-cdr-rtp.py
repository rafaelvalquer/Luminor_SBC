"""Validate the generator output of the mixed PCMA/G.729 regression."""

import argparse
import csv
import hashlib
import json
from pathlib import Path
import runpy
import struct
import subprocess
import sys


CASES = {
    ("bridge", "uac"): (31000, 8, 880, "192.168.57.10"),
    ("bridge", "uas"): (32000, 8, 440, "192.168.57.30"),
    ("transcode", "uac"): (33000, 8, 880, "192.168.57.11"),
    ("transcode", "uas"): (34000, 18, 440, "192.168.57.31"),
}


def capture_streams():
    command = ["tshark", "-n", "-r", "mixed.pcap", "-Y",
               "!icmp && ((ip.src == 192.168.57.20 && udp.dstport >= 31000 && udp.dstport <= 36499) || "
               "(ip.dst == 192.168.57.20 && udp.srcport >= 31000 && udp.srcport <= 36499))",
               "-T", "fields", "-e", "ip.src", "-e", "udp.srcport", "-e", "ip.dst", "-e", "udp.dstport",
               "-e", "udp.payload"]
    endpoints = {address: (base, codec) for base, codec, _, address in CASES.values()}
    groups = [base for base, _, _, _ in CASES.values()]
    flows = {port: {} for port in groups}
    sent = {port: set() for port in groups}
    duplicates = dict.fromkeys(groups, 0)
    chosen = {}
    samples = {port: {} for port in groups}
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as tshark:
        for line in tshark.stdout:
            source, source_port, address, port, payload = line.rstrip("\n").split("\t")
            outbound = source != "192.168.57.20"
            if outbound:
                address, port = source, source_port
            port = int(port)
            packet = bytes.fromhex(payload)
            if len(packet) <= 12 or packet[0] != 0x80 or packet[1] & 0x7f not in (8, 18):
                continue
            if address not in endpoints:
                raise RuntimeError(f"RTP used unexpected endpoint {address}:{port}")
            group, codec = endpoints[address]
            if packet[1] & 0x7f != codec:
                continue
            if not group <= port <= group + 2499:
                raise RuntimeError(f"RTP used port outside the endpoint range: {address}:{port}")
            sequence, timestamp = struct.unpack_from("!HI", packet, 2)
            stream = port, packet[8:12]
            if outbound:
                sent[group].add(stream)
                continue
            packets = flows[group].setdefault(stream, {})
            if sequence in packets:
                if timestamp != packets[sequence]:
                    raise RuntimeError(f"RTP sequence reused with a changed timestamp: {address}:{port}")
                duplicates[group] += 1
                continue
            packets[sequence] = timestamp
            if chosen.setdefault(group, stream) == stream:
                samples[group][sequence] = packet[12:]
        if tshark.wait():
            raise RuntimeError("could not read generator RTP capture")

    def ordered(packets):
        first = next(iter(packets))
        return sorted(packets, key=lambda seq: ((seq - first + 32768) % 65536) - 32768)

    for group_flows in flows.values():
        for packets in group_flows.values():
            order = ordered(packets)
            for previous, current in zip(order, order[1:]):
                step = (current - previous) % 65536
                if (packets[current] - packets[previous]) % (1 << 32) != 160 * step:
                    raise RuntimeError("RTP timestamps do not advance with the 20 ms sequence cadence")
    audio = {group: b"".join(packets[seq] for seq in ordered(packets)) for group, packets in samples.items() if packets}
    return flows, sent, duplicates, audio


def check_tone(encoded, codec, frequency, tone_fraction):
    format_args = ["-f", "g729"] if codec == 18 else ["-f", "alaw", "-ar", "8000", "-ac", "1"]
    pcm = subprocess.run(["ffmpeg", "-v", "error", *format_args, "-i", "pipe:0",
                          "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"],
                         input=encoded, capture_output=True, check=True).stdout
    samples = [value for (value,) in struct.iter_unpack("<h", pcm)]
    windows = [samples[i:i + 1600] for i in range(0, len(samples) - 1599, 1600)]
    matches = 0
    for window in windows:
        mean = sum(window) / len(window)
        centered = [value - mean for value in window]
        energy = sum(value ** 2 for value in centered)
        matches += energy >= len(window) * 100 ** 2 and tone_fraction(centered, frequency, energy) >= .8
    if len(windows) < 9 or matches < .9 * len(windows):
        raise RuntimeError(f"insufficient audio tone {frequency} Hz: {matches}/{len(windows)}")
    return {"matched": matches, "windows": len(windows), "frequency_hz": frequency}


def main(bridge, transcode=None):
    explicit = transcode is not None
    expected = {"bridge": bridge, "transcode": transcode if explicit else bridge}
    if any(not 1 <= count <= 1200 for count in expected.values()):
        raise ValueError("expected call count outside the supported class budget")
    tone_fraction = runpy.run_path(str(Path(__file__).with_name("sipp") / "check-pcma-tones.py"))["tone_fraction"]
    flows, sent, duplicates, samples = capture_streams()
    summary = {}
    failures = []
    expected_legs = {f"{scenario}/{leg}" for scenario, leg in CASES}
    exits = [line.split("	") for line in Path("sipp-exits.tsv").read_text().splitlines()]
    if len(exits) != len(expected_legs) or {leg for leg, _ in exits} != expected_legs:
        raise RuntimeError("SIPp exit report differs from the expected legs")
    failures.extend(f"SIPp exited with {status} for {leg}" for leg, status in exits if status != "0")
    for (scenario, leg), (port, codec, frequency, _) in CASES.items():
        with Path(scenario, f"{leg}.csv").open() as stream:
            row = list(csv.DictReader(stream, delimiter=";"))[-1]
        stream_sizes = [len(packets) for packets in flows[port].values()]
        result = {"completed": int(row["SuccessfulCall(C)"]), "failed": int(row["FailedCall(C)"]),
                  "retransmissions": int(row["Retransmissions(C)"]), "rtp": sum(stream_sizes), "payload_type": codec,
                  "rtp_flows": len(stream_sizes), "min_rtp_per_flow": min(stream_sizes, default=0),
                  "rtp_sent_flows": len(sent[port]), "rtp_duplicates": duplicates[port]}
        count = expected[scenario]
        if (result["completed"] != count or result["failed"] or len(stream_sizes) != count
                or len(sent[port]) != count or result["min_rtp_per_flow"] < 95):
            failures.append(f"mixed SIP/RTP failed for {scenario}/{leg}")
        if explicit and (duplicates[port] or any(size != 100 for size in stream_sizes)):
            failures.append(f"incomplete or duplicate media packets for {scenario}/{leg}")
        if port in samples:
            try:
                result["tone"] = check_tone(samples[port], codec, frequency, tone_fraction)
            except RuntimeError as error:
                failures.append(f"{scenario}/{leg}: {error}")
        summary.setdefault(scenario, {})[leg] = result
    with Path("mixed.pcap").open("rb") as capture:
        summary["pcap_sha256"] = hashlib.file_digest(capture, "sha256").hexdigest()
    delay = Path("rtp-start-delay-ms.txt")
    if delay.is_file():
        summary["rtp_start_delay_ms"] = int(delay.read_text())
    if explicit:
        summary["calls_by_class"] = expected
    summary["failures"] = failures
    Path("summary.tmp").write_text(json.dumps(summary, indent=2) + "\n")
    Path("summary.tmp").replace("summary.json")
    print(json.dumps(summary))
    return int(bool(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge", type=int)
    parser.add_argument("transcode", type=int, nargs="?")
    args = parser.parse_args()
    sys.exit(main(args.bridge, args.transcode))
