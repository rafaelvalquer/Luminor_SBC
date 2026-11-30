"""Extract a single inbound PCMA stream from a P0 endpoint capture."""

import argparse
import struct
import subprocess
import wave
from ipaddress import IPv4Address


def decode_alaw(value):
    value ^= 0x55
    segment = (value >> 4) & 7
    magnitude = (value & 15) << 4
    if segment == 0:
        magnitude += 8
    else:
        magnitude = (magnitude + 264) << (segment - 1)
    return magnitude if value & 0x80 else -magnitude


ALAW = tuple(map(decode_alaw, range(256)))


def reconstruct(rows):
    packets = {}
    stream = None
    start = None
    duplicates = 0
    for row in rows:
        ssrc, timestamp, payload = row.split("\t")
        offset = int(timestamp)
        if not 0 <= offset < 2**32:
            raise ValueError("invalid RTP timestamp")
        if stream is None:
            stream, start = ssrc, offset
        if ssrc != stream:
            raise ValueError("capture contains multiple RTP streams")
        offset = (offset - start + 2**31) % 2**32 - 2**31
        data = bytes.fromhex(payload.replace(":", ""))
        if not data:
            raise ValueError("missing PCMA payload")
        if offset in packets:
            if packets[offset] != data:
                raise ValueError("conflicting payloads at the same RTP timestamp")
            duplicates += 1
            continue
        packets[offset] = data
    if not packets:
        raise ValueError("no inbound PCMA packets found")
    cursor = min(packets)
    if max(packets) + len(packets[max(packets)]) - cursor > 8_000 * 10:
        raise ValueError("RTP span exceeds the ten-second limit for the P0 scenario")
    samples = []
    missing = 0
    for offset, data in sorted(packets.items()):
        gap = offset - cursor
        if gap < 0:
            raise ValueError("overlapping RTP payloads")
        samples.extend([0] * gap)
        missing += gap
        samples.extend(ALAW[byte] for byte in data)
        cursor = offset + len(data)
    return samples, len(packets), duplicates, missing


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("wav")
    parser.add_argument("--sbc", type=IPv4Address, default="192.168.56.20")
    parser.add_argument("--endpoint", type=IPv4Address, required=True)
    parser.add_argument("--port", type=int, metavar="UDP_PORT", required=True)
    frame = parser.add_mutually_exclusive_group()
    frame.add_argument("--through-frame", type=int)
    frame.add_argument("--after-frame", type=int)
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")
    display_filter = (f"ip.src == {args.sbc} && ip.dst == {args.endpoint}"
                      f" && udp.dstport == {args.port} && rtp.p_type == 8")
    if args.through_frame is not None:
        display_filter += f" && frame.number <= {args.through_frame}"
    if args.after_frame is not None:
        display_filter += f" && frame.number > {args.after_frame}"
    try:
        rows = subprocess.check_output(
            ["tshark", "-n", "-r", args.capture, "-d", f"udp.port=={args.port},rtp",
             "-Y", display_filter, "-T", "fields", "-E", "occurrence=f",
             "-e", "rtp.ssrc", "-e", "rtp.timestamp", "-e", "rtp.payload"],
            text=True,
        ).splitlines()
        samples, count, duplicates, missing = reconstruct(rows)
        with wave.open(args.wav, "wb") as output:
            output.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            output.writeframes(struct.pack(f"<{len(samples)}h", *samples))
    except (OSError, subprocess.CalledProcessError, ValueError, wave.Error) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    print(f"{args.wav}: {count} packets, {duplicates} duplicates, {missing} missing samples")


if __name__ == "__main__":
    main()
