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
    args = parser.parse_args()
    data = args.audio.read_bytes()
    if len(data) != 32000:
        parser.error("expected four seconds of 8 kHz PCMA")
    for index in range(200):
        offset = index * 160
        dump(index, packet(index, offset, 8, data[offset:offset + 160]))
    for step, duration in enumerate((160, 320, 480, 640, 800, 800, 800)):
        volume = 10 if step < 4 else 0x80 | 10
        payload = struct.pack("!BBH", args.event, volume, duration)
        dump(200 + step, packet(200 + step, 32000, 101, payload, marker=step == 0))


if __name__ == "__main__":
    main()
