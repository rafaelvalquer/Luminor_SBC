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


def primary_packets(path):
    output = subprocess.check_output([
        "tshark", "-n", "-r", path, "-Y", f"tcp.port == {SIP_PORT} && ip.addr == {PRIMARY}",
        "-T", "fields", "-e", "frame.number", "-e", "ip.src", "-e", "ip.dst",
        "-e", "tcp.srcport", "-e", "tcp.dstport", "-e", "tcp.flags", "-e", "tcp.stream",
    ], text=True)
    return [row.split("\t") for row in output.splitlines()]


def refused_handshake(path):
    packets = primary_packets(path)
    opens = {(src_port, stream): int(frame) for frame, src, dst, src_port, dst_port, flags, stream in packets
             if (src, dst, dst_port) == (SBC, PRIMARY, SIP_PORT) and int(flags, 16) == 0x02}
    resets = {int(frame) for frame, src, dst, src_port, dst_port, flags, stream in packets
              if (src, dst, src_port) == (PRIMARY, SBC, SIP_PORT)
              and int(flags, 16) == 0x14 and opens.get((dst_port, stream), int(frame)) < int(frame)}
    assert opens and resets, "missing SYN/RST on the configured primary"
    assert all(int(flags, 16) != 0x12 for _, _, _, _, _, flags, _ in packets), "primary accepted TCP"
    return min(resets)


def closed_invite(path, packets):
    invite, = (p for p in packets if (p["src"], p["dst"], p["method"]) == (SBC, PRIMARY, "INVITE"))
    assert all(p["src"] != PRIMARY for p in packets), "the primary sent a SIP response"
    invite_frame = int(invite["frame"])
    transport = primary_packets(path)
    stream, = (record[-1] for record in transport if int(record[0]) == invite_frame)
    syn_ack = [int(frame) for frame, src, dst, src_port, _, flags, conn in transport
               if (src, dst, src_port, conn) == (PRIMARY, SBC, SIP_PORT, stream) and int(flags, 16) == 0x12]
    closed = [int(frame) for frame, src, dst, src_port, _, flags, conn in transport
              if (src, dst, src_port, conn) == (PRIMARY, SBC, SIP_PORT, stream) and int(flags, 16) & 0x01]
    assert syn_ack and closed and min(syn_ack) < invite_frame < min(closed), "expected FIN after INVITE"
    return min(closed)


def check_capture(path, retry, *, closed=False):
    packets = ORACLE["load_capture"](path)
    if closed:
        failed_at = closed_invite(path, packets)
        failure = {"primary_fin": failed_at}
    else:
        failed_at = refused_handshake(path)
        failure = {"primary_rst": failed_at}
        assert all(PRIMARY not in (p["src"], p["dst"]) for p in packets), "SIP reached the refusing primary"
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
    args = parser.parse_args()
    print(json.dumps(check_capture(args.capture, args.retry, closed=args.closed), indent=2))


if __name__ == "__main__":
    main()
