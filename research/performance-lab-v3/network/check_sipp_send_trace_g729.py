"""Qualify the passive send trace on two real G.729 calls in private loopback."""

from argparse import ArgumentParser
from contextlib import ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import time

from sipp_send_trace import endpoint, record


SIPP_SHA = "ef2e158727f8b197a24c2bde93a9bfd333bddab8876a9d11538ef28f0a8ef4a5"
DURATION = 8
FRAMES = DURATION * 50


def observe_ports(pid):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        ports = set()
        for line in Path(f"/proc/{pid}/net/udp").read_text().splitlines()[1:]:
            _, local, remote, *_ = line.split()
            address, port = endpoint(local)
            if address == "127.0.0.2" and 16000 <= port <= 16019 and port % 2 == 0 and endpoint(remote)[1]:
                ports.add(port)
        if len(ports) == 2:
            return sorted(ports)
        time.sleep(0.02)
    raise ValueError("dois sockets RTP ativos do UAC não foram confirmados")


def check_wire(trace, pcap, iter_pcap, ipv4_udp, worker_tasks):
    anchors = trace["anchors"]
    offsets = [row["wall_ns"] - (row["mono_start_ns"] + row["mono_end_ns"]) // 2 for row in anchors]
    if abs(offsets[0] - offsets[-1]) > 100_000:
        raise ValueError("relógio civil variou mais de 100 µs durante o recorte")
    if any(row["mono_end_ns"] - row["mono_start_ns"] > 100_000 for row in anchors):
        raise ValueError("precisão insuficiente dos pares monotônico/civil")
    offset = sum(offsets) // len(offsets)
    expected = {int(fd): (tuple(row["source"]), tuple(row["destination"])) for fd, row in trace["sockets"].items()}
    wire = {key: [] for key in expected.values()}
    for epoch, frame, link in iter_pcap(pcap, strict_records=True):
        udp = ipv4_udp(frame, link)
        if udp is None:
            continue
        src, dst, sport, dport, payload, _ = udp
        key = ((src, sport), (dst, dport))
        if key in wire and len(payload) == 32 and payload[0] >> 6 == 2 and payload[1] & 127 == 18:
            wire[key].append(round(epoch * 1_000_000_000) - offset)
    if any(len(stamps) != FRAMES for stamps in wire.values()):
        raise ValueError("a captura das duas tuplas G.729 precisa conter todos os quadros")
    sent = {fd: [] for fd in expected}
    for entry in trace["events"]:
        if entry["result"] != 32 or entry["bytes_requested"] != 32:
            raise ValueError("sendto selecionado difere do RTP G.729 esperado")
        sent[entry["fd"]].append(entry)
    worst_ns = 0
    tids = set()
    for fd, rows in sent.items():
        on_wire = wire[expected[fd]]
        if len(rows) < 15:
            raise ValueError("fluxo com poucos eventos de envio para auditar")
        if len({entry["tid"] for entry in rows}) != 1:
            raise ValueError("o mesmo socket mudou de TID no recorte")
        tids.add(rows[0]["tid"])
        # Match one distinct observed packet per syscall. The interval is wider
        # than anchor skew, yet shorter than the 20 ms media packetization.
        indexes = set()
        for entry in rows:
            stamp = entry["enter_mono_ns"]
            matches = [(i, abs(at - stamp)) for i, at in enumerate(on_wire) if abs(at - stamp) <= 2_000_000]
            if len(matches) != 1 or matches[0][0] in indexes:
                raise ValueError("envio sem correspondência unívoca no PCAP")
            index, delta = matches[0]
            indexes.add(index)
            worst_ns = max(worst_ns, delta)
    if len(tids) != (2 if worker_tasks == 1 else 1):
        raise ValueError("o número de TIDs observados não confere com o cenário")
    return {"flows": len(sent), "sender_tids": len(tids), "sends_matched": sum(map(len, sent.values())),
            "maximum_send_to_capture_delta_ns": worst_ns, "anchor_offset_delta_ns": abs(offsets[0] - offsets[-1])}


def main():
    parser = ArgumentParser(description=__doc__)
    for name in ("generator", "sipp", "fixture", "out", "helper"):
        parser.add_argument(name, type=Path)
    parser.add_argument("--worker-tasks", type=int, choices=(1, 50), required=True)
    parser.add_argument("--previous-netns", type=int, required=True)
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == args.previous_netns or {n for _, n in socket.if_nameindex()} != {"lo"}:
        raise ValueError("use um namespace novo com somente loopback")
    if any(subprocess.check_output(["ip", fam, "route", "show", "table", "all", "default"]) for fam in ("-4", "-6")):
        raise ValueError("o namespace do canário tem rota padrão")
    if sha256(args.sipp.read_bytes()).hexdigest() != SIPP_SHA:
        raise ValueError("hash SIPp incompatível com a rodada c1720")
    sys.path.insert(0, str(args.generator))
    from qualify_sipp_worker_pacing import capture_evidence, start, stop
    from rtp_analysis import _iter_pcap, _ipv4_udp
    from scenarios import write_scenarios
    from sipp_receive_stats import receive_evidence
    from smoke_sipp_receive import ready

    args.out.mkdir(mode=0o700)
    write_scenarios(args.out, "passthrough_g729", DURATION, ["5511990000000"], receive_stats=True)
    fixture_hashes = {}
    for role in ("uac", "uas"):
        name = f"{role}.g729"
        data = (args.fixture / name).read_bytes()
        if len(data) < FRAMES * 20:
            raise ValueError("fixture G.729 não contém os quadros necessários")
        fixture_hashes[name] = sha256(data).hexdigest()
        (args.out / name).write_bytes(data[:FRAMES * 20])
    def command(role):
        client = role == "uac"
        ip = "127.0.0.2" if client else "127.0.0.3"
        base = 16000 if client else 17800
        return [str(args.sipp), *(["127.0.0.3:5060"] if client else []),
                "-sf", str(args.out / f"{role}_0.xml"), "-i", ip, "-mi", ip, "-p", "5060",
                "-min_rtp_port", str(base), "-max_rtp_port", str(base + 19),
                "-rtp_threadtasks", str(args.worker_tasks), "-m", "2", "-l", "2", "-timeout", "20s",
                "-nostdin", "-trace_logs", "-log_file", str(args.out / f"{role}_0_rtp_rx.log"),
                *(["-r", "1", "-rp", "1000", "-d", str(DURATION * 1000 + 100)] if client else [])]

    with ExitStack() as stack:
        capture = start(stack, ["tcpdump", "-n", "-i", "lo", "-Q", "in", "--immediate-mode", "-U", "-s", "96",
                                "-c", "2400", "-w", str(args.out / "rtp.pcap"),
                                "udp and udp[8] & 0xc0 = 0x80 and udp[9] & 0x7f = 18"],
                        args.out / "rtp.log", args.out, capture=True)
        ready(capture, args.out / "rtp.log")
        uas = start(stack, command("uas"), args.out / "uas.log", args.out)
        time.sleep(0.3)
        uac = start(stack, command("uac"), args.out / "uac.log", args.out)
        ports = observe_ports(uac.pid)
        trace_path = args.out / "send-trace.json"
        with record(Path("/sys/kernel/tracing"), uac.pid, ports, trace_path, args.helper):
            time.sleep(0.6)
        if uac.wait(timeout=18) != 0 or uas.wait(timeout=18) != 0:
            raise ValueError("os processos SIPp não encerraram com sucesso")
        time.sleep(0.1)
        stop(capture, signal.SIGINT)
        proof = capture_evidence(args.out, "rtp", 2400, capture)
    reception = receive_evidence(args.out, {"uac_0": 2, "uas_0": 2}, payload_type=18, expected_packets=FRAMES)
    if proof["status"] != "PASS" or reception["status"] != "PASS":
        raise ValueError("a captura ou a recepção SIPp reprovou")
    trace = json.loads(trace_path.read_bytes())
    comparison = check_wire(trace, args.out / "rtp.pcap", _iter_pcap, _ipv4_udp, args.worker_tasks)
    summary = {"status": "PASS_DIAGNOSTIC_ONLY", "capacity_eligible": False, "calls": 2,
               "call_duration_s": DURATION, "frames_per_direction_per_call": FRAMES,
               "sipp_sha256": SIPP_SHA, "worker_tasks": args.worker_tasks, "fixture_sha256": fixture_hashes,
               "capture_sha256": sha256((args.out / "rtp.pcap").read_bytes()).hexdigest(),
               "trace_sha256": sha256(trace_path.read_bytes()).hexdigest(), **comparison}
    report = json.dumps(summary, indent=2) + "\n"
    (args.out / "summary.json").write_text(report)
    print(report)


if __name__ == "__main__":
    main()
