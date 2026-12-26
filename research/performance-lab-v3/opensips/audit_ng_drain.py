#!/usr/bin/env python3
"""Resume a trilha NG de encerramento do runtime local em modo somente leitura."""

import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re


WIRE = re.compile(
    r"^\[(?P<epoch>\d+\.\d+)\] \S+: "
    r"(?:\[(?P<call>[^\]]+)\]: )?\[control\] "
    r"(?P<action>Received command|Replying to) '(?P<command>[^']+)'"
)


def audit(directory):
    result_path = directory / "result.json"
    result = json.loads(result_path.read_bytes())
    summary = result.get("ng_final", {})
    final_sessions = summary.get("currentstatistics", {}).get("sessionsown")
    listed_sessions = result.get("drain", {}).get("ng_calls_after_bye")
    if type(final_sessions) is not int or final_sessions < 0:
        raise ValueError("estatística final de sessões locais indisponível")

    requests, replies = defaultdict(set), defaultdict(set)
    request_counts, reply_counts = Counter(), Counter()
    all_requests = []
    log = directory / "rtpengine.log"
    with log.open(encoding="utf-8", errors="strict") as stream:
        for line in stream:
            if not (match := WIRE.match(line)):
                continue
            command = match["command"]
            if match["action"] == "Received command":
                all_requests.append(float(match["epoch"]))
                seen = requests
            else:
                seen = replies
            if match["call"]:
                seen[command].add(match["call"])
                counts = request_counts if seen is requests else reply_counts
                counts[command] += 1

    answered = requests["offer"] & requests["answer"] & replies["answer"]
    without_delete = answered - requests["delete"]
    all_requests.sort()
    longest_gap = max(zip(all_requests, all_requests[1:]), key=lambda pair: pair[1] - pair[0], default=None)
    controls = summary.get("controlstatistics", {})
    coverage = {}
    for command in ("offer", "answer", "delete"):
        expected = controls.get(f"total{command}count")
        coverage[command] = {
            "runtime": expected,
            "requests": request_counts[command],
            "replies": reply_counts[command],
            "same_call_ids": requests[command] == replies[command],
            "matches": type(expected) is int and expected >= 0
            and expected == request_counts[command] == reply_counts[command]
            and requests[command] == replies[command],
        }
    log_complete = bool(answered) and all(row["matches"] for row in coverage.values())
    count_matches = (log_complete and type(listed_sessions) is int
                     and listed_sessions == final_sessions == len(without_delete))
    with log.open("rb") as stream:
        log_sha256 = hashlib.file_digest(stream, "sha256").hexdigest()
    return {
        "scope": "correlacao_de_logs_somente_leitura",
        "log_sha256": log_sha256,
        "answered_distinct_calls": len(answered),
        "distinct_delete_requests": len(requests["delete"]),
        "distinct_delete_replies": len(replies["delete"]),
        "answered_without_observed_delete": len(without_delete),
        "retained_calls_listed": listed_sessions,
        "retained_calls_stats": final_sessions,
        "control_count_coverage": coverage,
        "control_log_complete_by_count": log_complete,
        "counts_agree": count_matches,
        "candidate_ids_sha256": hashlib.sha256("\n".join(sorted(without_delete)).encode()).hexdigest(),
        "longest_request_gap": {"start_epoch": longest_gap[0], "end_epoch": longest_gap[1],
                                "seconds": round(longest_gap[1] - longest_gap[0], 6)} if longest_gap else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    try:
        report = audit(args.run)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Trilha NG indisponível: {error}\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
