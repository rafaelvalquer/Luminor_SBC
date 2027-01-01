#!/usr/bin/env python3
"""Vincula divergências SIPp G.729 ao BYE e ao DELETE NG sem abrir capturas RTP."""
import argparse
from collections import defaultdict
from decimal import Decimal
from hashlib import file_digest, sha256
import json
from pathlib import Path

from audit_clock_lifecycle import BEGIN, END, MARKER_PORT, control_records, parse_udp, parser_sip, split_rc1_startup
from audit_delete_rtp_counters import counters, ordered_streams
from bridge_capture import read_ng
from bridge_config import Daemon
from capacity_config import CapacityLayout, RC1_EXPANDED_POOLS
from capacity_wire import audit_records
from scenarios import CODEC_PROFILE, SBC_IP
from sharding import Shard
from sipp_receive_stats import RECEIVE_PREFIX, ROW, receive_evidence


class EvidenceError(ValueError):
    pass


def require(condition, reason):
    if not condition:
        raise EvidenceError(reason)


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def manifest(path):
    entries = {}
    for line in path.read_text().splitlines():
        fingerprint, name = line.split("  ", 1)
        require(name not in entries, "manifesto com entradas duplicadas")
        entries[name] = fingerprint
    return entries


def divergent_receivers(bridge, ledger, result):
    schedule = result["schedule"]
    frames = schedule["p4_quiet_media_frames_per_direction"]
    expected = {f"{role}_{index}": calls for index, calls in enumerate(schedule["calls_per_shard"])
                for role in ("uac", "uas")}
    reported = result["sipp_receive_stats"]
    exact = frames if "expected_packets_per_call" in reported else None
    evidence = receive_evidence(bridge, expected, payload_type=18, expected_packets=exact)
    evidence["udp_receive_buffer_errors"] = result["system"]["udp_delta"]["RcvbufErrors"]
    require(evidence == reported, "contagens SIPp divergentes do resultado manifesto")

    targets, fingerprints = {}, {}
    for alias, proof in sorted(evidence["processes"].items()):
        require(proof["calls"] == expected[alias]
                and not any(proof[key] for key in ("malformed", "duplicates", "wrong_payload")),
                "recepção SIPp incompleta ou ambígua")
        name = proof["path"]
        data = (bridge / name).read_bytes()
        fingerprints[name] = sha256(data).hexdigest()
        require(fingerprints[name] == ledger[name] == proof["sha256"], "log SIPp fora do manifesto")
        for line in data.decode("utf-8").splitlines():
            if RECEIVE_PREFIX not in line:
                continue
            call, count, _ = ROW.fullmatch(line).groups()
            count = int(Decimal(count))
            if count != frames:
                targets[alias, call.encode("utf-8")] = count
    return targets, fingerprints


def lifecycle(run, result, protocol):
    p4 = result["p4"]
    daemons = tuple(Daemon(**row) for row in p4["daemons"])
    ports = {daemon.ng_port for daemon in daemons}
    layout = CapacityLayout(daemons, p4["ingress_trunk_sets"],
                            {int(port): count for port, count in p4["calls_target_by_ng_port"].items()}, False)
    shards = [Shard(**row) for row in result["parameters"]["shards"]]
    path = run / "clock-control/monotonic.bin"
    control_hash = digest(path)
    require(protocol["status"] == "PASS" and protocol["scope"] == "sip_ng_control_only"
            and protocol["inputs_sha256"]["monotonic.bin"] == control_hash
            and protocol["inputs_sha256"]["tcpdump.log"] == digest(run / "clock-control/tcpdump.log"),
            "laudo estrito do sidecar ausente ou divergente")
    records = sorted(control_records(path), key=lambda record: record[0])
    require(len(records) == protocol["packets"], "sidecar com número de registros divergente")
    records, boundary = split_rc1_startup(records, ports, shards[0].uac_ip, shards[0].called_number)
    require(boundary["status"] == "PASS" and boundary["final_status"] == 503
            and boundary["sip_datagrams"] == 3
            and protocol["markers"][str(MARKER_PORT)]["count"] == 2
            and parse_udp(records[0][1]).payload == BEGIN and parse_udp(records[-1][1]).payload == END,
            "admissão ou marcadores do controle divergentes")
    origin = records[0][0]
    codec = CODEC_PROFILE["G729"]
    scheduled = result["schedule"]["calls_per_shard"]
    proof = audit_records((((tick - origin) / 1e9, frame, 1) for tick, frame in records),
                          layout, shards, scheduled, END, expected_packets=len(records),
                          payload_type=codec["pt"], rtpmap=codec["rtpmap"], marker_port=MARKER_PORT,
                          marker_source_port=None, include_bye_frames=True)
    require(proof["complete"] is True and proof["sip_legs_with_bye_200"] == 2 * sum(scheduled)
            and proof["confirmed_operations"] == 3 * sum(scheduled), "ciclo SIP/NG incompleto")
    return records, shards, proof["media_sessions"], control_hash


def find_byes(records, shards, sessions, targets):
    by_id = defaultdict(list)
    for target in targets:
        by_id[target[1]].append(target)
    found = {}
    for session in sessions:
        for role_index, frame in enumerate(session["bye_frames"]):
            tick, raw = records[frame - 1]
            packet = parse_udp(raw)
            call, _, method, status = parser_sip(packet.payload)
            for target in by_id.get(call, []):
                alias, _ = target
                role, index = alias.split("_")
                index = int(index)
                shard = shards[index]
                expected_path = (shard.uac_ip, SBC_IP) if role == "uac" else (SBC_IP, shard.uas_ip)
                require(target not in found and (packet.src, packet.dst) == expected_path
                        and method == b"BYE" and status is None and role_index == (0 if role == "uac" else 1)
                        and session["caller"][0] == shard.uac_ip and session["callee"][0] == shard.uas_ip,
                        "BYE não vinculado de forma exclusiva à perna e ao shard")
                found[target] = session, tick
    require(found.keys() == targets.keys(), "ao menos uma perna SIPp ficou sem BYE inequívoco")
    return found


def session_key(session):
    return session["ng_port"], *(tuple(session[name]) for name in ("caller", "callee", "offer", "answer"))


def delete_replies(records, found):
    selected = {(row["ng_port"], row["deleted"]) for row, _ in found.values()}
    ports = {port for port, _ in selected}
    origin = records[0][0]
    requests, replies = {}, {}
    for tick, raw in records:
        at = (tick - origin) / 1e9
        packet = parse_udp(raw)
        if packet.src != "127.0.0.1" or packet.dst != "127.0.0.1":
            continue
        link = packet.sport, at
        if packet.dport in ports:
            cookie, message = read_ng(packet.payload)
            if message.get(b"command") == b"delete":
                key = packet.dport, packet.sport, cookie
                _, former = requests.setdefault(key, (at, packet.payload))
                require(former == packet.payload, "cookie DELETE reutilizado com mensagem divergente")
        if link in selected:
            cookie, message = read_ng(packet.payload)
            key = packet.sport, packet.dport, cookie
            require(message.get(b"result") == b"ok" and key in requests and link not in replies,
                    "DELETE sem confirmação inequívoca")
            replies[link] = message, requests[key][0]
    require(replies.keys() == selected, "DELETE ausente para uma sessão vinculada")
    return replies


def wire_leg(headers, ng_port, delete_ack, direction):
    matches = [row for row in headers["directions"]
               if row["ng_port"] == ng_port and row["direction"] == direction
               and abs(row["delete_ack_epoch"] - delete_ack) < 0.002]
    require(len(matches) == 1, "perna RTP ausente ou ambígua no laudo integral")
    row = matches[0]
    return {
        "ingress_in_sustained_window": row["ingress"], "egress_in_sustained_window": row["egress"],
        "ingress_without_egress": row["ingress_without_egress"],
        "egress_without_ingress": row["egress_without_ingress"],
        "pre_bye_quiet": row.get("pre_bye_quiet"),
    }


def matched_counts(result, records, found, targets, headers=None):
    by_endpoint = defaultdict(list)
    for session in result["p4"]["wire"]["media_sessions"]:
        by_endpoint[session_key(session)].append(session)
    replies = delete_replies(records, found)
    origin = records[0][0]
    window_start = result["window"]["start_epoch"]
    rows = []
    for target, (session, tick) in found.items():
        alias, _ = target
        matches = by_endpoint[session_key(session)]
        require(len(matches) == 1, "sessão civil ausente ou ambígua")
        recorded = matches[0]
        reply, request_time = replies[session["ng_port"], session["deleted"]]
        require(request_time == session["delete_request"], "ACK fora da requisição DELETE esperada")
        caller, callee = ordered_streams(reply, recorded, b"G729/8000")
        direction = "reverse" if alias.startswith("uac") else "forward"
        source, sink = (callee, caller) if direction == "reverse" else (caller, callee)
        ingress, in_errors, received = counters(source, b"stats", b"ingress SSRCs")
        egress, out_errors, sent = counters(sink, b"stats_out", b"egress SSRCs")
        first_bye = session["first_bye"]
        offset = (tick - origin) / 1e9 - first_bye
        end_delta = session["deleted"] - first_bye
        require(offset >= 0 and abs(recorded["deleted"] - recorded["first_bye"] - end_delta) < 0.002,
                "relógios discordam no intervalo entre primeiro BYE e ACK do DELETE")
        relative = recorded["first_bye"] - window_start
        row = {
            "alias": alias, "shard": int(alias.split("_")[1]), "direction": direction,
            "first_bye_relative_s": round(relative, 6),
            "leg_bye_after_first_monotonic_ms": round(offset * 1000, 3),
            "leg_bye_relative_s": round(relative + offset, 6),
            "ng_delete_request_after_first_bye_ms": round((request_time - first_bye) * 1000, 3),
            "ng_delete_ack_after_first_bye_ms": round(end_delta * 1000, 3),
            "relay_ingress": ingress, "relay_egress": egress,
            "relay_ingress_errors": in_errors, "relay_egress_errors": out_errors,
            "relay_ssrc_counters_equal": received == sent,
            "application_received": targets[target],
        }
        if headers is not None:
            row["rtp_wire_replay"] = wire_leg(headers, session["ng_port"], recorded["deleted"], direction)
        rows.append(row)
    return sorted(rows, key=lambda row: (row["alias"], row["leg_bye_relative_s"]))


def audit(run, replay_path=None):
    bridge = run / "bridge"
    ledger = manifest(bridge / "manifest.sha256")
    raw = (bridge / "result.json").read_bytes()
    require(sha256(raw).hexdigest() == ledger["result.json"], "resultado bruto fora do manifesto")
    result = json.loads(raw)
    parameters, p4 = result["parameters"], result["p4"]
    require(result["mode"] == "passthrough_g729" and result["machine"] == "ryzen-wsl2-native"
            and result["p4_capacity_pair_profile"] == "api-affinity-v1"
            and parameters["target_calls"] in RC1_EXPANDED_POOLS
            and parameters["caps"] == 10 and parameters["shard_count"] == len(p4["daemons"]) == 4
            and p4["rc1_ports"] is True and p4["rc1_admission"]["closed_on_start"] is True,
            "rodada fora da campanha G.729 RC.1 selada")
    require(p4["wire"]["complete"] is True and result["capture_file"]["sha256"] == ledger["capture.pcap"],
            "mapa civil SIP/NG incompleto ou fora do manifesto")
    targets, receiver_hashes = divergent_receivers(bridge, ledger, result)
    fingerprints = {"bridge/manifest.sha256": digest(bridge / "manifest.sha256"),
                    "bridge/result.json": ledger["result.json"],
                    **{f"bridge/{name}": fingerprint for name, fingerprint in receiver_hashes.items()}}
    legs = []
    if targets:
        protocol_path = run / "clock-control/protocol-report.json"
        protocol = protocol_path.read_bytes()
        records, shards, sessions, clock_hash = lifecycle(run, result, json.loads(protocol))
        fingerprints.update({"clock-control/protocol-report.json": sha256(protocol).hexdigest(),
                             "clock-control/monotonic.bin": clock_hash})
        headers = None
        if replay_path is not None:
            data = replay_path.read_bytes()
            replay = json.loads(data)
            require(replay["result_sha256"] == ledger["result.json"]
                    and replay["control_sha256"] == json.loads(protocol)["inputs_sha256"]
                    and replay["original_capture_binding"]["status"] == "PASS"
                    and replay["original_capture_binding"]["capture_sha256"] == ledger["capture.pcap"],
                    "laudo integral fora da mesma captura SIP/NG")
            media = replay["supplemental_media"]
            headers = media["headers"]
            window = result["window"]
            require(media["markers_equal_across_recorders"] is True
                    and headers["scope"] == "p4_bridge_wire_rtp_headers_only"
                    and headers["window_epoch"] == [window["start_epoch"], window["end_epoch"]],
                    "laudo RTP fora da janela ou dos marcadores gravados")
            fingerprints[replay_path.name] = sha256(data).hexdigest()
        found = find_byes(records, shards, sessions, targets)
        legs = matched_counts(result, records, found, targets, headers)
    return {"scope": "g729_sipp_delete_binding", "inputs_sha256": fingerprints,
            "relative_time_basis": "first_bye_wall_minus_sustained_start_plus_monotonic_leg_offset",
            "expected_application_packets": result["schedule"]["p4_quiet_media_frames_per_direction"],
            "udp_receive_buffer_errors": result["system"]["udp_delta"]["RcvbufErrors"],
            "divergent_legs": legs}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--replay", type=Path, help="laudo integral já gravado, para cruzar a contagem no fio")
    args = parser.parse_args()
    try:
        result = audit(args.run, args.replay)
    except EvidenceError as error:
        parser.exit(2, f"Evidência recusada: {error}\n")
    except (OSError, ValueError, LookupError, TypeError, AttributeError) as error:
        # Exceções de parsers e descritores podem conter dados privados.
        parser.exit(2, f"Evidência incompleta ou inválida ({type(error).__name__}).\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
