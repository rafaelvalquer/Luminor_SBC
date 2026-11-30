"""Write a text2pcap input with PCMA followed by one RFC 4733 event."""

import argparse
from pathlib import Path
import struct


def packet(index, timestamp, payload_type, payload, marker=False):
    header = struct.pack("!BBHII", 128, payload_type | (128 if marker else 0), index, timestamp, 0x51515151)
    return header + payload


def dump(index, data):
    milliseconds = index * 20
    print(f"{1700000000 + milliseconds // 1000}.{milliseconds % 1000:03d}000")
    for offset in range(0, len(data), 16):
        print(f"{offset:04x} {data[offset:offset + 16].hex(' ')}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("audio", type=Path)
    parser.add_argument("event", type=int, choices=range(10))
    parser.add_argument("--duration", type=int, choices=(100, 120, 240), default=100)
    parser.add_argument("--payload", type=int, choices=range(96, 128), default=101)
    parser.add_argument("--start-packet", type=int, default=0)
    args = parser.parse_args()
    if not 0 <= args.start_packet <= 65535 - 214:
        parser.error("--start-packet must leave space for the audio and event")
    data = args.audio.read_bytes()
    if len(data) != 32000:
        parser.error("expected four seconds of 8 kHz PCMA")
    for index in range(200):
        offset = index * 160
        dump(index, packet(args.start_packet + index, args.start_packet * 160 + offset,
                           8, data[offset:offset + 160]))
    samples = args.duration * 8
    for step, duration in enumerate([*range(160, samples, 160), samples, samples, samples]):
        volume = 10 if duration < samples else 0x80 | 10
        payload = struct.pack("!BBH", args.event, volume, duration)
        dump(200 + step, packet(args.start_packet + 200 + step, (args.start_packet + 200) * 160,
                                args.payload, payload, marker=step == 0))


if __name__ == "__main__":
    main()
