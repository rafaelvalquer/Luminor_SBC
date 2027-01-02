"""Exercise the recut audit using synthetic RTP, with no network traffic."""

import gzip, hashlib, ipaddress, json, struct, sys
from pathlib import Path

src, out = map(Path, sys.argv[1:3])
sys.path.insert(0, str(src))
from audit_g729_late_send import run

root = out / "fixture"
for folder in ("wire", "bridge"):
    (root / folder).mkdir(parents=True)
def put(rel, val):
    blob = json.dumps(val, sort_keys=True).encode()
    (root / rel).write_bytes(blob)
    return hashlib.sha256(blob).hexdigest()

wall_zero = 1_700_000_000_000_000_000
target = 588_900_000_000
stop = target + 950_000_000
trace = {
    "clock": "mono", "tracing_on_ns": target, "tracing_off_ns": stop,
    "anchors": [dict(mono_start_ns=t-100, mono_end_ns=t+100, wall_ns=t+wall_zero)
                for t in (target-5_000, stop+5_000)],
    "local_to_host_tid": {"7":701, "8":702},
    "overruns": {"cpu0":{"overrun":0,"commit_overrun":0,"dropped_events":0}},
    "sockets": {}, "events": [],
}
sessions, frames = [], []
def packet(src, dst, seq, ssrc, stamp):
    ip = struct.pack("!BBHHHBBH4s4s", 0x45,0,60,0,0,64,17,0,
                     ipaddress.IPv4Address(src[0]).packed,ipaddress.IPv4Address(dst[0]).packed)
    udp = struct.pack("!HHHH",src[1],dst[1],40,0)
    payload = struct.pack("!BBHII",0x80,18,seq,seq*160,ssrc)+bytes(20)
    frames.append((stamp,b"\x00"*12+b"\x08\x00"+ip+udp+payload))
for index in range(64):
    fd = index+5
    caller, answer = ["127.0.0.2", 16000+index*2], ["127.0.0.9", 20000+index*2]
    offer, callee = ["127.0.0.9", 22000+index*2], ["127.0.0.3", 18000+index*2]
    sessions.append({"ng_port":22253,"caller":caller,"answer":answer,"offer":offer,"callee":callee,
                     "offered":1_700_000_500,"answered":1_700_000_500,"closed":1_700_000_599,
                     "deleted":1_700_000_599,"first_bye":1_700_000_599,"delete_request":1_700_000_599})
    trace["sockets"][str(fd)] = {"source":caller,"destination":answer}
    for seq, delta in enumerate(range(10_000_000,930_000_000,20_000_000)):
        enter = target+delta
        trace["events"].append(dict(tid=701 if index<32 else 702, fd=fd,
                                    enter_mono_ns=enter,exit_mono_ns=enter+20_000,bytes_requested=32,result=32))
        packet(caller,answer,seq,index+1,wall_zero+enter+10_000)
        packet(offer,callee,seq,index+1,wall_zero+enter+100_000)
pcap = bytearray(struct.pack("<IHHIIII",0xa1b2c3d4,2,4,0,0,96,1))
for at, frame in sorted(frames):
    sec, nano = divmod(at,1_000_000_000)
    pcap.extend(struct.pack("<IIII",sec,nano//1000,len(frame),len(frame)))
    pcap.extend(frame)
archive = gzip.compress(pcap,mtime=0)
(root/"wire/rtp-headers.pcap.gz").write_bytes(archive)
pcap_sha = hashlib.sha256(archive).hexdigest()
put("wire/recorder.json",{"capture_complete":True,"tcpdump_exit_code":0})
(root/"wire/rtp-headers.log").write_text(f"{len(frames)} packets captured\n0 packets dropped by kernel\n")
plan_sha = put("bridge/g729-late-sipp-plan.json", {"selected_ports":[16000+2*i for i in range(64)],
                                                   "window_start_monotonic_ns":target})
def record_trace():
    trace_sha=put("bridge/g729-late-sipp-send.json",trace)
    put("bridge/result.json",{"capacity_eligible":False,"window":{"start_epoch":1_700_000_000},
        "g729_late_sipp_send":{"status":"RECORDED_PENDING_REPLAY","trace_sha256":trace_sha,"plan_sha256":plan_sha},
        "p4":{"wire":{"media_sessions":sessions}}})
record_trace()
a=run(root,out/"scanner",pcap_sha,out)
assert a["status"]=="DIAGNOSTIC_ONLY" and len(a["flows"])==64
assert all(row["successful_sends_in_core"]==46 and row["max_relay_latency_ns"]==90000
           and row["matched_ingress_without_egress_in_slice"]==0 for row in a["flows"])
trace["events"].pop(3)
record_trace()
b=run(root,out/"scanner",pcap_sha,out)
assert b["status"]=="INDETERMINATE_SEND_TRACE_COVERAGE"
assert b["flows"][0]["captured_ingress_without_traced_send"]==1
try:
    run(root,out/"scanner","0"*64,out)
except Exception as e:
    import subprocess
    assert isinstance(e,subprocess.CalledProcessError)
else:
    raise AssertionError("hash divergente aceito")
trace["anchors"][-1]["wall_ns"]+=100001
record_trace()
try:
    run(root,out/"scanner",pcap_sha,out)
except ValueError as e:
    assert "100 µs" in str(e)
else:
    raise AssertionError("descontinuidade do relógio aceita")
print(json.dumps(dict(flows=len(a["flows"]),capture_records=a["records_verified"],
                      matched_per_flow=46,relay_delta_ns=90000,
                      incomplete_trace="INDETERMINATE",wrong_hash="REJECTED",clock_step="REJECTED")))
