#!/usr/bin/env python3
"""Preparação do SBC e coleta local durante o Bridge em QEMU."""
from argparse import ArgumentParser
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import os
import signal
import sys
import threading
import time

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "benchmarks/capacity-cps10/generator"))
from experiment import compile_sbc_config, digest, save_json, write_profile
import media
import ng
import scenarios
import system_sampler

SBC_CPUS = (16, 18, 20, 22)
QEMU_CPUS = (24, 26, 28, 30)
@dataclass(frozen=True)
class Load:
    expected_calls: int
    call_seconds: float
    settle_seconds: int
    window_seconds: int
    target_caps: int


LOADS = {"c10": Load(142, 5, 5, 60, 2), "c128": Load(480, 12.8, 5, 30, 10)}
DRAIN_PROFILE = "c128-drain"
DRAIN_MS = 160
LOADS[DRAIN_PROFILE] = LOADS["c128"]


def recorded_load(root):
    inputs = json.loads((root / "bridge-inputs.json").read_text())
    profile = inputs.get("load_profile", "c10")
    load = LOADS.get(profile)
    if load is None or any(inputs.get(key) != value for key, value in asdict(load).items()):
        raise ValueError("perfil Bridge VirtIO divergente dos insumos declarados")
    if profile == DRAIN_PROFILE and inputs.get("rtp_quiet_ms") not in (80, DRAIN_MS):
        raise ValueError("intervalo de drenagem RTP divergente dos insumos declarados")
    return profile, load


def prepare(out, stage, runtime, load_profile):
    load = LOADS[load_profile]
    scenarios.write_scenarios(stage, "bridge", load.call_seconds)
    fixture_seconds = load.call_seconds + 15
    quiet_ms = 0
    if load_profile == DRAIN_PROFILE:
        fixture_seconds = load.call_seconds
        quiet_ms = DRAIN_MS
    media.prepare_fixtures(stage, "PCMA", "PCMA", fixture_seconds)
    profile_fields = {}
    if load_profile != "c10":
        profile_fields["load_profile"] = load_profile
        if quiet_ms:
            profile_fields["rtp_quiet_ms"] = quiet_ms
        save_json(stage / "load.json", {
            "load_profile": load_profile, "expected_calls": load.expected_calls,
            "call_ms": round(load.call_seconds * 1000) + quiet_ms,
            "call_period_ms": 1000 // load.target_caps,
        })
    write_profile(out / "profile.json", None)
    compile_sbc_config(ROOT / "engines/opensips/compile-trunks.py", out / "profile.json",
                       out / "opensips.raw.cfg", out / "opensips.cfg", runtime / "modules", False, None)
    save_json(out / "bridge-inputs.json", {
        **asdict(load), **profile_fields,
        "sbc_cpus": SBC_CPUS, "qemu_cpus": QEMU_CPUS,
        "sha256": {name: digest(path) for name, path in {
            "opensips": runtime / "bin/opensips", "rtpengine": runtime / "bin/rtpengine",
            "sipp": Path("/usr/bin/sipp"), "rtpengine.so": runtime / "modules/rtpengine.so",
            **{path.name: path for path in sorted(stage.iterdir())},
        }.items()},
    })


def wait_ng(pid):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        os.kill(pid, 0)
        if ng.ping(timeout=0.3):
            return
        time.sleep(0.1)
    raise RuntimeError("RTPengine não respondeu no loopback")


def sample(out, pids):
    roots = {pid: system_sampler.process_start_ticks(pid) for pid in pids}
    if None in roots.values():
        raise RuntimeError("faltou identidade de um processo SBC")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    sampler = system_sampler.Sampler(out / "sampler.jsonl", SBC_CPUS + QEMU_CPUS,
                                     process_roots=roots, ng_port=2223)
    sampler.start()
    try:
        stop.wait()
    finally:
        sampler.stop()
    if sampler.is_alive():
        raise RuntimeError("amostragem do SBC não encerrou")


def drain(out):
    inventory = ng.list_calls()
    save_json(out / "ng-drain.json", inventory)
    if inventory != {"calls": [], "count": 0, "limit_reached": False}:
        raise RuntimeError("há sessões NG residuais")


def stopped(out):
    online = ng.ping(timeout=0.3)
    save_json(out / "ng-stopped.json", {"listening": online})
    if online:
        raise RuntimeError("listener NG residual")


def main():
    parser = ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    assembly = commands.add_parser("prepare")
    for name in ("out", "stage", "runtime"):
        assembly.add_argument(name, type=Path)
    assembly.add_argument("load_profile", nargs="?", choices=LOADS, default="c10")
    readiness = commands.add_parser("wait-ng")
    readiness.add_argument("pid", type=int)
    observer = commands.add_parser("sample")
    observer.add_argument("out", type=Path)
    observer.add_argument("pids", nargs=2, type=int)
    for name in ("drain", "stopped"):
        commands.add_parser(name).add_argument("out", type=Path)
    options = vars(parser.parse_args())
    action = {"prepare": prepare, "wait-ng": wait_ng, "sample": sample, "drain": drain, "stopped": stopped}
    action[options.pop("command")](**options)


if __name__ == "__main__":
    main()
