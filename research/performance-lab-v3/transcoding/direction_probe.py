"""Aplica a prova direcional RC.2 de 2899e98d ao runtime 3.0 verificado."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib
import os
from pathlib import Path
import subprocess
import sys

RUNTIME_HASHES = {
    "bin/opensips": "29f2d909bf0d4443dd74f71d53913f2881d7866cae97d4376575114327534087",
    "bin/rtpengine": "702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8",
    "modules/tm.so": "dbc686ace98c68f514f649764e37c6748e7ab5d7fa256fde49c4131cc439c025",
    "modules/rtp_relay.so": "54955b07a7f96b5105f97bb2d178a11eaf6a143632fd835fe4ae0c6be3e2e406",
    "modules/b2b_logic.so": "b6d027330e261a94a442193940e1583b80c54c908003d0b0ace6e36f3baa5218",
    "modules/b2b_entities.so": "571684867944acc29dd9d0a6d0260d4642212f4b0bfcb441bdc652a74be3b8f8",
    "modules/rtpengine.so": "bd7c0905ff968eda013a856676ab2d81fd2b45a914dd1f21bc758dd5e11fd116",
}
RUNTIMES = {
    "hostinger": (
        Path("/tmp/luminor-25375d0-runtime"), Path("/tmp/luminor-cps10-gen/sipp"),
        "d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8",
    ),
    "ryzen": (
        Path("/assets"), Path("/usr/bin/sipp"),
        "172f9e32572897911d335bb5e2d926291bd7d91230f100245a6d26f64c215a0d",
    ),
}


def verify_inputs(runner, inputs, runtime, sipp, sipp_sha256):
    checked = {name: runner.digest(runtime / name) for name in RUNTIME_HASHES}
    if runtime.resolve(strict=True) != runtime or checked != RUNTIME_HASHES:
        raise ValueError("runtime do SBC 3.0 divergente")
    if runner.digest(sipp) != sipp_sha256:
        raise ValueError("binário SIPp 3.0 divergente")
    sources = {**runner.SOURCE, **{f"{v}/lib/libbcg729.so.0": h for v, h in runner.LIBRARY.items()}}
    if {name: runner.digest(inputs / name) for name in sources} != sources:
        raise ValueError("mídia ou biblioteca RC.2 divergente")
    return checked


def prepare_network(runner, local, cpus):
    namespace = runner.check_network(local)
    if os.sched_getaffinity(0) != set(cpus[0] + cpus[1]):
        raise ValueError("afinidade do launcher diverge das CPUs reservadas")
    for family in ("-4", "-6"):
        if subprocess.check_output(["ip", family, "route", "show", "table", "all", "default"]).strip():
            raise ValueError("namespace da prova tem rota padrão")
    subprocess.run(["ip", "link", "set", "lo", "up"], check=True)
    address_action = "replace" if local else "add"
    for address in ("192.168.56.10", "192.168.56.20", "192.168.56.30"):
        subprocess.run(["ip", "addr", address_action, f"{address}/32", "dev", "lo"], check=True)
    return namespace


def execute(args):
    sys.path.insert(0, str(args.suite.resolve(strict=True) / "lab/performance"))
    runner = importlib.import_module("rc2_runner")
    direction = importlib.import_module("rc2_direction_probe")
    runtime, sipp, sipp_sha256 = RUNTIMES[args.platform]
    local = args.platform == "ryzen"
    cpus = runner.RYZEN_CPUS if local else runner.NATIVE_CPUS
    hashes = verify_inputs(runner, args.inputs, runtime, sipp, sipp_sha256)
    namespace = prepare_network(runner, local, cpus)
    args.out.mkdir(mode=0o700)
    target = args.out / "piloto.json"
    result = {
        "scope": "coorte direcional no runtime 3.0", "probe_source": "2899e98d",
        "runtime_sha256": hashes, "sipp_sha256": sipp_sha256, "namespace": namespace,
        "platform": args.platform,
        "codec": args.codec, "sentido_g729": args.direction, "engine": args.variant,
        "chamadas": args.calls, "caps_configurados": args.calls, "midia_s": 4,
        "cpus_sbc": list(cpus[0]), "cpus_gerador": list(cpus[1]),
        "started_utc": datetime.now(timezone.utc).isoformat(), "status": "EM_ANDAMENTO",
    }
    runner.save(target, result)
    try:
        encoder = args.direction == "encoder"
        probe = (direction.DirectionProbe(encoder) if args.calls == 1 else
                 direction.DirectionCohortProbe(encoder, args.calls, runner.CHOICES[args.variant][1]))
        result.update(runner.round_run(
            args.out, runtime, args.inputs, args.codec, args.variant,
            args.calls, args.calls, cpus, direction_probe=probe,
        ))
        result["status"] = "PASS_FUNCIONAL"
        if args.calls > 1:
            p99 = result["latencia_interna"]["latency_ms"]["ingress_to_egress"]["p99"]
            result["status"] = "PASS_EXPLORATORIO" if p99 <= 5 else "FAIL_P99_INTERNO"
    except (OSError, RuntimeError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        result.update(status="INVALIDO", motivo=str(exc))
        raise
    finally:
        runner.save(target, result)
    return int(not result["status"].startswith("PASS_"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--suite", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--platform", choices=("ryzen", "hostinger"), default="hostinger")
    parser.add_argument("--codec", choices=("PCMA", "PCMU"), required=True)
    parser.add_argument("--direction", choices=("encoder", "decoder"), required=True)
    parser.add_argument("--variant", choices=("reference", "optimized"), required=True)
    parser.add_argument("--calls", type=int, choices=(1, 10), default=10)
    arguments = parser.parse_args()
    arguments.out = arguments.out.resolve()
    arguments.inputs = arguments.inputs.resolve(strict=True)
    os.umask(0o077)
    raise SystemExit(execute(arguments))
