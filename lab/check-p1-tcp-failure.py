#!/usr/bin/env python3
"""Verify setup after TCP connection failure in the P5 fixture."""

import argparse
import json
from pathlib import Path
from runpy import run_path
import subprocess


PRIMARY = "192.168.56.30"
SIP_PORT = "5060"
ORACLE = run_path(str(Path(__file__).with_name("check-p5-setup-confirm-race.py")))
CALLER, SBC, ALTERNATE = (ORACLE[key] for key in ("CALLER", "SBC", "ALTERNATE"))


def primary_packets(path, port):
    output = subprocess.check_output([
        "tshark", "-n", "-r", path, "-Y", f"tcp.port == {port} && ip.addr == {PRIMARY}",
        "-T", "fields", "-e", "frame.number", "-e", "ip.src", "-e", "ip.dst",
        "-e", "tcp.srcport", "-e", "tcp.dstport", "-e", "tcp.flags", "-e", "tcp.stream",
    ], text=True)
    return [row.split("\t") for row in output.splitlines()]


def refused_handshake(path, port=SIP_PORT):
    packets = primary_packets(path, port)
    opens = {(src_port, stream): int(frame) for frame, src, dst, src_port, dst_port, flags, stream in packets
             if (src, dst, dst_port) == (SBC, PRIMARY, port) and int(flags, 16) == 0x02}
    resets = {int(frame) for frame, src, dst, src_port, dst_port, flags, stream in packets
              if (src, dst, src_port) == (PRIMARY, SBC, port)
              and int(flags, 16) == 0x14 and opens.get((dst_port, stream), int(frame)) < int(frame)}
    assert opens and resets, "missing SYN/RST on the configured primary"
    assert all(int(flags, 16) != 0x12 for _, _, _, _, _, flags, _ in packets), "primary accepted TCP"
    return min(resets)


def closed_invite(path, packets, port=SIP_PORT):
    invite, = (p for p in packets if (p["src"], p["dst"], p["method"]) == (SBC, PRIMARY, "INVITE"))
    assert all(p["src"] != PRIMARY for p in packets), "the primary sent a SIP response"
    invite_frame = int(invite["frame"])
    transport = primary_packets(path, port)
    stream, = (record[-1] for record in transport if int(record[0]) == invite_frame)
    syn_ack = [int(frame) for frame, src, dst, src_port, _, flags, conn in transport
               if (src, dst, src_port, conn) == (PRIMARY, SBC, port, stream) and int(flags, 16) == 0x12]
    closed = [int(frame) for frame, src, dst, src_port, _, flags, conn in transport
              if (src, dst, src_port, conn) == (PRIMARY, SBC, port, stream) and int(flags, 16) & 0x01]
    assert syn_ack and closed and min(syn_ack) < invite_frame < min(closed), "expected FIN after INVITE"
    return min(closed)


def primary_tls_close(path, local_fin):
    transport = primary_packets(path, "5061")
    accepted = [(int(frame), stream) for frame, src, dst, sport, _, flags, stream in transport
                if (src, dst, sport) == (PRIMARY, SBC, "5061") and int(flags, 16) == 0x12]
    assert len(accepted) == 1, accepted
    (opened, stream), = accepted
    assert opened < local_fin, accepted
    closed = [int(frame) for frame, src, dst, sport, _, flags, conn in transport
              if (src, dst, sport, conn) == (PRIMARY, SBC, "5061", stream) and int(flags, 16) & 1]
    assert closed and local_fin < min(closed), "expected TLS connection FIN after endpoint FIN"
    return min(closed), stream


def check_tls_handshakes(path, retry, failed_at, *, primary_stream=None):
    output = subprocess.check_output([
        "tshark", "-n", "-r", path, "-Y",
        f"tcp.port == 5061 && (tls.handshake.type == 1 || (ip.dst == {ALTERNATE} && tcp.flags == 2))",
        "-T", "fields", "-e", "frame.number", "-e", "ip.src", "-e", "ip.dst",
        "-e", "tcp.flags", "-e", "tcp.stream",
    ], text=True)
    records = [line.split("\t") for line in output.splitlines()]
    hello = [(int(frame), src, dst, stream) for frame, src, dst, flags, stream in records
             if int(flags, 16) != 2]
    alternate_opens = [(int(frame), src, stream) for frame, src, _, flags, stream in records
                       if int(flags, 16) == 2]
    expected = [(CALLER, SBC)]
    if primary_stream is not None:
        expected.append((SBC, PRIMARY))
    if retry:
        expected.append((SBC, ALTERNATE))
    assert [(src, dst) for _, src, dst, _ in hello] == expected, hello
    assert hello[0][0] < failed_at, hello
    if primary_stream is not None:
        assert hello[1][3] == primary_stream and hello[0][0] < hello[1][0] < failed_at, hello
    if retry:
        opened, = alternate_opens
        assert opened[1:] == (SBC, hello[-1][3]) and failed_at < opened[0] < hello[-1][0], opened
    else:
        assert not alternate_opens, "unexpected connection to alternate"
    return [frame for frame, _, _, _ in hello]


def check_capture(path, retry, *, closed=False, tls=False):
    primary_stream = None
    packets = ORACLE["load_capture"](path, sip_tcp_ports=(5070, 5071) if tls else ())
    if closed:
        failed_at = closed_invite(path, packets, "5071" if tls else SIP_PORT)
        failure = {"primary_fin": failed_at}
        if tls:
            failed_at, primary_stream = primary_tls_close(path, failed_at)
            failure["primary_tls_fin"] = failed_at
    else:
        failed_at = refused_handshake(path, "5061" if tls else SIP_PORT)
        failure = {"primary_rst": failed_at}
        assert all(PRIMARY not in (p["src"], p["dst"]) for p in packets), "SIP reached the refusing primary"
    if tls:
        failure["tls_client_hello"] = check_tls_handshakes(path, retry, failed_at, primary_stream=primary_stream)
    if retry:
        verification = ORACLE["check_capture"](packets, "preserved")
        assert verification["passed"], verification
        alternate = [p for p in packets if (p["src"], p["dst"], p["method"]) == (SBC, ALTERNATE, "INVITE")]
        assert len(alternate) == 1 and failed_at < int(alternate[0]["frame"]), "expected one INVITE after failure"
        return {**failure, "alternate_invite": int(alternate[0]["frame"]), **verification}

    assert all(ALTERNATE not in (p["src"], p["dst"]) for p in packets), "unexpected alternate SIP attempt"
    incoming = [p for p in packets if (p["src"], p["dst"]) == (CALLER, SBC)]
    outgoing = [p for p in packets if (p["src"], p["dst"]) == (SBC, CALLER)]
    invite, = (p for p in incoming if p["method"] == "INVITE")
    final, = (p for p in outgoing if p["cseq_method"] == "INVITE" and p["status"].isdigit() and int(p["status"]) >= 200)
    ack, = (p for p in incoming if p["method"] == "ACK")
    identity = ORACLE["invite_identity"]
    assert final["status"] == "408" and identity(invite) == identity(final) == identity(ack)
    assert failed_at < int(final["frame"]) < int(ack["frame"])
    assert final["to"] and final["to"] == ack["to"]
    return {"passed": True, **failure, "ingress_408": int(final["frame"]), "ingress_ack": int(ack["frame"])}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture")
    parser.add_argument("--retry", action="store_true")
    parser.add_argument("--closed", action="store_true", help="expect primary FIN after accepting an INVITE")
    parser.add_argument("--tls", action="store_true", help="check the TLS fixture and its local SIP socket pairs")
    args = parser.parse_args()
    print(json.dumps(check_capture(args.capture, args.retry, closed=args.closed, tls=args.tls), indent=2))


if __name__ == "__main__":
    main()
