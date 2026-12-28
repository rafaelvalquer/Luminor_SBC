import argparse
import json
import os
from pathlib import Path
import runpy
import struct
import subprocess

parser = argparse.ArgumentParser(description="Verify the sampled PCMA and G.729 tones in mixed.pcap.")
parser.add_argument("--output", type=Path, default=Path("decoded-tones.json"),
                    help="write the report to this path instead of the capture directory")
args = parser.parse_args()

tone_fraction = runpy.run_path(str(Path(os.environ.get("SOAK_SIP_INPUT", "/sip-input")) /
                                  "check-pcma-tones.py"))["tone_fraction"]
expected = {31000: (8, 880), 32000: (8, 440), 33000: (8, 880), 34000: (18, 440)}
first_stream = {}
payloads = {port: bytearray() for port in expected}
command = ['tshark', '-n', '-r', 'mixed.pcap', '-Y',
           'ip.src == 192.168.56.20 && udp.dstport >= 31000 && udp.dstport <= 34999',
           '-T', 'fields', '-e', 'udp.dstport', '-e', 'udp.payload']
with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as tool:
    for line in tool.stdout:
        raw_port, raw = line.strip().split('\t')
        port = int(raw_port)
        group = port // 1000 * 1000
        packet = bytes.fromhex(raw)
        if len(packet) < 12 or packet[0] != 0x80 or packet[1] & 0x7f != expected[group][0]:
            continue
        stream = (port, packet[8:12])
        if first_stream.setdefault(group, stream) == stream:
            payloads[group].extend(packet[12:])
    assert tool.wait() == 0

result = {}
for group, (codec, frequency) in expected.items():
    format_args = ['-f', 'g729'] if codec == 18 else ['-f', 'alaw', '-ar', '8000', '-ac', '1']
    pcm = subprocess.run(['ffmpeg', '-v', 'error', *format_args,
                          '-i', 'pipe:0', '-ac', '1', '-ar', '8000', '-f', 's16le', 'pipe:1'],
                         input=payloads[group], capture_output=True, check=True).stdout
    samples = [value for (value,) in struct.iter_unpack('<h', pcm)]
    windows = [samples[i:i+1600] for i in range(0, len(samples) - 1599, 1600)]
    matching = 0
    for window in windows:
        mean = sum(window) / len(window)
        centered = [value - mean for value in window]
        energy = sum(value**2 for value in centered)
        if energy >= len(window) * 100**2 and tone_fraction(centered, frequency, energy) >= .8:
            matching += 1
    assert len(windows) >= 9 and matching >= .9 * len(windows), (group, frequency, matching, len(windows))
    result[group] = {'codec_payload': codec, 'frequency_hz': frequency, 'windows': len(windows), 'matched': matching}
args.output.write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
print(json.dumps(result))
