#!/usr/bin/env python3
"""Executa a confirmação P1 em rodadas locais separadas e retomáveis."""

import argparse
import json
from pathlib import Path
import subprocess
import uuid

from audit_epoll_abba import BLOCKS, CALLS, audit, inspect_observed_round
from bridge_bracket import PLAN

RUNNER = Path(__file__).resolve().with_name("run_local_bridge_diagnostic.sh")
LAYOUTS = {"control": "bridge-no-stdin", "f": "f-no-stdin"}


def campaign(runtime, root, pairs, lock_fd=None):
    plan = {**PLAN, "schema": 2, "blocks": BLOCKS, "calls": CALLS, "finalist": "f"}
    plan_path = root / "plan.json"
    if root.exists():
        if json.loads(plan_path.read_bytes()) != plan:
            raise ValueError("Plano persistido diverge da campanha solicitada.")
    else:
        root.mkdir()
        plan_path.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    for pair_no, order in enumerate(BLOCKS[:pairs], 1):
        for arm in order:
            run = root / f"block{pair_no}-{arm}"
            if not run.exists():
                print(f"Iniciando {run.name}", flush=True)
                log_path = root / f"{run.name}-{uuid.uuid4().hex[:8]}.log"
                with log_path.open("xb") as log:
                    completed = subprocess.run(
                        ["bash", str(RUNNER), str(runtime), str(run), LAYOUTS[arm], "c1000"],
                        stdout=log, stderr=subprocess.STDOUT,
                        pass_fds=() if lock_fd is None else (lock_fd,),
                    )
                if completed.returncode != 0:
                    raise ValueError(f"{run.name} encerrou com código {completed.returncode}.")
            check = inspect_observed_round(root, run.name, arm)
            if check["status"] != "PASS_EXPLORATORIO":
                raise ValueError(f"{run.name}: " + "; ".join(check["reasons"]))
            print(f"{run.name}: {check['cpu_single_core_pct']}% de uma CPU", flush=True)

    report = audit(root)
    (root / "abba-audit.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"{report['status']}, {report['eligible_pairs']}/6 pares elegíveis", flush=True)
    if pairs < len(BLOCKS):
        return int(report["eligible_pairs"] < pairs)
    return int(report["status"] != "PASS_GAIN_GATE")


def main():
    import fcntl

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--pairs", type=int, choices=range(1, len(BLOCKS) + 1), default=len(BLOCKS),
                        help="executa até o par indicado sem alterar o plano completo")
    args = parser.parse_args()
    try:
        with Path("/dev/shm/luminor-epoll-abba.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return campaign(args.runtime.resolve(strict=True), args.out.resolve(), args.pairs, lock.fileno())
    except (OSError, ValueError, KeyError) as error:
        parser.exit(1, f"Campanha P1 interrompida: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
