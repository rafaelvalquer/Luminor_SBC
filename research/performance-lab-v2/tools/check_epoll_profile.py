"""Verifica se a coleta perf ocorreu inteiramente na janela sustentada."""

import argparse
import csv
import json
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("run", type=Path)
    args = parser.parse_args()
    started, ended, rc = (args.profile / "collection.stat").read_text().split()
    started, ended = float(started), float(ended)
    run = json.loads((args.run / "result.json").read_text())
    pid, executable_hash = (args.profile / "process.stat").read_text().split()
    observed = run["system"]["cpu"]["process_pids"].get("rtpengine", [])
    window = run["window"]
    if (rc != "0" or run["classification"] != "PASS"
            or run.get("rtpengine_topology", {}).get("verified") is not True
            or len(observed) != 1 or observed[0][0] != int(pid)
            or executable_hash != run["rtpengine_topology"]["executable_sha256"]
            or not window["start_epoch"] <= started < ended <= window["end_epoch"]
            or not 60 <= ended - started <= 65):
        raise SystemExit("coleta incompleta ou fora da janela, topologia divergente ou rodada não PASS")

    print(f"Coleta sustentada verificada: {ended - started:.3f} s")
    stat = args.profile / "stat.csv"
    if stat.exists():
        counters = {}
        with stat.open(newline="") as stream:
            for row in csv.reader(stream):
                if len(row) < 3 or row[0].startswith("#"):
                    continue
                try:
                    counters[row[2]] = float(row[0])
                except ValueError:
                    continue
        if not {"task-clock", "context-switches", "cpu-migrations"} <= counters.keys():
            raise SystemExit("coleta de contadores de software incompleta")
        for event in ("cycles", "instructions", "cache-misses", "context-switches",
                      "cpu-migrations", "syscalls:sys_enter_epoll_ctl"):
            print(f"{event} = {counters.get(event, 'indisponível')}")
        if counters.get("cycles") and "instructions" in counters:
            print(f"IPC = {counters['instructions'] / counters['cycles']:.4f}")
    elif not (args.profile / "perf.data").stat().st_size:
        raise SystemExit("perf.data vazio")


if __name__ == "__main__":
    main()
