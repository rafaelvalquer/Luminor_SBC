"""Canário G.729 isolado para qualificar marcas do início RTP do SIPp 3.7.9."""

import argparse
import hashlib
import json
from pathlib import Path
import select
import signal
import subprocess as sp
import sys
import time
from contextlib import ExitStack

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sipp", type=Path)
parser.add_argument("probe", type=Path)
parser.add_argument("fixtures", type=Path, help="Pasta de insumos sintéticos uac.g729 e uas.g729.")
parser.add_argument("output", type=Path, help="Diretório novo. Use a trava exclusiva e unshare --net.")
args = parser.parse_args()
repo = Path(__file__).resolve().parents[3]
source = args.output.resolve()
helper = args.probe.resolve(strict=True)
sipp = args.sipp.resolve(strict=True)
fixture = args.fixtures.resolve(strict=True)
links = json.loads(sp.check_output(['ip', '-j', 'link', 'show']))
if [link['ifname'] for link in links] != ['lo'] or sp.check_output(['ip', 'route', 'show', 'default']).strip():
    parser.error('A execução exige namespace sem interfaces externas.')
source.mkdir(mode=0o700)

sys.path.insert(0, str(repo / 'benchmarks/capacity-cps10/generator'))
from scenarios import render_uac, render_uas
from rtp_analysis import _iter_pcap, _ipv4_udp

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def offset():
    intervals = []
    for _ in range(20):
        first = time.monotonic_ns()
        wall = time.time_ns()
        last = time.monotonic_ns()
        intervals.append((wall - last, wall - first))
    return min(intervals, key=lambda pair: pair[1] - pair[0])

assert digest(sipp) == 'd903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8'
sp.run(['ip','link','set','lo','up'], check=True)
for role in ('uac','uas'):
    xml = render_uac('G729') if role == 'uac' else render_uas('G729', 5000)
    (source / (role + '.xml')).write_text(xml)
    with (fixture / (role + '.g729')).open('rb') as fp:
        frames = fp.read(1000)
    if len(frames) != 1000:
        parser.error(f'Fixture {role} precisa conter 50 pacotes G.729 de 20 bytes.')
    (source / (role + '.g729')).write_bytes(frames)
pmu = Path('/sys/bus/event_source/devices/uprobe/type').read_text().strip()
capfile = source / 'call.pcap'
start_offset = offset()

def cleanup(proc):
    if proc.poll() is None:
        proc.kill()
        proc.wait(timeout=5)

def ready(stream, expected):
    if not select.select([stream], [], [], 5)[0] or expected not in stream.readline():
        raise RuntimeError('prontidão ausente: ' + expected)

with ExitStack() as stack:
    def launch(argv, name, **kwargs):
        if 'stdout' not in kwargs:
            kwargs['stdout'] = stack.enter_context((source / (name + '.out')).open('wb'))
        if 'stderr' not in kwargs:
            kwargs['stderr'] = stack.enter_context((source / (name + '.err')).open('wb'))
        process = sp.Popen(list(map(str,argv)), cwd=source, text=True, **kwargs)
        stack.callback(cleanup, process)
        return process

    cap = launch(['tcpdump','-Z','root','-ni','lo','--immediate-mode','-U','-w',capfile,'udp'],
                 'tcpdump', stderr=sp.PIPE)
    ready(cap.stderr, 'listening on lo')
    uas = launch([sipp,'-sf','uas.xml','-i','127.0.0.3','-p','15060','-mi','127.0.0.3',
                  '-min_rtp_port','24000','-max_rtp_port','24047','-m','1','-timeout','10s','-nostdin'],'uas')
    for _ in range(40):
        if uas.poll() is not None:
            raise RuntimeError('UAS encerrou antes da chamada')
        sockets = Path(f'/proc/{uas.pid}/net/udp').read_text()
        if '0300007F:3AD4' in sockets:
            break
        time.sleep(0.05)
    else:
        raise RuntimeError('UAS sem socket de escuta')
    probe = launch([helper,uas.pid,pmu,sipp,'72cc0'],'probe',stdin=sp.PIPE,stdout=sp.PIPE)
    ready(probe.stdout,'ready')
    uac = launch([sipp,'127.0.0.3:15060','-sf','uac.xml','-i','127.0.0.2','-p','15060','-mi','127.0.0.2',
                  '-min_rtp_port','24100','-max_rtp_port','24147','-m','1','-d','1160','-timeout','10s','-nostdin'],'uac')
    assert uac.wait(timeout=12) == uas.wait(timeout=12) == 0
    output,_ = probe.communicate(input='',timeout=4)
    assert probe.returncode == 0
    (source/'probe.tsv').write_text(output)
    pid, tid, action = map(int, output.strip().split('\t'))
    assert pid == tid == uas.pid
    cap.send_signal(signal.SIGINT)
    capture_log = cap.communicate(timeout=4)[1]
    assert cap.returncode == 0 and '0 packets dropped by kernel' in capture_log
    (source/'tcpdump.stats').write_text(capture_log)
end_offset=offset()
midpoint = (max(start_offset[0],end_offset[0]) + min(start_offset[1],end_offset[1])) // 2
offset_range = max(start_offset[1],end_offset[1]) - min(start_offset[0],end_offset[0])
assert offset_range < 50_000
ack,bye,rtp = [],[],{'127.0.0.2': [], '127.0.0.3': []}
for at, frame, link in _iter_pcap(capfile,strict_records=True):
    udp = _ipv4_udp(frame,link)
    if not udp: continue
    src,dst,sport,dport,data,_ = udp
    ts = round(at*1e9) - midpoint
    if data.startswith(b'ACK ') and dst == '127.0.0.3': ack.append(ts)
    if data.startswith(b'BYE ') and dst == '127.0.0.3': bye.append(ts)
    if len(data) == 32 and data[0] == 0x80 and data[1] & 0x7f == 18:
        rtp[src].append(ts)
assert len(ack) == len(bye) == 1 and all(len(v) == 50 for v in rtp.values())
reverse = rtp['127.0.0.3']
assert ack[0] < action < reverse[0] < reverse[-1] < bye[0]
report = dict(ack_to_play_ms=(action-ack[0])/1e6, play_to_first_rtp_ms=(reverse[0]-action)/1e6,
              ack_to_first_rtp_ms=(reverse[0]-ack[0])/1e6,last_reverse_rtp_to_bye_ms=(bye[0]-reverse[-1])/1e6,
              monotonic_wall_calibration_span_ns=offset_range,packets_per_direction=50,probe_samples=1,
              pcap_sha256=digest(capfile),probe_sha256=digest(helper))
(source/'canary-result.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps(report))
