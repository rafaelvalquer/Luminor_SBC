#!/usr/bin/env python3
"""Triagem exploratória do tamanho de lote epoll com carga Bridge fixa."""

import argparse
import json
import os
from pathlib import Path
import random
import subprocess

from bridge_bracket import BENCH, PLAN, inspect


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    out = args.output.resolve()
    if not out.is_relative_to(BENCH / "results") or sorted(os.listdir("/sys/class/net")) != ["lo"]:
        parser.error("execute no contêiner isolado com saída em benchmarks/capacity-cps10/results")
    out.mkdir(parents=True, exist_ok=False)
    target, seed = 350, 250012
    order = random.Random(seed).sample([16, 32, 64, 128, 256], 5)
    plan = {**PLAN, "target": target, "seed": seed, "poller_size_order": order,
            "poller_threads": 32, "media_epolls": 1}
    (out / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    env = os.environ.copy()
    for name in ("LUMINOR_RTPENGINE_EXTRA_ARGS", "LUMINOR_RTPENGINE_IO_URING_BUFFERS"):
        env.pop(name, None)
    all_eligible = True
    for size in order:
        name = f"poller-size-{size}"
        path = out / name
        cmd = [
            "bash", str(BENCH / "scripts/local_experiment.sh"), "--machine", "ryzen", "--mode", "bridge",
            "--run-id", name, "--calls", str(target), "--caps", str(plan["caps"]), "--window", str(plan["window"]),
            "--settle", "5", "--shards", "2", "--sbc-cpus", plan["sbc_cpus"], "--gen-cpus", plan["gen_cpus"],
            "--tcpdump-cpu", str(plan["support_cpu"]), "--rtpengine-threads", str(plan["poller_threads"]),
            "--expect-poller-threads", str(plan["poller_threads"]), "--expect-media-epolls", "1",
            "--rtpengine-poller-size", str(size), "--rtp-sample-count", str(plan["rtp_samples"]),
            "--keep-full-pcap", "--strict-measurement", "--exploration", "--out", str(path),
        ]
        with (out / f"{name}.log").open("xb") as log:
            rc = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT).returncode
        summary = inspect(path, target)
        if summary["status"] != "UNAVAILABLE":
            topology = json.loads((path / "result.json").read_bytes()).get("rtpengine_topology", {})
            argument = f"--poller-size={size}"
            if any(argument not in topology.get(phase, {}).get("argv", []) for phase in ("startup", "sustained")):
                summary["reasons"].append("tamanho do lote ausente no argv observado")
            summary["status"] = "PASS_EXPLORATORIO" if rc == 0 and not summary["reasons"] else "REVISAR"
        summary.update(size=size, exit_code=rc)
        (out / f"{name}.audit.json").write_text(json.dumps(summary, indent=2) + "\n")
        print(json.dumps(summary, ensure_ascii=False), flush=True)
        if summary["status"] == "UNAVAILABLE":
            return 1
        all_eligible &= summary["status"] == "PASS_EXPLORATORIO"
    return int(not all_eligible)


if __name__ == "__main__":
    raise SystemExit(main())
