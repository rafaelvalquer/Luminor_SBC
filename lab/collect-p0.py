"""Collect a read-only host and engine baseline on the Debian P0 SBC."""

import argparse
import os
from pathlib import Path
import shutil
import subprocess
from datetime import datetime, timezone


INVENTORY = {
    "kernel": ["uname", "-a"],
    "cpu": ["lscpu"],
    "virtualization": ["systemd-detect-virt"],
    "packages": ["dpkg-query", "-W", "opensips", "opensips-rtpengine-module", "rtpengine-daemon", "sysstat"],
    "listeners": ["ss", "-lntu"],
    "interfaces": ["ip", "-brief", "address"],
}


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def collect_inventory(directory, environment):
    for name, command in INVENTORY.items():
        with (directory / f"{name}.txt").open("x", encoding="utf-8") as output:
            try:
                result = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT,
                                        env=environment, timeout=15, check=False)
                output.write(f"# exit_status={result.returncode}\n")
            except (OSError, subprocess.TimeoutExpired) as exc:
                output.write(f"# unavailable: {exc}\n")


def collect_metrics(directory, interval, count, environment):
    with (
        (directory / "host-sar.txt").open("x", encoding="utf-8") as host_output,
        (directory / "engines-pidstat.txt").open("x", encoding="utf-8") as engine_output,
    ):
        samples = [str(interval), str(count)]
        with subprocess.Popen(
            ["sar", "-u", "-r", "-n", "DEV", *samples],
            stdout=host_output, stderr=subprocess.STDOUT, env=environment,
        ) as host:
            try:
                with subprocess.Popen(
                    ["pidstat", "-u", "-r", "-C", "^(opensips|rtpengine)$", *samples],
                    stdout=engine_output, stderr=subprocess.STDOUT, env=environment,
                ) as engines:
                    try:
                        engine_status = engines.wait()
                        host_status = host.wait()
                    except BaseException:
                        engines.terminate()
                        raise
            finally:
                if host.poll() is None:
                    host.terminate()
        return host_status, engine_status


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True, help="new evidence directory")
    parser.add_argument("--interval", type=int, default=1, help="seconds between samples")
    parser.add_argument("--count", type=int, default=30, help="samples per collector")
    parser.add_argument("--scenario", required=True, help="scenario label, e.g. idle or pcma-1call")
    args = parser.parse_args()
    if args.interval < 1 or args.count < 1:
        parser.error("--interval and --count must be positive")
    if any(shutil.which(name) is None for name in ("sar", "pidstat")):
        parser.error("install sysstat to provide sar and pidstat")

    environment = dict(os.environ, LC_ALL="C", TZ="UTC")
    try:
        args.out.mkdir(mode=0o700)
        with (args.out / "run.txt").open("x", encoding="utf-8") as run:
            run.write(f"scenario={args.scenario!r}\ninterval_s={args.interval}\nsamples={args.count}\n")
            collect_inventory(args.out, environment)
            run.write(f"sampling_started_utc={utc_now()}\n")
            run.flush()
            print(f"Sampling in {args.out}; start the lab scenario now", flush=True)
            host, engines = collect_metrics(args.out, args.interval, args.count, environment)
            run.write(f"sampling_ended_utc={utc_now()}\nsar_exit={host}\npidstat_exit={engines}\n")
    except OSError as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    if host or engines:
        parser.exit(1, "FAIL: collector exited with an error; see the raw reports\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
