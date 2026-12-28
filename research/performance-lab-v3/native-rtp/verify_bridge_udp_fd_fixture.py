#!/usr/bin/env python3
"""Verifica porta, direção e reúso de FD no coletor UDP com o binário da fixture."""

import argparse
import fcntl
import json
import os
from pathlib import Path
import shutil
import subprocess

from audit_bridge_udp_stage import BUFFER_CAPACITY, BUFFER_HEADER, BUFFER_RECORD, event_packets, rtp_id


def verify(out, executable, instrument, tracked, raw_close):
    size = BUFFER_HEADER.size + BUFFER_CAPACITY * BUFFER_RECORD.size
    with os.fdopen(os.memfd_create("luminor-udp-fd-proof", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING), "rb") as memory:
        fd = memory.fileno()
        os.ftruncate(fd, size)
        fcntl.fcntl(fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL)
        env = {key: value for key, value in os.environ.items() if not key.startswith(("LD_", "LUMINOR_UDP_STAGE_"))}
        env.update(LD_PRELOAD=str(instrument), LUMINOR_UDP_STAGE_EXE=str(executable),
                   LUMINOR_UDP_STAGE_MEMFD=str(fd))
        if tracked:
            env["LUMINOR_UDP_STAGE_TRACK_PORTS"] = "1"
        command = [str(executable)]
        if raw_close:
            command.append("--raw-close")
        with (out / "fixture.log").open("xb") as log:
            subprocess.run(command, env=env, pass_fds=(fd,), stdout=log, stderr=subprocess.STDOUT,
                           check=True, timeout=10)
        events_file = out / "events.bin"
        with events_file.open("xb") as artifact:
            shutil.copyfileobj(memory, artifact)
    events, _, buffer = event_packets(events_file)
    port_per_round = {100: 30040, 120: 30041, 130: 30041, 140: 30041, 160: 30041, 170: 30041, 180: 30041}
    port_per_round.update(dict.fromkeys(range(1000, 1064, 2), 30040))
    expected = {(stage, seq + (stage == "recv"), port)
                for seq, port in port_per_round.items() for stage in ("send", "recv")}
    recorded = [(stage, rtp_id(packet)[0], row.local_port)
                for stage, packets in events.items() for packet, row in packets.items()]
    if len(recorded) != len(expected) or set(recorded) != expected:
        extra = sorted(set(recorded) - expected)
        missing = sorted(expected - set(recorded))
        raise ValueError(f"Associação divergente depois do reúso de FD. Extras {extra}. Ausentes {missing}.")
    return {"status": "PASS", "tracks_bound_ports": tracked, "events": len(recorded),
            "raw_close": raw_close, "omitted_out_of_scope_sequences": [110, 111, 150, 151]
            + ([190, 191] if raw_close else []), "buffer": buffer}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--instrument", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--outer-netns", required=True)
    parser.add_argument("--track-bound-ports", action="store_true")
    parser.add_argument("--raw-close", action="store_true", help="exercita fechamento fora da interposição")
    args = parser.parse_args()
    if os.getpid() != 1 or os.readlink("/proc/self/ns/net") == args.outer_netns:
        parser.error("Exige namespaces privados de processos e rede.")
    args.out.mkdir(mode=0o700, exist_ok=False)
    try:
        result = verify(args.out, args.fixture.resolve(strict=True), args.instrument.resolve(strict=True),
                        args.track_bound_ports, args.raw_close)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        result = {"status": "FAIL", "error": str(error), "tracks_bound_ports": args.track_bound_ports,
                  "raw_close": args.raw_close}
    (args.out / "result.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result))
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    raise SystemExit(main())
