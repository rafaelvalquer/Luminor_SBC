"""Compare RTP cadence around the c1720 late gap without moving the original gates."""

import argparse
from collections import defaultdict
from hashlib import sha256
import json
from pathlib import Path
from statistics import median

from prepare_g729_gap_targets import microseconds, target_key


def prepare(run, reference, gap, metadata):
    summary = json.loads(reference.read_bytes())
    diagnosed = json.loads(gap.read_bytes())
    raw = (run / "bridge/result.json").read_bytes()
    replay = (run / "exploratory-c1720-replay.json").read_bytes()
    if (sha256(raw).hexdigest() != summary["result_sha256"]
            or sha256(replay).hexdigest() != summary["replay_sha256"]
            or diagnosed["result_sha256"] != summary["result_sha256"]):
        raise ValueError("resultado histórico ou replay diverge dos hashes publicados")
    report = json.loads(replay)["supplemental_media"]
    headers = report["headers"]
    epoch = microseconds(headers["window_epoch"][0])
    start, stop = [round(ms * 1000) for ms in diagnosed["timing"]["ingress_common_interval_after_sustained_ms"]]
    # Exclude the prior RTP frame exactly at the left edge of the common gap.
    start += 1
    size = stop - start
    windows = [(start - 240_000 - size, start - 240_000), (start, stop),
               (stop + 120_000, stop + 120_000 + size)]
    lower, upper = epoch + windows[0][0], epoch + windows[-1][-1]
    sessions = json.loads(raw)["p4"]["wire"]["media_sessions"]
    by_delete = {(session["ng_port"], session["deleted"]): session for session in sessions}
    if len(by_delete) != len(sessions):
        raise ValueError("DELETE duplicado no mapa de sessões")
    directions = headers["directions"]
    affected = {(row["ng_port"], row["delete_ack_epoch"]) for row in directions if row["long_media_gap"]}
    targets, groups = [], []
    omitted_by_gate = 0
    for row in directions:
        identity = (row["ng_port"], row["delete_ack_epoch"])
        session = by_delete[identity]
        begin = microseconds(max(session["offered"], session["answered"]))
        end = microseconds(min(session["closed"], session["deleted"], session["first_bye"], session["delete_request"]))
        if begin > lower or end < upper or not row["stable_overlap"]:
            omitted_by_gate += bool(row["long_media_gap"])
            continue
        if row["direction"] == "forward":
            legs = ((session["caller"], session["answer"]), (session["offer"], session["callee"]))
        elif row["direction"] == "reverse":
            legs = ((session["callee"], session["offer"]), (session["answer"], session["caller"]))
        else:
            raise ValueError("direção RTP desconhecida")
        for leg, (source, destination) in zip(("ingress", "egress"), legs, strict=True):
            targets.append({"Key": target_key(source, destination), "FromUS": begin, "ToUS": end})
            if row["long_media_gap"]:
                kind = "long_gap"
            elif identity in affected:
                kind = "opposite_of_long_gap"
            else:
                kind = "control"
            groups.append([row["ng_port"], row["direction"], leg, kind])
    keys = {tuple(target["Key"].values()) for target in targets}
    if len(keys) != len(targets) or not targets or omitted_by_gate == diagnosed["by_ng_port"]["22253"]["directions"]:
        raise ValueError("coorte RTP vazia, sem afetados ou com reservas simultâneas duplicadas")
    capture_hash = report["recorder_sha256"]["rtp-headers.pcap.gz"]
    if (capture_hash != diagnosed["recorder_sha256"]["rtp-headers.pcap.gz"]
            or headers["records"] != diagnosed["records"]):
        raise ValueError("captura diverge da auditoria de hiatos")
    metadata.write_text(json.dumps({"groups": groups, "windows_after_sustained_us": windows,
                                    "omitted_long_gap_directions": omitted_by_gate,
                                    "capture_sha256": capture_hash, "capture_records": headers["records"]}))
    return {"SHA256": capture_hash, "Records": headers["records"], "StartUS": lower, "EndUS": upper,
            "Windows": [{"StartUS": epoch + lo, "EndUS": epoch + hi} for lo, hi in windows], "Targets": targets}


def summarize(metadata, scanned):
    input_meta = json.loads(metadata.read_bytes())
    observations = json.loads(scanned.read_bytes())
    groups = defaultdict(list)
    for group, observation in zip(input_meta.pop("groups"), observations, strict=True):
        packet_counts = observation["Packets"]
        if len(packet_counts) != 3 or any(count < 0 for count in packet_counts):
            raise ValueError("resultado de coorte sem as três janelas")
        groups[tuple(group)].append(observation)
    output = []
    for (port, direction, leg, kind), rows in sorted(groups.items()):
        reference = [row for row in rows if row["Packets"][0] > 0 and row["Packets"][2] > 0]
        output.append({"ng_port": port, "direction": direction, "leg": leg, "cohort": kind, "flows": len(rows),
                       "active_in_both_reference_windows": len(reference),
                       "zero_during_among_reference_active": sum(row["Packets"][1] == 0 for row in reference),
                       "zero_packets_by_window": [sum(row["Packets"][i] == 0 for row in rows) for i in range(3)],
                       "median_packets_by_window": [median(row["Packets"][i] for row in rows) for i in range(3)],
                       "max_gap_ms": max(row["MaxGapUS"] for row in rows) / 1000,
                       "gaps_at_least_100ms": sum(row["MaxGapUS"] >= 100_000 for row in rows)})
    return {"scope": "G.729 c1720/600 s, fluxos estáveis em torno da pausa tardia",
            "classification": "DIAGNOSTIC_ONLY_ORIGINAL_FAIL",
            "cohort_selection": "Reservas contínuas durante as três janelas, sem BYE ou DELETE na janela total.",
            **input_meta, "groups": output}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(required=True)
    preparation = modes.add_parser("prepare")
    preparation.set_defaults(action=prepare)
    for argument in ("run", "reference", "gap", "metadata"):
        preparation.add_argument(argument, type=Path)
    result = modes.add_parser("summarize")
    result.set_defaults(action=summarize)
    for argument in ("metadata", "scanned"):
        result.add_argument(argument, type=Path)
    args = vars(parser.parse_args())
    action = args.pop("action")
    print(json.dumps(action(**args), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
