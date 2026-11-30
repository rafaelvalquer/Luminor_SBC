"""Start the P0 SBC in a private lab and keep the engine logs."""

import argparse
from contextlib import ExitStack
from ipaddress import IPv4Address
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

import rtpengine_ng


ROOT = Path(__file__).resolve().parents[1]


def listeners_for(transport):
    options = {"udp": "-lun", "tcp": "-ltn", "tls": "-ltn"}
    output = subprocess.check_output(["ss", "-H", options[transport]], text=True, timeout=5)
    return {line.split()[-2] for line in output.splitlines() if line.strip()}


def wait_for_listener(process, address, transport, name):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{name} exited with status {process.returncode}; inspect its log")
        if address in listeners_for(transport):
            return
        time.sleep(0.25)
    raise RuntimeError(f"{name} did not open {address}; inspect its log")


def wait_for_media(process):
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"RTPengine exited with status {process.returncode}; inspect its log")
        try:
            rtpengine_ng.request("ping")
            return
        except (OSError, ValueError):
            time.sleep(0.25)
    raise RuntimeError("RTPengine did not answer the NG ping; inspect its log")


def stop_group(process):
    try:
        os.killpg(process.pid, signal.SIGTERM)
    except ProcessLookupError:
        pass
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        process.wait()


def start_engine(stack, command, log):
    with log.open("xb") as output:
        process = subprocess.Popen(command, stdout=output, stderr=subprocess.STDOUT, start_new_session=True)
    stack.callback(stop_group, process)
    return process


def stop_requested(_signum, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-dir", type=Path, required=True, help="output directory of render-p0.py")
    parser.add_argument("--module-dir", type=Path, required=True, help="directory containing b2b_logic.so")
    parser.add_argument("--logs", type=Path, required=True, help="new directory for logs")
    parser.add_argument("--verify-orphan-expiry", action="store_true", help="lab only: check media expiry after OpenSIPS stops")
    args = parser.parse_args()
    if sys.platform != "linux":
        parser.error("run this launcher on the Linux SBC")

    signal.signal(signal.SIGTERM, stop_requested)
    try:
        topology = (args.config_dir / "topology.env").read_text(encoding="utf-8")
        values = dict(line.split("=", 1) for line in topology.splitlines() if line.strip())
        sbc = IPv4Address(values["P0_SBC"])
        ng = f"{rtpengine_ng.NG_HOST}:{rtpengine_ng.NG_PORT}"
        config = (args.config_dir / "opensips.cfg").read_text(encoding="utf-8")
        sip = [
            (transport, f"{sbc}:{port}")
            for transport, port in (("udp", 5060), ("tcp", 5060), ("tls", 5061))
            if f"socket={transport}:{sbc}:{port}" in config.splitlines()
        ]
        if not sip:
            raise ValueError("no SIP listener matching topology.env in opensips.cfg")
        for transport, expected in [("udp", ng), *sip]:
            port = expected.rsplit(":", 1)[1]
            occupied = {expected, f"0.0.0.0:{port}", f"*:{port}", f"[::]:{port}"}
            if occupied & listeners_for(transport):
                raise ValueError(f"{transport.upper()} port is already in use for {expected}")

        modules = args.module_dir.resolve(strict=True)
        if not re.fullmatch(r"/[A-Za-z0-9_./+ -]+", str(modules)):
            raise ValueError("unsupported module directory path")
        if not (modules / "b2b_logic.so").is_file():
            raise ValueError("b2b_logic.so not found in the module directory")

        media_config = (args.config_dir / "rtpengine.conf").resolve(strict=True)
        args.logs.mkdir(mode=0o700)
        runtime_config = (args.logs / "opensips-runtime.cfg").resolve()
        with runtime_config.open("x", encoding="utf-8") as output:
            output.write(f'mpath="{modules}/"\n{config}')
        with (args.logs / "opensips-check.log").open("xb") as output:
            subprocess.run(
                ["opensips", "-C", "-f", str(runtime_config)],
                stdout=output, stderr=subprocess.STDOUT, timeout=30, check=True,
            )

        with ExitStack() as engines:
            media = start_engine(
                engines, [sys.executable, "-B", str(ROOT / "installer/rtpengine-runtime.py"), str(media_config)],
                args.logs / "rtpengine.log",
            )
            wait_for_media(media)
            signaling = start_engine(
                engines, ["opensips", "-F", "-f", str(runtime_config)],
                args.logs / "opensips.log",
            )
            for transport, address in sip:
                wait_for_listener(signaling, address, transport, "OpenSIPS")
            signaling_addresses = ", ".join(f"{transport}:{address}" for transport, address in sip)
            print(f"Listeners available: SIP {signaling_addresses}, RTPengine NG {ng}. Press Ctrl+C to stop.",
                  flush=True)
            while media.poll() is None and signaling.poll() is None:
                time.sleep(0.5)
            if args.verify_orphan_expiry and signaling.poll() == 0 and media.poll() is None:
                start = time.monotonic()
                calls = rtpengine_ng.request("list")["calls"]
                if not calls:
                    raise RuntimeError("expected an orphaned RTPengine session after OpenSIPS stopped")
                print(f"Orphaned sessions after OpenSIPS exit: {len(calls)}", flush=True)
                while time.monotonic() - start < 15:
                    if media.poll() is not None:
                        raise RuntimeError("RTPengine exited before session expiry")
                    if not rtpengine_ng.request("list")["calls"]:
                        print(f"PASS: orphaned RTPengine session expired in {time.monotonic() - start:.2f} s",
                              flush=True)
                        return 0
                    time.sleep(0.2)
                raise RuntimeError("RTPengine session did not expire within 15 seconds")
            raise RuntimeError(f"engine exited: OpenSIPS={signaling.poll()}, RTPengine={media.poll()}")
    except KeyboardInterrupt:
        return 0
    except (KeyError, OSError, ValueError, subprocess.SubprocessError, RuntimeError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
