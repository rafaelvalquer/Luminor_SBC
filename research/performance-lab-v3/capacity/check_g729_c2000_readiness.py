#!/usr/bin/env python3
"""Confere a evidência prospectiva antes das subidas G.729 para c2000 e c2400."""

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


def check_artifacts(run, arm, report, revision, *, exploratory_c2000=False):
    calls = 2000 if exploratory_c2000 else 1720
    expected_frames = 10_000 if exploratory_c2000 else EXPECTED_MEDIA_FRAMES
    scope = "p4_rc1_prospective_c2000_exploratory" if exploratory_c2000 else "p4_rc1_prospective_capacity_arm"
    replay_names = ("exploratory-c2000-replay.json",) if exploratory_c2000 else REPLAY_NAMES
    inputs = dict(line.split(maxsplit=1) for line in (run / "native-inputs.txt").read_text().splitlines())
    raw_hash = digest(run / "bridge/result.json")
    manifest = (run / "bridge/manifest.sha256").read_text().splitlines()
    replay_matches = any(
        path.is_file() and not path.is_symlink() and digest(path) == report["replay_sha256"]
        for path in (run / name for name in replay_names)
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
        and report["scope"] == scope
        and (report["requested_calls"], report["duration_s"], report["requested_caps"]) == (calls, 300, 10)
        and report["result_sha256"] == raw_hash
        and f"{raw_hash}  result.json" in manifest
        and replay_matches
        and criteria.keys() == REQUIRED
        and all(value in ("PASS", "FAIL") for value in criteria.values())
        and report["status"] == expected_status
        and report["capacity_eligible"] is (expected_status == "PASS" and not exploratory_c2000)
        and criteria["console_login_sampled"] == "PASS"
        and criteria["sipp_application_receive"] == "PASS"
        and reception.get("status") == "PASS"
        and reception.get("udp_receive_buffer_errors") == 0
        and reception.get("expected_packets_per_call") == expected_frames
        and receivers.keys() == RECEIVERS
        and all(
            row["status"] == "PASS" and row["packet_count_mismatches"] == 0
            and row["calls"] == row["expected_calls"] > 0
            and row["packets"] == row["calls"] * expected_frames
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


def check_c2400(reference, revision):
    if (not re.fullmatch(r"g729-c2000-w300-4x1-rc1-prospective-cpu6-\d{8}-\d{6}", reference.name)
            or not re.fullmatch(r"[a-f0-9]{40}", revision)):
        raise ValueError("Diretório c2000 ou revisão prospectiva inválida")
    report = json.loads((reference / "exploratory-c2000-adjudication.json").read_bytes())
    if (report["status"] != "PASS" or report["profile"] != PROFILE or report["runtime_revision"] != revision
            or not check_artifacts(reference, "cpu6", report, revision, exploratory_c2000=True)):
        return False
    raw = json.loads((reference / "bridge/result.json").read_bytes())
    parameters = raw["parameters"]
    metrics = raw["metrics_row"]
    if (raw["mode"], raw["machine"], parameters["target_calls"], parameters["window_s"], parameters["caps"]) != (
            "passthrough_g729", "ryzen-wsl2-native", 2000, 300, 10):
        return False
    return (
        raw["window"] == report["measurement_window"]
        and raw["window"]["duration_s"] == 300
        and len(raw["p4"]["daemons"]) == parameters["shard_count"] == 4
        and all(metrics[f"{leg}_active_min"] >= 2000 for leg in ("uac_sbc", "sbc_uas"))
        and metrics["successful_calls"] == sum(raw["schedule"]["calls_per_shard"])
        and metrics["failed_calls"] == 0
        and metrics["ng_calls_after_bye"] == 0
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("isolated_run", type=Path)
    parser.add_argument("revision")
    parser.add_argument("--for-c2400", action="store_true")
    args = parser.parse_args()
    try:
        verify = check_c2400 if args.for_c2400 else check
        ready = verify(args.isolated_run, args.revision)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Evidência do par recusada: {error}\n")
    if not ready:
        target = "c2400" if args.for_c2400 else "c2000"
        parser.exit(1, f"A referência não atende aos critérios de abertura de {target}.\n")
    if args.for_c2400:
        print("PASS: c2000 com 2.000 chamadas nas duas pernas e recepção SIPp exata. c2400 elegível para exploração.")
    else:
        print("PASS: par c1720 vinculado, login coberto nos dois braços, c2000 exploratório liberado.")


if __name__ == "__main__":
    main()
