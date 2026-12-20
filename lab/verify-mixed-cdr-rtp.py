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


G729_FIXTURE_SHA256 = "72a2726e6d5cab97ee5c9450d8a6db31a965b0c80279dcbafad97b7f0c632a19"


def prepare_media(seconds):
    if not 30 <= seconds <= 60:
        raise ValueError("long media duration must be between 30 and 60 seconds")
    for name, bytes_per_second in (("bridge/uac.alaw", 8000), ("bridge/uas.alaw", 8000),
                                   ("transcode/uac.alaw", 8000), ("transcode/uas.g729", 1000)):
        path = Path(name)
        with path.open("rb") as source:
            content = source.read(2 * bytes_per_second + 1)
        if len(content) != 2 * bytes_per_second:
            raise ValueError(f"invalid two-second fixture length: {name}")
        if name.endswith(".g729") and hashlib.sha256(content).hexdigest() != G729_FIXTURE_SHA256:
            raise ValueError("unexpected hash for the paired G.729 tone")
        path.write_bytes((content * ((seconds + 1) // 2))[:seconds * bytes_per_second])


def capture_streams(expected, *, measure_duration=False):
    from mixed_workload_budget import endpoint_span

    port_spans = {base: endpoint_span(expected[group]) for (group, _), (base, _, _, _) in CASES.items()}
    upper_port = max(base + span for base, span in port_spans.items())
    command = ["tshark", "-n", "-r", "mixed.pcap", "-Y",
               f"!icmp && ((ip.src == 192.168.57.20 && udp.dstport >= 31000 && udp.dstport <= {upper_port}) || "
               f"(ip.dst == 192.168.57.20 && udp.srcport >= 31000 && udp.srcport <= {upper_port}))",
               "-T", "fields", "-e", "ip.src", "-e", "udp.srcport", "-e", "ip.dst", "-e", "udp.dstport",
               "-e", "udp.payload"]
    if measure_duration:
        command.extend(("-e", "frame.time_epoch"))
    tx_flows = {}
    flow_times = {}
    endpoints = {address: (base, codec) for base, codec, _, address in CASES.values()}
    groups = [base for base, _, _, _ in CASES.values()]
    flows = {port: {} for port in groups}
    sent = {port: set() for port in groups}
    duplicates = dict.fromkeys(groups, 0)
    chosen = {}
    samples = {port: {} for port in groups}
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as tshark:
        for line in tshark.stdout:
            source, source_port, address, port, payload, *epoch = line.rstrip("\n").split("\t")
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
            if not group <= port <= group + port_spans[group]:
                raise RuntimeError(f"RTP used port outside the endpoint range: {address}:{port}")
            sequence, timestamp = struct.unpack_from("!HI", packet, 2)
            stream = port, packet[8:12]
            if outbound:
                sent[group].add(stream)
                if not measure_duration:
                    continue
            direction = tx_flows.setdefault(group, {}) if outbound else flows[group]
            packets = direction.setdefault(stream, {})
            if measure_duration:
                arrival = float(epoch[0])
                key = (outbound, group, stream)
                first, last, max_gap = flow_times.get(key, (arrival, arrival, 0.0))
                flow_times[key] = (min(first, arrival), max(last, arrival), max(max_gap, arrival - last))
            if sequence in packets:
                if timestamp != packets[sequence]:
                    raise RuntimeError(f"RTP sequence reused with a changed timestamp: {address}:{port}")
                duplicates[group] += 1
                continue
            packets[sequence] = timestamp
            if not outbound and chosen.setdefault(group, stream) == stream:
                samples[group][sequence] = packet[12:]
        if tshark.wait():
            raise RuntimeError("could not read generator RTP capture")

    def ordered(packets):
        first = next(iter(packets))
        return sorted(packets, key=lambda seq: ((seq - first + 32768) % 65536) - 32768)

    for group_flows in (*flows.values(), *tx_flows.values()):
        for packets in group_flows.values():
            order = ordered(packets)
            for previous, current in zip(order, order[1:]):
                step = (current - previous) % 65536
                if (measure_duration and step != 1) or (packets[current] - packets[previous]) % (1 << 32) != 160 * step:
                    raise RuntimeError("RTP timestamps do not advance with the 20 ms sequence cadence")
    audio = {group: b"".join(packets[seq] for seq in ordered(packets)) for group, packets in samples.items() if packets}
    if measure_duration:
        return flows, sent, duplicates, audio, tx_flows, flow_times
    return flows, sent, duplicates, audio


def check_tone(encoded, codec, frequency, tone_fraction, *, continuous=False):
    format_args = ["-f", "g729"] if codec == 18 else ["-f", "alaw", "-ar", "8000", "-ac", "1"]
    pcm = subprocess.run(["ffmpeg", "-v", "error", *format_args, "-i", "pipe:0",
                          "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"],
                         input=encoded, capture_output=True, check=True).stdout
    samples = [value for (value,) in struct.iter_unpack("<h", pcm)]
    windows = [samples[i:i + 1600] for i in range(0, len(samples) - 1599, 1600)]
    matches = []
    for window in windows:
        mean = sum(window) / len(window)
        centered = [value - mean for value in window]
        energy = sum(value ** 2 for value in centered)
        matches.append(energy >= len(window) * 100 ** 2 and tone_fraction(centered, frequency, energy) >= .8)
    if continuous:
        for offset in range(0, len(matches), 10):
            batch = matches[offset:offset + 10]
            if sum(batch) < .9 * len(batch):
                raise RuntimeError(f"interrupted audio tone {frequency} Hz after {offset / 5:.1f} s")
    valid = sum(matches)
    if len(windows) < 9 or valid < .9 * len(windows):
        raise RuntimeError(f"insufficient audio tone {frequency} Hz: {valid}/{len(windows)}")
    return {"matched": valid, "windows": len(windows), "frequency_hz": frequency}


def duration_metrics(port, count, media_seconds, rx, tx, arrivals):
    frames = media_seconds * 50
    measured = {}
    for outbound, direction, streams in ((True, "sent", tx), (False, "received", rx)):
        if len(streams) != count or any(len(packets) != frames for packets in streams.values()):
            raise ValueError(f"incorrect {direction} RTP packet count")
        durations = [arrivals[outbound, port, stream] for stream in streams]
        minimum = min(last - first for first, last, _ in durations)
        maximum_gap = max(gap for _, _, gap in durations)
        if minimum < media_seconds - .30 or maximum_gap > .250:
            raise ValueError(f"invalid {direction} RTP duration {minimum:.3f}s or gap {maximum_gap:.3f}s")
        measured[f"rtp_{direction}_packets"] = frames * count
        measured[f"rtp_{direction}_min_seconds"] = round(minimum, 6)
        measured[f"rtp_{direction}_max_gap_ms"] = round(1000 * maximum_gap, 3)
    return measured


def main(bridge, transcode=None, media_seconds=0):
    from mixed_workload_budget import MAX_CALLS_PER_CLASS

    explicit = transcode is not None
    expected = {"bridge": bridge, "transcode": transcode if explicit else bridge}
    if any(not 1 <= count <= MAX_CALLS_PER_CLASS for count in expected.values()):
        raise ValueError("expected call count outside the supported class budget")
    tone_fraction = runpy.run_path(str(Path(__file__).with_name("sipp") / "check-pcma-tones.py"))["tone_fraction"]
    if media_seconds:
        if not explicit or not 30 <= media_seconds <= 60 or sum(expected.values()) * media_seconds * 200 > 600000:
            raise ValueError("invalid long media proof budget")
        flows, sent, duplicates, samples, tx, arrivals = capture_streams(expected, measure_duration=True)
    else:
        flows, sent, duplicates, samples = capture_streams(expected)
    frames_per_call = media_seconds * 50 if media_seconds else 100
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
        if explicit and (duplicates[port] or any(size != frames_per_call for size in stream_sizes)):
            failures.append(f"incomplete or duplicate media packets for {scenario}/{leg}")
        if media_seconds:
            try:
                result.update(duration_metrics(port, count, media_seconds, flows[port], tx.get(port, {}), arrivals))
            except ValueError as error:
                failures.append(f"{scenario}/{leg}: {error}")
        if port in samples:
            try:
                result["tone"] = check_tone(samples[port], codec, frequency, tone_fraction,
                                            continuous=bool(media_seconds))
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
    if media_seconds:
        summary["media_seconds"] = media_seconds
        summary["rtp_frames_per_call"] = frames_per_call
    summary["failures"] = failures
    Path("summary.tmp").write_text(json.dumps(summary, indent=2) + "\n")
    Path("summary.tmp").replace("summary.json")
    print(json.dumps(summary))
    return int(bool(failures))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bridge", type=int, nargs="?")
    parser.add_argument("transcode", type=int, nargs="?")
    parser.add_argument("--media-seconds", type=int, default=0)
    parser.add_argument("--prepare-media", type=int)
    args = parser.parse_args()
    if args.prepare_media is not None:
        if args.bridge is not None or args.media_seconds:
            parser.error("--prepare-media cannot be combined with a capture check")
        prepare_media(args.prepare_media)
    else:
        if args.bridge is None:
            parser.error("capture verification needs the bridge call count")
        sys.exit(main(args.bridge, args.transcode, args.media_seconds))
