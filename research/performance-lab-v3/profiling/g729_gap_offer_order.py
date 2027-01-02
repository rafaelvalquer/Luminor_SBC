"""Locate censored RTP flows by ordinal in each signaling shard, using archived counts."""

import argparse
from collections import Counter, defaultdict
from hashlib import sha256
import json
from pathlib import Path

from prepare_g729_gap_targets import target_key


LEGS = {
    ("forward", "ingress"): ("caller", "answer"),
    ("forward", "egress"): ("offer", "callee"),
    ("reverse", "ingress"): ("callee", "offer"),
    ("reverse", "egress"): ("answer", "caller"),
}
FIELDS = ("From", "Sport", "To", "Dport")


def verified(path, expected):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != expected:
        raise ValueError(f"SHA-256 divergente: {path.name}")
    return json.loads(raw)


def key(fields):
    return tuple(fields[name] for name in FIELDS)


def audit(run, cohort, manifest, size):
    result = verified(run / "bridge/result.json", manifest["result_sha256"])
    replay = verified(run / "exploratory-c1720-replay.json", manifest["replay_sha256"])
    measurements = {}
    for filename, digest in manifest["cohort_inputs_sha256"].items():
        measurements[filename] = verified(cohort / filename, digest)
    meta = measurements["cohort.json"]
    targets = measurements["targets.json"]
    observations = measurements["observations.json"]
    if targets["SHA256"] != meta["capture_sha256"] or targets["Records"] != meta["capture_records"]:
        raise ValueError("captura do detector e metadados divergentes")
    observed = {}
    for target, label, entry in zip(targets["Targets"], meta["groups"], observations, strict=True):
        identity = key(target["Key"])
        if identity in observed or len(entry["Packets"]) != 3:
            raise ValueError("resultado de coorte com tupla duplicada ou janelas incompletas")
        observed[identity] = label, entry
    sessions = defaultdict(list)
    for session in result["p4"]["wire"]["media_sessions"]:
        sessions[session["ng_port"]].append(session)
    directions = replay["supplemental_media"]["headers"]["directions"]
    long = {(row["ng_port"], row["delete_ack_epoch"]) for row in directions if row["long_media_gap"]}
    blocks = defaultdict(Counter)
    dominant = []
    matched = set()
    for port, rows in sorted(sessions.items()):
        if len({row["offered"] for row in rows}) != len(rows):
            raise ValueError("ordem das ofertas ambígua")
        selected = []
        forward = {}
        for ordinal, row in enumerate(sorted(rows, key=lambda row: row["offered"])):
            identity = (port, row["deleted"])
            for (direction, leg), endpoints in LEGS.items():
                observation_key = key(target_key(*(row[endpoint] for endpoint in endpoints)))
                hit = observed.get(observation_key)
                if hit is None or hit[0][:3] != [port, direction, leg]:
                    continue
                if observation_key in matched:
                    raise ValueError("tupla observada atribuída a mais de uma sessão")
                matched.add(observation_key)
                entry = hit[1]
                before, during, after = entry["Packets"]
                if before and after and not during:
                    blocks[(port, direction, leg)][ordinal // size] += 1
                if (direction, leg) == ("forward", "ingress"):
                    forward[ordinal] = entry
                    if identity in long:
                        selected.append(ordinal)
        if selected:
            first, last = selected[0], selected[-1]
            dominant.append({
                "ng_port": port, "long_gap_directions": len(selected),
                "first_offer_ordinal": first, "last_offer_ordinal": last,
                "blocks_covered": sorted({ordinal // size for ordinal in selected}),
                "other_ordinals_inside_span": [
                    {"ordinal": ordinal, "ingress_capture": forward.get(ordinal)}
                    for ordinal in range(first, last + 1) if ordinal not in selected
                ],
            })
    if len(matched) != len(observed) or sum(row["long_gap_directions"] for row in dominant) != len(long):
        raise ValueError("fluxos do detector sem vínculo unívoco com sessão do SIP")
    return {
        "classification": "DIAGNOSTIC_ONLY_ORIGINAL_FAIL",
        "capacity_eligible": False,
        "ordinal_base": 0,
        "block_size": size,
        "observed_legs": len(matched),
        "windows_after_sustained_us": meta["windows_after_sustained_us"],
        "long_gap_offer_ordinals": dominant,
        "zero_rtp_during_middle_window_among_leg_flows_active_before_and_after": [
            {"ng_port": port, "direction": direction, "leg": leg,
             "by_offer_ordinal_block": dict(sorted(count.items()))}
            for (port, direction, leg), count in sorted(blocks.items())
        ],
        "sipp_sha256": result["hashes_inputs"]["sipp"],
        "input_manifest": manifest,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("cohort", type=Path)
    parser.add_argument("manifest", type=Path)
    parser.add_argument("--block-size", type=int, default=50)
    args = parser.parse_args()
    if args.block_size <= 0:
        parser.error("o tamanho do bloco deve ser positivo")
    print(json.dumps(audit(args.run, args.cohort, json.loads(args.manifest.read_bytes()), args.block_size),
                     indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
