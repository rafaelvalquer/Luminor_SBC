#!/usr/bin/env python3
"""Reproduz o ciclo SIP/NG P4 no eixo monotônico da própria captura."""

import argparse
from collections import Counter
from hashlib import sha256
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
from protocol_canary import MAX_FRAME, MIN_FRAME, NG_COMMANDS, control_records, parse_udp, parser_sip, verify as verify_control
from canary import pcap_records
from audit_delete_rtp_counters import reconcile
from audit_docker_pair import NATIVE_MACHINE, inspect_rc1_revision, reject_observed_host_contention
from audit_p4_rtp_headers import audit as audit_headers, marker_identity, recorder_evidence
from capacity_config import CapacityLayout
from capacity_media import sample_complete, verify_flow_bindings
from bridge_capture import Packet, read_ng
from bridge_config import Daemon
from capacity_wire import audit_records


MARKER_PORT = 31998
BEGIN = b"LUMINOR-P4-WIRE-BEGIN"
END = b"LUMINOR-P4-WIRE-END"


def lifecycle_datagrams(packets, ng_ports):
    """Conta os datagramas SIP e os ciclos NG da carga, incluindo repetições."""
    sip = Counter()
    requests = Counter()
    replies = []
    active = set()
    for packet in packets:
        if packet.sport == packet.dport == 5060 and SBC_IP in (packet.src, packet.dst):
            sip[packet] += 1
        elif packet.src == packet.dst == "127.0.0.1":
            if packet.dport in ng_ports and packet.sport in ng_ports:
                raise ValueError("direção NG ambígua no vínculo de capturas")
            if packet.dport in ng_ports:
                cookie, body = read_ng(packet.payload)
                if body.get(b"command") in NG_COMMANDS:
                    active.add((packet.dport, packet.sport, cookie))
                    requests[packet] += 1
            elif packet.sport in ng_ports:
                cookie, _ = read_ng(packet.payload)
                replies.append(((packet.sport, packet.dport, cookie), packet))
    return {"sip": sip, "ng_requests": requests,
            "ng_replies": Counter(packet for key, packet in replies if key in active)}


def bind_original_capture(bridge, result, records, ng_ports):
    capture = bridge.parent / "capture.pcap"
    fingerprint = digest(capture)
    metadata = result["capture_file"]
    if (metadata["path"] != capture.name or metadata["sha256"] != fingerprint
            or metadata["bytes"] != capture.stat().st_size
            or result["sip_capture_dropped"] != "0 packets dropped by kernel"
            or f"{fingerprint}  capture.pcap" not in (bridge.parent / "manifest.sha256").read_text().splitlines()):
        raise ValueError("PCAP original SIP/NG não está íntegro no manifesto")
    wall_frames = pcap_records(capture, minimum=MIN_FRAME, maximum=MAX_FRAME, full=True)
    original = lifecycle_datagrams((parse_udp(frame) for _, frame in wall_frames), ng_ports)
    monotonic = lifecycle_datagrams((parse_udp(frame) for _, frame in records), ng_ports)
    if not all(original[name] and original[name] == monotonic[name] for name in original):
        raise ValueError("os datagramas relevantes da captura original divergem do sidecar monotônico")
    return {"status": "PASS", "capture_sha256": fingerprint,
            "counts": {name: frames.total() for name, frames in original.items()}}


def split_rc1_startup(records, ports, source, number):
    """Verify the isolated pre-load refusal before matching the load captures."""
    from rc1_admission import verify_boundary

    prefix = []
    sip_indices = []
    for index, (timestamp, frame) in enumerate(records):
        packet = parse_udp(frame)
        if packet.sport == packet.dport == 5060 and SBC_IP in (packet.src, packet.dst):
            if len(sip_indices) == 3:
                tail_at = timestamp
                break
            sip_indices.append(index)
        prefix.append(Packet(timestamp, packet.src, packet.dst, packet.sport, packet.dport, packet.payload))
    else:
        raise ValueError("captura monotônica sem a carga posterior à recusa RC.1")

    invite = prefix[sip_indices[0]]
    call_id, cseq, method, status = parser_sip(invite.data)
    expected_request = f"INVITE sip:{number}@{SBC_IP}:5060 SIP/2.0\r\n".encode()
    if (invite.src != source or invite.dst != SBC_IP or not invite.data.startswith(expected_request)
            or b"\r\nm=audio 23000 RTP/AVP 18\r\n" not in invite.data
            or (cseq, method, status) != (1, b"INVITE", None) or not call_id):
        raise ValueError("primeiro INVITE não corresponde à prova de arranque G.729")
    boundary = verify_boundary(prefix, ports, source, tail_at, call_id=call_id)
    if not boundary["invite_at"] < boundary["response_at"] <= boundary["ack_at"] < tail_at:
        raise ValueError("recusa RC.1 fora da janela anterior à carga")
    indices = set(sip_indices)
    load = [record for index, record in enumerate(records) if index not in indices]
    return load, {"status": "PASS", "sip_datagrams": len(indices), "final_status": 503, **boundary}


def sip_setup(records, expected_calls, *, invite_ticks=None):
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
        delays = sorted(acknowledged[key] - timestamp for key, timestamp in sent.items()
                        if invite_ticks is None or timestamp in invite_ticks)
        if not delays or delays[0] <= 0:
            raise ValueError("Latência SIP fora da ordem monotônica.")
        statistics[leg] = {f"p{percentile}_ms": delays[ceil(len(delays) * percentile / 100) - 1] / 1e6
                           for percentile in (50, 95, 99)}
    return statistics


def payload_replay(bridge, result, sessions, codec):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "regression-tests"))
    from audit_pcma_payload import audit as audit_payload

    shards = result["parameters"]["shards"]
    minimum = ceil(result["parameters"]["target_calls"] / len(shards) * 0.9)
    window = result["window"]
    third = window["duration_s"] / 3
    samples = result["rtp_samples"]
    if len(samples) != 3:
        raise ValueError("a prova de payload exige três recortes RTP")
    manifest = (bridge / "manifest.sha256").read_text().splitlines()
    proof = []
    for index, sample in enumerate(samples):
        metadata = sample["capture_file"]
        name = metadata["path"]
        if not name or Path(name).name != name:
            raise ValueError("PCAP RTP fora do diretório da rodada")
        path = bridge / name
        exits = [attempt.get("exit_status") for attempt in result["rtp_capture_attempts"]
                 if attempt["path"] == name]
        fingerprint = digest(path)
        start = window["start_epoch"] + index * third
        if (exits != [0] or sample.get("capture_log_dropped") != "0 packets dropped by kernel"
                or sample.get("packet_cap_hit") or not start <= sample["start_epoch"] < sample["end_epoch"] <= start + third
                or metadata["sha256"] != fingerprint or metadata["bytes"] != path.stat().st_size
                or f"{fingerprint}  {name}" not in manifest):
            raise ValueError(f"recorte RTP incompleto ou fora do terço da janela: {name}")
        active = sample.get("payload_window_epoch")
        rows = audit_payload(path, shards, stream_delays=True, codec=codec, window=active)
        bound = verify_flow_bindings(path, sessions, payload_type=CODEC_PROFILE[codec]["pt"], window=active)
        delay = sample["forwarding_delay_by_direction_ms"]
        passed = sample_complete(rows, bound["same_dialogue_pairs"], delay, minimum, len(shards))
        proof.append({"capture": name, "sha256": fingerprint, "complete": passed, "bindings": bound,
                      "delay_p99_ms": {name: delay[name]["p99"] for name in ("forward", "reverse")}})
    return proof


def reuse_wire_report(run, result, captured, window, count, recorder_hashes, codec, report_path, marker_frames):
    """Reusa o replay só com os mesmos mapas RTP e a prova dos quadros de cobertura."""
    if report_path is None:
        return None
    original = {(row["ng_port"], row["deleted"]): row for row in result["p4"]["wire"]["media_sessions"]}
    projected = {key: {name: value for name, value in row.items() if name not in ("bye_frames", "bye_reply_frames")}
                 for key, row in captured.items()}
    if not original or original != projected:
        return None
    raw_report = report_path.read_bytes()
    report = json.loads(raw_report)
    original_hashes = {"capture.pcap": result["capture_file"]["sha256"], "result.json": digest(run / "bridge/result.json")}
    if (report["status"] != "PASS" or report["scope"] != "p4_bridge_wire_rtp_headers_only"
            or report["codec"] != codec or report["records"] != count or tuple(report["window_epoch"]) != window
            or report["inputs_sha256"] != {"bridge": original_hashes, "recorder": recorder_hashes}):
        raise ValueError("o replay RTP fornecido diverge dos insumos da rodada")
    if "recorder_marker_identity" not in report:
        return None
    expected_markers = {name.decode("ascii"): marker_identity(frame, 1) for name, frame in marker_frames.items()}
    if report["recorder_marker_identity"] != expected_markers:
        raise ValueError("bytes ou enlace dos marcadores RTP divergem da captura de controle Ethernet")
    return report, sha256(raw_report).hexdigest()


def epoch_from_pcap_ns(timestamp):
    """Converte o tempo do sidecar com a mesma aritmética do parser PCAP de RTP."""
    seconds, nanoseconds = divmod(timestamp, 1_000_000_000)
    return seconds + nanoseconds / 1_000_000_000


def media_replay(run, result, sidecar, records, origin, media_sessions, codec, *, validate_payload=False, wire_report=None):
    # Use the original wall timestamp of each matched control packet for RTP association.
    # NG and SIP causality have already been verified on the monotonic timeline.
    wall = {frame: epoch_from_pcap_ns(timestamp) for timestamp, frame in pcap_records(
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
    reused = reuse_wire_report(run, result, captured, window, count, hashes, codec, wire_report, marker_frames)
    if reused is not None:
        headers, wire_sha256 = reused
    else:
        headers = audit_headers(_iter_pcap(capture, strict_records=True), captured, window, count, interval, codec=codec,
                                quiet_frames=result["schedule"].get("p4_quiet_media_frames_per_direction"),
                                marker_frames=marker_frames)
    markers = [wall[records[0][1]], wall[records[-1][1]]]
    if any(type(right) not in (int, float) or not abs(left - right) <= 2e-6
           for left, right in zip(markers, headers["recorder_marker_epochs"], strict=True)):
        raise ValueError("Marcadores da captura RTP divergentes dos datagramas no sidecar.")
    report = {"scope": "supplemental_rtp_headers_and_delete_counters", "counters": counters, "headers": headers,
              "markers_equal_across_recorders": True,
              "rtp_event_clock": "original_wall_timestamps_anchor_at_earliest_captured_bye",
              "recorder_sha256": hashes,
              "status": "PASS" if not counters["differences"] and headers["status"] == "PASS" else "FAIL"}
    if validate_payload:
        report["payload_samples"] = payload_replay(run / "bridge", result, list(captured.values()), codec)
        if not all(sample["complete"] for sample in report["payload_samples"]):
            report["status"] = "FAIL"
    if reused is not None:
        report["reused_wire_sha256"] = wire_sha256
    return report


def passive_clock_proof(run, result, replayed_hashes):
    """Vincula a origem dos timestamps ao perfil diagnóstico e às duas capturas."""
    control = run / "clock-control"
    collector_path = control / "collector.json"
    protocol_path = control / "protocol-report.json"
    collector = json.loads(collector_path.read_bytes())
    protocol = json.loads(protocol_path.read_bytes())
    if (not isinstance(collector, dict) or collector.get("tap_protocol") != "ETH_P_ALL"
            or collector.get("timestamp") != "bpf_ktime_get_ns"
            or collector.get("packet_ignore_outgoing") is not True
            or collector.get("build_definitions") != [
                "-DFULL_DATAGRAM", "-DCONTROL_ONLY", "-DEARLY_INGRESS_TAP_EXPERIMENT"
            ]
            or protocol.get("status") != "PASS" or protocol.get("collector") != collector
            or protocol.get("inputs_sha256") != replayed_hashes):
        raise ValueError("coletor ETH_P_ALL ou hashes de controle divergentes da qualificação")
    return {
        "profile": result["clock_control_profile"],
        "tap_protocol": collector["tap_protocol"],
        "collector_sha256": digest(collector_path),
        "protocol_report_sha256": digest(protocol_path),
        "capacity_eligible": False,
    }


def passive_clock_profile(run, result):
    native = run / "native-inputs.txt"
    declarations = native.read_text(encoding="utf-8").splitlines() if native.is_file() else []
    profiles = [line for line in declarations if line.startswith("clock_control_profile ")]
    if "clock_control_profile" not in result and not profiles:
        return False
    taps = [line for line in declarations if line.startswith("clock_control_tap ")]
    if (result.get("clock_control_profile") != "passive-c2000"
            or profiles != ["clock_control_profile passive-c2000"]
            or taps != ["clock_control_tap ETH_P_ALL"]):
        raise ValueError("perfil passivo diverge do manifesto nativo")
    parameters = result["parameters"]
    p4 = result["p4"]
    if (result["machine"] != NATIVE_MACHINE or result["mode"] != "passthrough_g729"
            or (parameters["target_calls"], parameters["window_s"], parameters["caps"],
                parameters["shard_count"]) != (2000, 300, 10, 4)
            or len(p4["daemons"]) != 4 or len(parameters["sbc_cpus"]) != 4
            or not p4.get("rc1_ports") or not p4.get("rc1_admission")
            or result["p4_full_services"].get("cdr_nice") != 5
            or result.get("sip_process_order") or (run / "bridge/sip-process-order.jsonl").exists()):
        raise ValueError("perfil observado diverge do diagnóstico passivo RC.1 c2000")
    if not inspect_rc1_revision(run / "bridge", result):
        raise ValueError("diagnóstico passivo exige o selo RC.1 c2000")
    for name, external in (("native-host-observations.tsv", False), ("native-external-host-observations.tsv", True)):
        reject_observed_host_contention(run / name, result["window"], require_coverage=True, native=True,
                                        external=external)
    return True


def replay(run, *, include_media=False, allow_independent_sip_ties=False, bind_original=False, validate_payload=False,
           wire_report=None, verify_cdr=False, control_diagnostic=False):
    if control_diagnostic and (not bind_original or include_media or validate_payload or verify_cdr or wire_report):
        raise ValueError("diagnóstico de controle exige vínculo original e uso exclusivo de SIP/NG")
    if verify_cdr and not bind_original:
        raise ValueError("A conciliação CDR exige vínculo com o PCAP original.")
    bridge = run / "bridge/result.json"
    result = json.loads(bridge.read_bytes())
    fingerprint = digest(bridge)
    if f"{fingerprint}  result.json" not in (bridge.parent / "manifest.sha256").read_text().splitlines():
        raise ValueError("Resultado Bridge com hash divergente do manifesto.")
    passive = passive_clock_profile(run, result)
    if passive and not control_diagnostic and not (include_media and bind_original and validate_payload and verify_cdr):
        raise ValueError("diagnóstico passivo exige replay integral de SIP/NG, RTP, áudio e CDR")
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
    collector_identity = passive_clock_proof(run, result, report["inputs_sha256"]) if passive else None
    records = sorted(control_records(control / "monotonic.bin"), key=lambda record: record[0])
    admission = None
    if p4.get("rc1_admission") is not None:
        if not bind_original or result["mode"] != "passthrough_g729":
            raise ValueError("prova de arranque RC.1 exige vínculo com a captura original G.729")
        records, admission = split_rc1_startup(
            records, {daemon.ng_port for daemon in daemons}, shards[0].uac_ip, shards[0].called_number
        )
    expected_records = report["packets"] - (admission["sip_datagrams"] if admission else 0)
    if bind_original:
        binding = bind_original_capture(bridge, result, records, {daemon.ng_port for daemon in daemons})
    first = parse_udp(records[0][1])
    last = parse_udp(records[-1][1])
    if (report["markers"][str(MARKER_PORT)]["count"] != 2
            or (first.dport, first.payload, last.dport, last.payload) != (MARKER_PORT, BEGIN, MARKER_PORT, END)):
        raise ValueError("O ciclo precisa estar delimitado pelos marcadores BEGIN e END originais.")
    origin = records[0][0]
    packets = (((timestamp - origin) / 1e9, frame, 1) for timestamp, frame in records)
    lifecycle = audit_records(packets, layout, shards, expected, END, expected_packets=expected_records,
                              payload_type=media["pt"], rtpmap=media["rtpmap"], marker_port=MARKER_PORT,
                              marker_source_port=None, include_bye_frames=include_media)
    sessions = lifecycle.pop("media_sessions")
    output = {
        "status": "PASS", "scope": "p4_sip_ng_lifecycle_monotonic_only",
        "mode": result["mode"], "recorded_classification": result["classification"],
        "packets": expected_records, "sampled_realtime_offset_shifts": report["sampled_realtime_offset_shifts"],
        "result_sha256": fingerprint, "control_sha256": report["inputs_sha256"],
        "sip_invite_to_200_monotonic": sip_setup(records, sum(expected)),
        "lifecycle": lifecycle,
    }
    if control_diagnostic:
        output.update(scope="diagnostic_sip_ng_order_only", capacity_eligible=False, sustained_media_replayed=False)
    if collector_identity is not None:
        output["capacity_eligible"] = False
        output["clock_control_identity"] = collector_identity
        output["clock_control_identity"]["native_inputs_sha256"] = digest(run / "native-inputs.txt")
    if admission is not None:
        output["rc1_startup_refusal"] = admission
    if verify_cdr:
        from audit_p4_cdr_origins import reconcile_origins

        cdr_packets = (((timestamp - origin) / 1e9, frame, 1) for timestamp, frame in records)
        hashes = {"result.json": fingerprint, "capture.pcap": binding["capture_sha256"],
                  **{f"clock-control/{name}": value for name, value in report["inputs_sha256"].items()}}
        output["cdr_origins"] = reconcile_origins(bridge.parent, result, cdr_packets, len(sessions), hashes)
    if include_media:
        output["supplemental_media"] = media_replay(run, result, control, records, origin, sessions, codec,
                                                    validate_payload=validate_payload, wire_report=wire_report)
    if bind_original:
        output["original_capture_binding"] = binding
        window = result["window"]
        wall = {frame: epoch_from_pcap_ns(timestamp) for timestamp, frame in pcap_records(
            control / "wall.pcap", minimum=MIN_FRAME, maximum=MAX_FRAME, full=True)}
        sustained_ticks = {timestamp for timestamp, frame in records
                           if window["start_epoch"] <= wall[frame] < window["end_epoch"]}
        output["sip_invite_to_200_monotonic_sustained"] = sip_setup(records, sum(expected), invite_ticks=sustained_ticks)
    if allow_independent_sip_ties:
        output["independent_sip_ties"] = report["independent_sip_ties"]
    return output


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--media", action="store_true", help="audita cabeçalhos RTP e contadores DELETE separadamente")
    parser.add_argument("--allow-independent-sip-ties", action="store_true",
                        help="preserva empates SIP somente entre shards distintos")
    parser.add_argument("--bind-original", action="store_true",
                        help="exige igualdade dos datagramas SIP/NG entre o PCAP do executor e o sidecar")
    parser.add_argument("--validate-payload", action="store_true",
                        help="revalida os três recortes de payload e o p99 RTP com os diálogos projetados")
    parser.add_argument("--reuse-wire-report", type=Path,
                        help="reusa auditoria contínua somente com mapas RTP e quadros de cobertura idênticos")
    parser.add_argument("--verify-cdr", action="store_true",
                        help="concilia as origens do journal CDR com as pernas SIP monotônicas")
    parser.add_argument("--control-diagnostic", action="store_true",
                        help="diagnostica apenas a ordem SIP/NG, sem produzir elegibilidade de capacidade")
    args = parser.parse_args()
    if args.validate_payload and not (args.media and args.bind_original):
        parser.error("--validate-payload exige --media e --bind-original")
    if args.reuse_wire_report and not (args.media and args.bind_original):
        parser.error("--reuse-wire-report exige --media e --bind-original")
    if args.verify_cdr and not args.bind_original:
        parser.error("--verify-cdr exige --bind-original")
    try:
        report = replay(args.run, include_media=args.media, allow_independent_sip_ties=args.allow_independent_sip_ties,
                        bind_original=args.bind_original, validate_payload=args.validate_payload,
                        wire_report=args.reuse_wire_report, verify_cdr=args.verify_cdr,
                        control_diagnostic=args.control_diagnostic)
        print(json.dumps(report, indent=2))
    except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error) as error:
        print(str(error), file=sys.stderr)
        return 1
    return int(args.media and report["supplemental_media"]["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
