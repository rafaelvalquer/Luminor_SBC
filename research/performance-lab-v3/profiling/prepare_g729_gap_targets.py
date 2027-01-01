"""Resolve the 49 archived long-gap directions to their verified RTP tuples."""
from hashlib import sha256
from ipaddress import IPv4Address
import json
from pathlib import Path
import sys


def microseconds(epoch):
    return round(epoch * 1_000_000)


def target_key(source, destination):
    return {
        "From": int(IPv4Address(source[0])),
        "Sport": source[1],
        "To": int(IPv4Address(destination[0])),
        "Dport": destination[1],
    }


def main():
    run, reference = map(Path, sys.argv[1:])
    summary = json.loads(reference.read_bytes())
    prior = (run / "exploratory-c1720-replay.json").read_bytes()
    raw = (run / "bridge/result.json").read_bytes()
    if sha256(prior).hexdigest() != summary["replay_sha256"] or sha256(raw).hexdigest() != summary["result_sha256"]:
        raise ValueError("laudo ou resultado não corresponde ao hash publicado")
    replay = json.loads(prior)
    media = replay["supplemental_media"]
    headers = media["headers"]
    wire = json.loads(raw)["p4"]["wire"]
    sessions = {(session["ng_port"], session["deleted"]): session for session in wire["media_sessions"]}
    if len(sessions) != len(wire["media_sessions"]):
        raise ValueError("DELETE duplicado no mapa RTP")
    targets = []
    for row in headers["directions"]:
        if not row["long_media_gap"]:
            continue
        if row["direction"] != "forward" or row["ng_port"] != 22253:
            raise ValueError("direção ou instância diverge da rodada G.729 c1720")
        session = sessions[row["ng_port"], row["delete_ack_epoch"]]
        for leg, pair, begin, finish in (
            ("ingress", (session["caller"], session["answer"]), "offered", "closed"),
            ("egress", (session["offer"], session["callee"]), "answered", "deleted"),
        ):
            targets.append({
                "Key": target_key(*pair),
                "FromUS": microseconds(session[begin]),
                "ToUS": microseconds(session[finish]),
                "Count": row[leg],
                "GapUS": round(row[f"{leg}_max_gap_ms"] * 1_000),
            })
    if len(targets) != 2 * summary["continuous_rtp"]["totals"]["long_media_gap"]:
        raise ValueError("cobertura de direções com hiato incompleta")
    start, stop = headers["window_epoch"]
    print(json.dumps({
        "SHA256": media["recorder_sha256"]["rtp-headers.pcap.gz"],
        "Records": headers["records"],
        "StartUS": microseconds(start),
        "EndUS": microseconds(stop),
        "Targets": targets,
    }))


if __name__ == "__main__":
    main()
