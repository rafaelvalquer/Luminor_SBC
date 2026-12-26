"""Executa triagem randomizada ou confirmação ABBA no contêiner isolado do Ryzen."""

import argparse
import hashlib
import json
import os
import random
import subprocess
import uuid
from pathlib import Path


SCENARIOS = {
    "control": (32, 1), "a": (16, 1), "b": (8, 1), "c": (4, 1), "d": (2, 1),
    "e": (32, 32), "f": (16, 16), "g": (8, 8), "h": (4, 4), "i": (2, 2),
}
BENCH = Path("/repo/benchmarks/capacity-cps10")


def completed_round(out, run_id):
    data = (out / "result.json").read_bytes()
    manifest = (out / "manifest.sha256").read_text().splitlines()
    result = json.loads(data)
    return (result.get("run_id") == run_id
            and result.get("rtpengine_topology", {}).get("verified") is True
            and f"{hashlib.sha256(data).hexdigest()}  result.json" in manifest)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--seed", type=int, default=25001)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--finalist", choices=tuple(name for name in SCENARIOS if name != "control"),
                        help="executa três blocos ABBA com a configuração selecionada")
    args = parser.parse_args()
    output = args.output.resolve()
    if not output.is_relative_to((BENCH / "results").resolve()):
        parser.error("a saída deve estar em benchmarks/capacity-cps10/results")

    rng = random.Random(args.seed)
    blocks = [rng.sample(list(SCENARIOS), len(SCENARIOS)) for _ in range(3)]
    plan = {"schema": 2, "seed": args.seed, "blocks": blocks, "calls": 1000,
            "caps": 10, "window": 60, "sbc_cpus": "16,18,20,22",
            "gen_cpus": "24,26,28,30", "support_cpu": 14, "rtp_samples": 3}
    if args.finalist:
        # Cada par tem um controle. Dois pares consecutivos formam um ABBA.
        plan["blocks"] = [["control", args.finalist], [args.finalist, "control"]] * 3
        plan["finalist"] = args.finalist
    if not args.resume:
        output.mkdir(parents=True, exist_ok=False)
        (output / "plan.json").write_text(json.dumps(plan, indent=2) + "\n")
    elif json.loads((output / "plan.json").read_text()) != plan:
        parser.error("o plano persistido diverge da programação solicitada")

    for block, order in enumerate(plan["blocks"], 1):
        for scenario in order:
            run_id = f"block{block}-{scenario}"
            out = output / run_id
            if out.exists():
                try:
                    if completed_round(out, run_id):
                        continue
                except (OSError, ValueError):
                    pass
                raise SystemExit(f"artefato parcial ou inválido encontrado: {out}")
            threads, epolls = SCENARIOS[scenario]
            flags = f"--num-threads={threads}"
            if epolls > 1:
                flags += " --poller-per-thread"
            env = dict(os.environ)
            env.pop("LUMINOR_RTPENGINE_EXTRA_ARGS", None)
            env.pop("LUMINOR_RTPENGINE_IO_URING_BUFFERS", None)
            cmd = ["bash", str(BENCH / "scripts/local_experiment.sh"),
                   "--machine", "ryzen", "--mode", "bridge", "--run-id", run_id,
                   "--calls", str(plan["calls"]), "--caps", str(plan["caps"]),
                   "--window", str(plan["window"]), "--shards", "2",
                   "--sbc-cpus", plan["sbc_cpus"], "--gen-cpus", plan["gen_cpus"],
                   "--tcpdump-cpu", str(plan["support_cpu"]), "--keep-full-pcap",
                   "--rtpengine-threads", str(threads), "--rtp-sample-count", str(plan["rtp_samples"]),
                   "--out", str(out)]
            if epolls > 1:
                cmd.append("--rtpengine-poller-per-thread")
            print(f"{run_id} começando ({flags})", flush=True)
            attempt = output / f"{run_id}-{uuid.uuid4().hex[:8]}.log"
            with attempt.open("xb") as log:
                proc = subprocess.run(cmd, env=env, stdout=log, stderr=subprocess.STDOUT)
            if not (out / "result.json").is_file():
                raise SystemExit(f"{run_id} encerrou sem resultado (rc={proc.returncode})")
            result = json.loads((out / "result.json").read_text())
            print(f"{run_id}: {result['classification']} (rc={proc.returncode})", flush=True)
            if not result.get("rtpengine_topology", {}).get("verified"):
                raise SystemExit(f"{run_id}: topologia divergiu. Investigue antes de continuar.")


if __name__ == "__main__":
    main()
