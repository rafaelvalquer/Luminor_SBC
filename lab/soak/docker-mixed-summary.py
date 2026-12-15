from collections import Counter
import csv
import json
from pathlib import Path
import subprocess
import sys

expected = int(sys.argv[1])
cases = {('bridge', 'uac'): (31000, 8), ('bridge', 'uas'): (32000, 8),
         ('transcode', 'uac'): (33000, 8), ('transcode', 'uas'): (34000, 18)}
summary = {}
for scenario, leg in cases:
    with Path(scenario, f'{leg}.csv').open() as source:
        row = list(csv.DictReader(source, delimiter=';'))[-1]
    data = {'completed': int(row['SuccessfulCall(C)']), 'failed': int(row['FailedCall(C)']),
            'retransmissions': int(row['Retransmissions(C)'])}
    assert data['completed'] == expected and data['failed'] == 0, (scenario, leg, data)
    summary.setdefault(scenario, {})[leg] = data

if Path('mixed.pcap').exists():
    command = ['tshark', '-n', '-r', 'mixed.pcap', '-Y',
               'ip.src == 192.168.56.20 && udp.dstport >= 31000 && udp.dstport <= 34999',
               '-T', 'fields', '-e', 'udp.dstport', '-e', 'udp.payload']
    counts = Counter()
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as tool:
        for line in tool.stdout:
            port, payload = line.strip().split('\t')
            if len(payload) >= 24 and int(payload[:2], 16) >> 6 == 2:
                counts[(int(port) // 1000 * 1000, int(payload[2:4], 16) & 0x7f)] += 1
        assert tool.wait() == 0
    for (scenario, leg), (port, payload) in cases.items():
        received = counts[(port, payload)]
        assert received >= 95 * expected, (scenario, leg, received, dict(counts))
        summary[scenario][leg]['matching_rtp'] = received
        summary[scenario][leg]['payload'] = payload
    summary['pcap_sha256'] = Path('mixed.pcap.sha256').read_text().split()[0]
Path('summary.json').write_text(json.dumps(summary, indent=2) + '\n')
print(json.dumps(summary))
