"""Locate absent media in the mixed SIPp lab from SIP/SDP and UDP."""

import argparse
from collections import Counter, defaultdict
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import subprocess


SBC = "192.168.57.20"
ENDPOINTS = {"192.168.57.10", "192.168.57.11", "192.168.57.30", "192.168.57.31"}


def capture_fields(path, display, fields, occurrence="f"):
    command = ["tshark", "-n", "-r", str(path), "-Y", display, "-T", "fields", "-E", f"occurrence={occurrence}"]
    command.extend(part for field in fields for part in ("-e", field))
    with subprocess.Popen(command, stdout=subprocess.PIPE, text=True) as tool:
        for line in tool.stdout:
            yield line.rstrip("\n").split("\t")
        if tool.wait():
            raise RuntimeError(f"tshark failed while extracting {display}")


def inspect(path, socket_samples=()):
    offers = {}
    relays = {}
    controls = {}
    for frame, seconds, epoch, source, method, status, cseq, call, port in capture_fields(
            path, "sip", ("frame.number", "frame.time_relative", "frame.time_epoch", "ip.src", "sip.Method",
                          "sip.Status-Code", "sip.CSeq.method", "sip.Call-ID", "sdp.media.port")):
        if not call:
            continue
        if source in ENDPOINTS and port and (method == "INVITE" or (status == "200" and cseq == "INVITE")):
            offers.setdefault((source, int(port), call), (int(frame), float(seconds), epoch))
        if source == SBC and port and (method == "INVITE" or (status == "200" and cseq == "INVITE")):
            relays.setdefault(call, int(port))
        if method == "ACK" or method == "BYE" or (status == "200" and cseq == "BYE"):
            role = method if method else "BYE-200"
            control = controls.setdefault(call, {})
            control.setdefault(role, int(frame))
            control.setdefault(role.lower() + "_epoch", epoch)

    sent, received = Counter(), Counter()
    relay_packets = defaultdict(list)
    for frame, source, source_port, target, target_port, payload in capture_fields(
            path, "udp && !sip && !icmp", ("frame.number", "ip.src", "udp.srcport", "ip.dst", "udp.dstport", "udp.payload")):
        if len(payload) <= 24 or payload[:2] != "80" or int(payload[2:4], 16) & 0x7f not in (8, 18):
            continue
        if target == SBC and source in ENDPOINTS:
            sent[source, int(source_port)] += 1
            relay_packets[source, int(target_port)].append((int(frame), int(source_port)))
        if source == SBC and target in ENDPOINTS:
            received[target, int(target_port)] += 1

    offered_ports = Counter((address, port) for address, port, _ in offers)
    unreachable = defaultdict(list)
    icmp_count = 0
    for frame, epoch, ips, destinations, code, source_port, target_port in capture_fields(
            path, "icmp.type == 3", ("frame.number", "frame.time_epoch", "ip.src", "ip.dst",
                                    "icmp.code", "udp.srcport", "udp.dstport"), occurrence="a"):
        icmp_count += 1
        ip, _, quoted_source = ips.partition(",")
        if (ip in ENDPOINTS and quoted_source == SBC and destinations == f"{SBC},{ip}"
                and code == "3" and source_port and target_port):
            unreachable[ip, int(target_port)].append({"frame": int(frame), "epoch": epoch,
                                                       "quoted_source_port": int(source_port)})
    gaps = []
    complete = {}
    for (address, port, call), (frame, seconds, epoch) in offers.items():
        if offered_ports[address, port] != 1:
            raise RuntimeError(f"RTP port reused in the capture: {address}:{port}")
        outbound, inbound = sent[address, port], received[address, port]
        dialog = controls.get(call, {})
        relay = relays.get(call)
        flow = {"endpoint": address, "port": port, "call_id": call, "sdp_frame": frame,
                "sdp_offset_seconds": seconds, "sdp_epoch": epoch, "sent_rtp": outbound,
                "received_rtp": inbound, "relay_port": relay, **dialog}
        if outbound == 0 or inbound == 0:
            sources = Counter()
            if relay is not None and "BYE-200" in dialog:
                sources = Counter(source for observed, source in relay_packets[address, relay]
                                  if frame <= observed <= dialog["BYE-200"])
            gap = {**flow, "rtp_source_ports_to_relay": dict(sources)}
            related = [error for error in unreachable[address, port]
                       if frame <= error["frame"] <= dialog.get("BYE-200", frame)
                       and error["quoted_source_port"] == relay]
            gap["icmp_port_unreachable"] = related
            during_call = [error for error in related
                           if "ACK" in dialog and "BYE" in dialog and dialog["ACK"] <= error["frame"] < dialog["BYE"]]
            gap["icmp_during_dialog"] = len(during_call)
            if socket_samples and during_call:
                begin_ns = int(Decimal(during_call[0]["epoch"]) * 1_000_000_000)
                end_ns = int(Decimal(during_call[-1]["epoch"]) * 1_000_000_000)
                observed = [sample for sample in socket_samples if begin_ns <= sample["epoch_ns"] <= end_ns]
                bindings = Counter()
                for sample in observed:
                    for local_ip, local_port, peer_ip, peer_port in sample["sockets"]:
                        if local_ip in (address, "0.0.0.0") and local_port == port:
                            bindings[f"{local_ip}:{local_port}->{peer_ip}:{peer_port}"] += 1
                gap["udp_socket_observation"] = {"samples_during_icmp_interval": len(observed),
                                                  "bindings": dict(bindings)}
            gaps.append(gap)
        elif address not in complete and all(key in dialog for key in ("ACK", "BYE-200")):
            complete[address] = flow
    if not offers:
        raise RuntimeError("no mixed-lab SDP sessions found in the capture")
    with path.open("rb") as capture:
        digest = hashlib.file_digest(capture, "sha256").hexdigest()
    return {"pcap_sha256": digest, "advertised_flows": len(offers), "zero_direction_flows": gaps,
            "sample_complete_flows": list(complete.values()), "icmp_unreachable_observed": icmp_count}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--sockets", type=Path)
    args = parser.parse_args()
    if args.sockets:
        with args.sockets.open() as stream:
            samples = [json.loads(line) for line in stream]
    else:
        samples = []
    print(json.dumps(inspect(args.capture, samples), indent=2))
