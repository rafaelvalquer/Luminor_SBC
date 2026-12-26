#!/usr/bin/env python3
"""Preparação do SBC e coleta local durante o Bridge em QEMU."""
from argparse import ArgumentParser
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
EXPECTED_CALLS = 142
CALL_SECONDS = 5
SETTLE_SECONDS = 5
WINDOW_SECONDS = 60
TARGET_CAPS = 2


def prepare(out, stage, runtime):
    scenarios.write_scenarios(stage, "bridge", CALL_SECONDS)
    media.prepare_fixtures(stage, "PCMA", "PCMA", CALL_SECONDS + 15)
    write_profile(out / "profile.json", None)
    compile_sbc_config(ROOT / "engines/opensips/compile-trunks.py", out / "profile.json",
                       out / "opensips.raw.cfg", out / "opensips.cfg", runtime / "modules", False, None)
    save_json(out / "bridge-inputs.json", {
        "expected_calls": EXPECTED_CALLS, "call_seconds": CALL_SECONDS,
        "settle_seconds": SETTLE_SECONDS, "window_seconds": WINDOW_SECONDS, "target_caps": TARGET_CAPS,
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
