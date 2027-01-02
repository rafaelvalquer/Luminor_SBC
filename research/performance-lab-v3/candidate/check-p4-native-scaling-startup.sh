#!/usr/bin/env bash
# Execute com unshare --mount --net --pid --fork em uma bancada autorizada.
set -euo pipefail
[[ $# == 3 && $EUID == 0 && $$ == 1 ]]
root=$(realpath -e -- "$1")
repo=$(realpath -e -- "$2")
runtime=$(realpath -e -- "$3")
[[ $root == /var/tmp/luminor-native-perf.*/rootfs && -f $root/.luminor-profile-f-root ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) ]]
mount --make-rprivate /
mount --bind "$root" "$root"
mount -o remount,bind,ro "$root"
mount --bind "$repo" "$root/repo"
mount -o remount,bind,ro "$root/repo"
mount --bind "$runtime" "$root/runtime"
mount -o remount,bind,ro "$root/runtime"
mount -t proc proc "$root/proc"
mount -t tmpfs -o mode=1777,size=16m tmpfs "$root/tmp"
ip link set lo up
ip addr add 192.168.56.20/32 dev lo

chroot "$root" /usr/bin/env -i PATH=/usr/bin:/bin \
    PYTHONPATH=/repo/benchmarks/capacity-cps10/generator:/repo/research/performance-lab-v3/multi-instance \
    python3 -B - <<'PY'
import json
import os
from pathlib import Path
import subprocess
import sys

from capacity_config import capacity_layout, socket_inode
from experiment import digest, ng, poller_snapshot, rtpengine_extra_args, wait_ping

binary = Path("/runtime/bin/rtpengine")
checksum = digest(binary)
rows = []
for size in (1, 2, 4):
    cpus = (16, 18, 20, 22)[:size]
    daemon, = capacity_layout(list(cpus), 1, 4, shards=4).daemons
    params = rtpengine_extra_args(
        daemon.ng_port, 4, 30, [f"--num-threads={size}"],
        media_ports=(daemon.port_min, daemon.port_max),
    )
    command = ["taskset", "-c", ",".join(map(str, cpus)), str(binary), *params]
    with open("/tmp/relay.log", "w+") as log:
        proc = subprocess.Popen(
            command, stdout=log, stderr=log,
            env={**os.environ, "LD_LIBRARY_PATH": "/runtime/lib:/runtime/modules"},
        )
        try:
            wait_ping(daemon.ng_port, proc)
            if digest(Path(f"/proc/{proc.pid}/exe")) != checksum:
                raise RuntimeError("RTPengine executado difere do binario selado")
            snap = poller_snapshot(proc.pid)
            if snap["io_uring_fds"] or len(snap["pollers"]) != size:
                raise RuntimeError(f"Topologia de pollers inesperada no perfil 1x{size}")
            threads = snap["pollers"] + snap["auxiliary_threads"]
            if any(tuple(thread["cpus"]) != cpus for thread in threads):
                raise RuntimeError(f"Afinidade divergente no perfil 1x{size}")
            socket_inode(proc.pid, daemon.ng_port)
            inventory = ng.list_calls(port=daemon.ng_port)
            if inventory["count"] or inventory["limit_reached"]:
                raise RuntimeError(f"Inventario NG inicial divergente no perfil 1x{size}")
            rows.append({
                "arm": f"1x{size}",
                "cpus": cpus,
                "pollers": len(snap["pollers"]),
                "total_threads": snap["task_count"],
                "ng_ping": True,
                "sessions": inventory["count"],
                "rtp_ports": [daemon.port_min, daemon.port_max],
            })
        except Exception:
            log.seek(0)
            print(log.read(), file=sys.stderr)
            raise
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=4)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                raise
print(json.dumps({"rtpengine_sha256": checksum, "scope": "rtpengine_startup_ng_only", "arms": rows}, indent=2))
PY
