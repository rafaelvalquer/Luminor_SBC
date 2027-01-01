#!/usr/bin/env python3
"""Verifica se o par c1720 corrigido permite abrir a exploração c2000."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
import re

from qualify_g729_monotonic import RECONCILIATION_GATES


PROFILE = "api-affinity-v1"
REPLAY_NAMES = ("prospective-pair-startup-replay.json", "prospective-pair-replay.json")
EXPECTED_MEDIA_FRAMES = 1720 * 50 // 10
RECEIVERS = {f"{role}_{index}" for index in range(4) for role in ("uac", "uas")}
REQUIRED = RECONCILIATION_GATES | {
    "measurement", "topology", "daemon_counters", "raw_order_reconciliable",
    "p95_consistent_across_recuts", "console_login_sampled", "sip_p99_sustained", "sipp_application_receive",
}


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def check_artifacts(run, arm, report, revision):
    inputs = dict(line.split(maxsplit=1) for line in (run / "native-inputs.txt").read_text().splitlines())
    raw_hash = digest(run / "bridge/result.json")
    manifest = (run / "bridge/manifest.sha256").read_text().splitlines()
    replay_matches = any(
        path.is_file() and not path.is_symlink() and digest(path) == report["replay_sha256"]
        for path in (run / name for name in REPLAY_NAMES)
    )
    criteria = report["criteria"]
    reception = report.get("sipp_application_receive", {})
    receivers = reception.get("processes", {})
    expected_status = "PASS" if all(value == "PASS" for value in criteria.values()) else "FAIL"
    return (
        inputs.get("revision") == revision
        and inputs.get("p4_capacity_pair_profile") == PROFILE
        and inputs.get("p4_management_api_arm") == arm
        and inputs.get("p4_console_delay_s") == "148"
        and inputs.get("sipp_receive_stats") == "1"
        and report["arm"] == arm
        and report["scope"] == "p4_rc1_prospective_capacity_arm"
        and (report["requested_calls"], report["duration_s"], report["requested_caps"]) == (1720, 300, 10)
        and report["result_sha256"] == raw_hash
        and f"{raw_hash}  result.json" in manifest
        and replay_matches
        and criteria.keys() == REQUIRED
        and all(value in ("PASS", "FAIL") for value in criteria.values())
        and report["status"] == expected_status
        and report["capacity_eligible"] is (expected_status == "PASS")
        and criteria["console_login_sampled"] == "PASS"
        and criteria["sipp_application_receive"] == "PASS"
        and reception.get("status") == "PASS"
        and reception.get("udp_receive_buffer_errors") == 0
        and reception.get("expected_packets_per_call") == EXPECTED_MEDIA_FRAMES
        and receivers.keys() == RECEIVERS
        and all(
            row["status"] == "PASS" and row["packet_count_mismatches"] == 0
            and row["calls"] == row["expected_calls"] > 0
            and row["packets"] == row["calls"] * EXPECTED_MEDIA_FRAMES
            for row in receivers.values()
        )
        and not any((run / flag).exists() for flag in ("invalidated-host-observation.txt", "docker-control-interrupted.json"))
    )


def check(ready, revision):
    tag = re.fullmatch(r"g729-c1720-w300-4x1-rc1-prospective-cpu6-(\d{8}-\d{6})", ready.name)
    if not tag or not re.fullmatch(r"[a-f0-9]{40}", revision):
        raise ValueError("Diretório ou revisão prospectiva inválida")
    shared = ready.with_name(f"g729-c1720-w300-4x1-rc1-prospective-shared-{tag[1]}")
    verdict = json.loads((ready / "prospective-pair-exact-verdict.json").read_bytes())
    isolated = verdict["isolated"]
    return (
        verdict["scope"] == "p4_rc1_api_affinity_prospective_pair"
        and verdict["profile"] == PROFILE
        and isolated["status"] == "PASS"
        and isolated["capacity_eligible"] is True
        and all(value == "PASS" for value in isolated["criteria"].values())
        and check_artifacts(ready, "cpu6", isolated, revision)
        and check_artifacts(shared, "shared", verdict["control"], revision)
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("isolated_run", type=Path)
    parser.add_argument("revision")
    args = parser.parse_args()
    try:
        ready = check(args.isolated_run, args.revision)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Evidência do par recusada: {error}\n")
    if not ready:
        parser.exit(1, "O par não atende aos critérios de abertura de c2000.\n")
    print("PASS: par c1720 vinculado, login coberto nos dois braços, c2000 exploratório liberado.")


if __name__ == "__main__":
    main()
