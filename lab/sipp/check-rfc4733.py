"""Verify the two test digits and their RFC 4733 event framing in a SIPp capture."""

import argparse
from collections import defaultdict
from ipaddress import IPv4Address
import struct
import subprocess


def verify_event(packets, digit):
    expected_durations = [160, 320, 480, 640, 800, 800, 800]
    if len(packets) != len(expected_durations):
        raise ValueError(f"digit {digit}: expected seven event packets, got {len(packets)}")
    sequence, timestamp, _, _ = packets[0]
    for index, ((seq, ts, marker, payload), duration) in enumerate(zip(packets, expected_durations)):
        expected = struct.pack("!BBH", digit, 10 if index < 4 else 0x8A, duration)
        if (seq, ts, marker, payload) != ((sequence + index) % 65536, timestamp, index == 0, expected):
            raise ValueError(f"digit {digit}: unexpected event, duration, marker or sequence at packet {index + 1}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("mode", choices=("keep", "probe-strip"))
    parser.add_argument("--uas", type=IPv4Address, default=IPv4Address("192.168.56.30"))
    args = parser.parse_args()
    command = ["tshark", "-n", "-r", args.capture, "-Y", "rtp.p_type == 101", "-T", "fields"]
    for field in ("ip.src", "ip.dst", "rtp.seq", "rtp.timestamp", "rtp.marker", "rtp.payload"):
        command.extend(("-e", field))
    try:
        captured = subprocess.check_output(command, text=True)
        legs = defaultdict(list)
        for line in captured.splitlines():
            src, dst, sequence, timestamp, marker, payload = line.split("\t")
            legs[src, dst].append((int(sequence), int(timestamp), marker == "True", bytes.fromhex(payload)))

        uac, sbc, uas = "192.168.56.10", "192.168.56.20", str(args.uas)
        forwarded = []
        for source, target, digit in ((uac, uas, 5), (uas, uac, 9)):
            verify_event(legs[source, sbc], digit)
            print(f"PASS: source {source} emitted digit {digit} with 100 ms duration and three final reports")
            received = legs[sbc, target]
            if args.mode == "keep":
                verify_event(received, digit)
                print(f"PASS: destination {target} received digit {digit}")
            else:
                forwarded.append((target, len(received)))
        if legs[uac, uas] or legs[uas, uac]:
            raise ValueError("DTMF media bypassed the SBC")
        if any(count for _, count in forwarded):
            raise ValueError("disabled telephone-event was forwarded to " + ", ".join(
                f"{target} ({count} packets)" for target, count in forwarded if count))
        if args.mode == "probe-strip":
            print("PASS: no test events reached either destination")
    except (OSError, subprocess.CalledProcessError, ValueError) as error:
        parser.exit(1, f"FAIL: {error}\n")


if __name__ == "__main__":
    main()
