#!/usr/bin/env python3
"""Concilia contadores internos de RTP PCMA em respostas ao DELETE NG."""

import argparse
from collections import Counter
import json
from pathlib import Path

from analyze_ng_capture import NG_PORT, _ipv4_udp, _iter_pcap, ng_commands, read_ng, verified_files


def rtp_streams(reply, *, codec=b"PCMA/8000"):
    streams = []
    for tag in reply[b"tags"].values():
        audio = [
            (media.get(b"codec"), stream)
            for media in tag[b"medias"] for stream in media[b"streams"]
            if b"RTP" in stream[b"flags"]
        ]
        if len(audio) != 1 or audio[0][0] != codec:
            raise ValueError(f"Contadores comparáveis exigem um stream {codec.decode()} por perna.")
        streams.append(audio[0][1])
    if len(streams) != 2:
        raise ValueError("Contadores comparáveis exigem exatamente duas pernas RTP.")
    return streams


def pcma_streams(reply):
    return rtp_streams(reply)


def ssrc_counters(stream, direction):
    rows = stream[direction]
    counters = {
        row[b"SSRC"]: tuple(row[field] for field in (
            b"packets", b"bytes", b"last RTP seq", b"last RTP timestamp",
        ))
        for row in rows
    }
    if not counters or len(counters) != len(rows):
        raise ValueError("SSRCs ausentes ou duplicados nos contadores do stream.")
    return counters


def audit(root, expected_calls):
    verified_files(root)
    capture = root / "ng.pcap"
    wire = ng_commands(capture, (root / "tcpdump.log").read_text())
    requests, replies = {}, {}
    for number, (_, frame, link) in enumerate(_iter_pcap(capture, strict_records=True), 1):
        src, dst, sport, dport, payload, _ = _ipv4_udp(frame, link)
        cookie, fields = read_ng(payload)
        if dport == NG_PORT and fields[b"command"] == b"delete":
            requests.setdefault((src, sport, dst, cookie), (number, fields[b"call-id"]))
        elif sport == NG_PORT:
            replies.setdefault((dst, dport, src, cookie), (number, fields))

    ids = {call_id for _, call_id in requests.values()}
    if not len(requests) == len(ids) == wire["commands"]["delete"]["ok"] == expected_calls:
        raise ValueError("Quantidade de DELETEs bem-sucedidos ou de sessões únicas divergente.")

    totals = Counter(ingress=0, egress=0, errors=0)
    differences = []
    for key, (request, call_id) in requests.items():
        response, reply = replies[key]
        first, second = pcma_streams(reply)
        for source, sink in ((first, second), (second, first)):
            inbound, outbound = source[b"stats"], sink[b"stats_out"]
            totals.update(ingress=inbound[b"packets"], egress=outbound[b"packets"],
                          errors=inbound[b"errors"] + outbound[b"errors"])
            received = ssrc_counters(source, b"ingress SSRCs")
            sent = ssrc_counters(sink, b"egress SSRCs")
            if sum(row[0] for row in received.values()) != inbound[b"packets"]:
                raise ValueError(f"Contadores de entrada por SSRC divergem no quadro NG {response}.")
            if sum(row[0] for row in sent.values()) != outbound[b"packets"]:
                raise ValueError(f"Contadores de saída por SSRC divergem no quadro NG {response}.")
            if received != sent or inbound != outbound or inbound[b"errors"]:
                differences.append({
                    "call_id": call_id.decode(), "request_frame": request, "response_frame": response,
                    "source_port": source[b"local port"], "sink_port": sink[b"local port"],
                    "ingress_ssrc": received, "egress_ssrc": sent,
                    "ingress_errors": inbound[b"errors"], "egress_errors": outbound[b"errors"],
                })
    return {
        "calls": len(ids), "directions": 2 * len(ids), **totals,
        "differences": differences,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ng", type=Path)
    parser.add_argument("--expected-calls", type=int, required=True)
    args = parser.parse_args()
    if args.expected_calls <= 0:
        parser.error("--expected-calls deve ser positivo.")
    try:
        report = audit(args.ng, args.expected_calls)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Evidência NG inválida: {error}\n")
    print(json.dumps(report, indent=2))
    return int(bool(report["differences"]))


if __name__ == "__main__":
    raise SystemExit(main())
