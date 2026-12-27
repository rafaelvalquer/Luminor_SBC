#!/usr/bin/env python3
"""Reproduz o ciclo SIP/NG P4 no eixo monotônico da própria captura."""

import argparse
import json
from math import ceil
from pathlib import Path
import sys
import zlib

from run import digest
from scenarios import CODEC_PROFILE, P4_CODEC_BY_MODE, SBC_IP
from sharding import Shard
from rtp_analysis import _iter_pcap


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "capacity/monotonic"))
from protocol_canary import MAX_FRAME, MIN_FRAME, control_records, parse_udp, parser_sip, verify as verify_control
from canary import pcap_records
from audit_delete_rtp_counters import reconcile
from audit_p4_rtp_headers import audit as audit_headers, recorder_evidence
from capacity_config import CapacityLayout
from bridge_config import Daemon
from capacity_wire import audit_records


MARKER_PORT = 31998
BEGIN = b"LUMINOR-P4-WIRE-BEGIN"
END = b"LUMINOR-P4-WIRE-END"


def sip_setup(records, expected_calls):
    requests = {"inbound": {}, "outbound": {}}
    replies = {"inbound": {}, "outbound": {}}
    for timestamp, frame in records:
        packet = parse_udp(frame)
        if 5060 not in (packet.sport, packet.dport) or SBC_IP not in (packet.src, packet.dst):
            continue
        call, cseq, method, status = parser_sip(packet.payload)
        if method != b"INVITE" or status not in (None, 200):
            continue
        if status is None:
            leg = "inbound" if packet.dst == SBC_IP else "outbound"
            requests[leg].setdefault((call, cseq), timestamp)
        else:
            leg = "inbound" if packet.src == SBC_IP else "outbound"
            replies[leg].setdefault((call, cseq), timestamp)
    statistics = {}
    for leg, sent in requests.items():
        acknowledged = replies[leg]
        if len(sent) != expected_calls or sent.keys() != acknowledged.keys():
            raise ValueError("INVITE e 200 OK não cobrem todos os diálogos por perna.")
        delays = sorted(acknowledged[key] - timestamp for key, timestamp in sent.items())
        if not delays or delays[0] <= 0:
            raise ValueError("Latência SIP fora da ordem monotônica.")
        statistics[leg] = {f"p{percentile}_ms": delays[ceil(len(delays) * percentile / 100) - 1] / 1e6
                           for percentile in (50, 95, 99)}
    return statistics


def media_replay(run, result, sidecar, records, origin, media_sessions, codec):
    # Use the original wall timestamp of each matched control packet for RTP association.
    # NG and SIP causality have already been verified on the monotonic timeline.
    wall = {frame: timestamp / 1e9 for timestamp, frame in pcap_records(
        sidecar / "wall.pcap", minimum=MIN_FRAME, maximum=MAX_FRAME, full=True)}
    epochs = {timestamp - origin: wall[frame] for timestamp, frame in records}

    def wall_ng_time(relative):
        return epochs[round(relative * 1e9)]

    def wall_sip_time(frame):
        return wall[records[frame - 1][1]]

    sessions = {}
    captured = {}
    for original in media_sessions:
        session = {**original, **{key: list(original[key]) for key in ("caller", "callee", "offer", "answer")}}
        sessions[session["ng_port"], session["deleted"]] = session
        projected = {**session, **{key: wall_ng_time(session[key]) for key in
                                   ("offered", "answered", "deleted", "delete_request")}}
        projected["first_bye"] = min(map(wall_sip_time, session["bye_frames"]))
        projected["closed"] = max(projected["deleted"], *map(wall_sip_time, session["bye_reply_frames"])) + 0.25
        captured[projected["ng_port"], projected["deleted"]] = projected
    if len(sessions) != len(media_sessions) or len(captured) != len(media_sessions):
        raise ValueError("O vínculo dos DELETEs precisa ser único no eixo usado pelo auditor.")
    packets = (((timestamp - origin) / 1e9, frame, 1) for timestamp, frame in records)
    counters = reconcile(packets, sessions, codec=f"{codec}/8000".encode())
    measured = result["window"]
    window = (measured["start_epoch"], measured["end_epoch"])
    count, hashes, interval, capture = recorder_evidence(run / "wire")
    marker_frames = {BEGIN: records[0][1], END: records[-1][1]}
    headers = audit_headers(_iter_pcap(capture, strict_records=True), captured, window, count, interval, codec=codec,
                            quiet_frames=result["schedule"].get("p4_quiet_media_frames_per_direction"),
                            marker_frames=marker_frames)
    markers = [wall[records[0][1]], wall[records[-1][1]]]
    if any(abs(left - right) > 2e-6 for left, right in zip(markers, headers["recorder_marker_epochs"], strict=True)):
        raise ValueError("Marcadores da captura RTP divergentes dos datagramas no sidecar.")
    return {"scope": "supplemental_rtp_headers_and_delete_counters", "counters": counters, "headers": headers,
            "markers_equal_across_recorders": True,
            "rtp_event_clock": "original_wall_timestamps_anchor_at_earliest_captured_bye",
            "recorder_sha256": hashes,
            "status": "PASS" if not counters["differences"] and headers["status"] == "PASS" else "FAIL"}


def replay(run, *, include_media=False, allow_independent_sip_ties=False):
    bridge = run / "bridge/result.json"
    result = json.loads(bridge.read_bytes())
    fingerprint = digest(bridge)
    if f"{fingerprint}  result.json" not in (bridge.parent / "manifest.sha256").read_text().splitlines():
        raise ValueError("Resultado Bridge com hash divergente do manifesto.")
    control = run / "clock-control"
    p4 = result["p4"]
    daemons = tuple(Daemon(**row) for row in p4["daemons"])
    layout = CapacityLayout(daemons, p4["ingress_trunk_sets"],
                            {int(port): count for port, count in p4["calls_target_by_ng_port"].items()},
                            p4["selection"] == "opensips_native")
    shards = [Shard(**row) for row in result["parameters"]["shards"]]
    codec = P4_CODEC_BY_MODE[result["mode"]]
    media = CODEC_PROFILE[codec]
    expected = result["schedule"]["calls_per_shard"]
    if len(expected) != len(shards) or len(expected) != layout.shard_count:
        raise ValueError("O agendamento não corresponde ao mapa de shards.")
    peers = {peer: shard.index for shard in shards for peer in (shard.uac_ip, shard.uas_ip)}
    if len(peers) != 2 * len(shards):
        raise ValueError("Endereços dos peers SIP repetidos entre os shards.")
    report = verify_control(control, sbc_ip=SBC_IP, sip_port=5060,
                            ng_ports={daemon.ng_port for daemon in daemons}, rtp_pt=media["pt"],
                            control_only=True, marker_ports={MARKER_PORT},
                            independent_sip_peers=peers if allow_independent_sip_ties else None)
    records = sorted(control_records(control / "monotonic.bin"), key=lambda record: record[0])
    first = parse_udp(records[0][1])
    last = parse_udp(records[-1][1])
    if (report["markers"][str(MARKER_PORT)]["count"] != 2
            or (first.dport, first.payload, last.dport, last.payload) != (MARKER_PORT, BEGIN, MARKER_PORT, END)):
        raise ValueError("O ciclo precisa estar delimitado pelos marcadores BEGIN e END originais.")
    origin = records[0][0]
    packets = (((timestamp - origin) / 1e9, frame, 1) for timestamp, frame in records)
    lifecycle = audit_records(packets, layout, shards, expected, END, expected_packets=report["packets"],
                              payload_type=media["pt"], rtpmap=media["rtpmap"], marker_port=MARKER_PORT,
                              marker_source_port=None, include_bye_frames=include_media)
    sessions = lifecycle.pop("media_sessions")
    output = {
        "status": "PASS", "scope": "p4_sip_ng_lifecycle_monotonic_only",
        "mode": result["mode"], "recorded_classification": result["classification"],
        "packets": report["packets"], "sampled_realtime_offset_shifts": report["sampled_realtime_offset_shifts"],
        "result_sha256": fingerprint, "control_sha256": report["inputs_sha256"],
        "sip_invite_to_200_monotonic": sip_setup(records, sum(expected)),
        "lifecycle": lifecycle,
    }
    if include_media:
        output["supplemental_media"] = media_replay(run, result, control, records, origin, sessions, codec)
    if allow_independent_sip_ties:
        output["independent_sip_ties"] = report["independent_sip_ties"]
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--media", action="store_true", help="audita cabeçalhos RTP e contadores DELETE separadamente")
    parser.add_argument("--allow-independent-sip-ties", action="store_true",
                        help="preserva empates SIP somente entre shards distintos")
    args = parser.parse_args()
    try:
        report = replay(args.run, include_media=args.media, allow_independent_sip_ties=args.allow_independent_sip_ties)
        print(json.dumps(report, indent=2))
    except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error) as error:
        print(str(error), file=sys.stderr)
        return 1
    return int(args.media and report["supplemental_media"]["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
