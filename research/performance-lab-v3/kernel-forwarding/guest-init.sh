#!/bin/bash
set -Eeuo pipefail
umask 077
PATH=/usr/sbin:/usr/bin:/sbin:/bin
export PATH
proof=/opt/luminor-proof
out=/evidence
binary=/usr/bin/rtpengine
pids=()

finish() {
    local code=$? pid table
    set +e
    trap - EXIT
    for pid in "${pids[@]}"; do
        kill -TERM "$pid" || code=1
    done
    for pid in "${pids[@]}"; do
        wait "$pid" || code=1
    done
    for table in 43 44; do
        [[ ! -e /proc/rtpengine/$table ]] || code=1
    done
    local verdict=FAIL
    if (( code == 0 )); then verdict=PASS; fi
    if mountpoint -q "$out"; then
        printf '%s\n' "$verdict" > "$out/status.tmp" &&
            mv -- "$out/status.tmp" "$out/status" || verdict=FAIL
        sync
    fi
    printf 'LUMINOR_KERNEL_PROOF=%s\n' "$verdict" > /dev/console
    busybox poweroff -f
}
# A execução avulsa no host ou no contêiner não deve carregar módulos.
[[ $$ == 1 ]] || exit 2
mountpoint -q /proc || mount -t proc proc /proc
grep -Eq '(^| )luminor_kernel_proof=1( |$)' /proc/cmdline || exit 2
trap finish EXIT
mountpoint -q /sys || mount -t sysfs sysfs /sys
mount -t ext4 /dev/vdb "$out"
exec > "$out/guest.log" 2>&1
set -x

# QEMU must expose only loopback. Fail closed before loading or configuring media.
[[ $(ls -1 /sys/class/net) == lo ]]
ip link set lo up
ip -4 addr add 192.0.2.10/32 dev lo
ip -4 addr add 192.0.2.30/32 dev lo
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
ip -brief address show > "$out/interfaces.txt"

uname -a > "$out/kernel.txt"
dpkg-query -W rtpengine-daemon rtpengine-kernel-dkms > "$out/packages.tsv"
modinfo xt_RTPENGINE > "$out/module.txt"
sha256sum -- "$binary" "$(modinfo -n xt_RTPENGINE)" \
    "$proof/rtpengine_ng.py" "$proof/verify-rc2-kernel-flows.py" \
    "$proof/verify_additional_media.py" "$proof/verify_hybrid_reoffer.py" \
    "$proof/verify_kernel_cohort.py" \
    "$proof/verify_kernel_cpu_control.py" \
    "$proof/uac.g729" > "$out/inputs.sha256"
modprobe xt_RTPENGINE
[[ -w /proc/rtpengine/control ]]

for session in reference:43:22230:30000:30099 optimized:44:22231:30100:30199; do
    IFS=: read -r name table ng low high <<< "$session"
    [[ ! -e /proc/rtpengine/$table ]]
    chain="luminor_$table"
    rules=(--config-file=none --table="$table" --nftables-chain="$chain"
           --nftables-base-chain=INPUT --nftables-family=ip)
    "$binary" "${rules[@]}" --nftables-start
    iptables-nft -D INPUT -p udp -j "$chain"
    iptables-nft -A INPUT -p udp --dport "$low:$high" -j "$chain"
    "$binary" "${rules[@]}" --nftables-status
    [[ ! -e /proc/rtpengine/$table ]]
    args=(--config-file=none --foreground --log-stderr --interface=127.0.0.1
          --listen-ng="127.0.0.1:$ng" --port-min="$low" --port-max="$high"
          --delete-delay=0 --table="$table" --nftables-chain= --no-fallback)
    printf '%s\n' "$binary" "${args[@]}" > "$out/$name.argv"
    "$binary" "${args[@]}" > "$out/$name.log" 2>&1 &
    pids+=("$!")
done

PYTHONPATH="$proof" python3 -B - <<'PYTHON'
import time

from rtpengine_ng import exchange

for port in (22230, 22231):
    deadline = time.monotonic() + 15
    while True:
        try:
            if exchange({"command": "ping"}, port=port).get("result") == "pong":
                break
        except OSError:
            pass
        if time.monotonic() >= deadline:
            raise SystemExit(f"NG indisponível na porta {port}")
        time.sleep(0.25)
PYTHON

nft -s list ruleset > "$out/rules-before.txt"
python3 -B "$proof/verify-rc2-kernel-flows.py" "$proof" "$out" > "$out/kernel-flow.json"
python3 -B "$proof/verify_additional_media.py" "$out/pcmu" > "$out/pcmu-console.json"
python3 -B "$proof/verify_additional_media.py" "$out/g729" --codec g729 \
    --g729-fixture "$proof/uac.g729" \
    --g729-sha256 7b8bfbf94c4730cdf8a526119a7b044f521ebbe37d98a520fa19b42a4bf277b4 \
    > "$out/g729-console.json"
python3 -B "$proof/verify_hybrid_reoffer.py" "$out/hybrid-reoffer"
python3 -B "$proof/verify_kernel_cohort.py" "$out/cohort" > "$out/cohort-console.json"
user_args=(--config-file=none --foreground --log-stderr --interface=127.0.0.1
           --listen-ng=127.0.0.1:22232 --port-min=30200 --port-max=30299
           --delete-delay=0 --table=-1 --nftables-chain=)
printf '%s\n' "$binary" "${user_args[@]}" > "$out/userspace.argv"
"$binary" "${user_args[@]}" > "$out/userspace.log" 2>&1 &
user_pid=$!
pids+=("$user_pid")
PYTHONPATH="$proof" python3 -B - <<'PYTHON'
import time
from rtpengine_ng import exchange

deadline = time.monotonic() + 15
while time.monotonic() < deadline:
    try:
        if exchange({"command": "ping"}, port=22232).get("result") == "pong":
            break
    except OSError:
        pass
    time.sleep(0.25)
else:
    raise SystemExit("NG userspace indisponível")
PYTHON
python3 -B "$proof/verify_kernel_cpu_control.py" "$out/cpu-control" "${pids[0]}" "$user_pid" \
    > "$out/cpu-control-console.json"
if [[ -d /opt/luminor-sip ]]; then
    for address in 192.168.56.10 192.168.56.11 192.168.56.12 192.168.56.20                    192.168.56.30 192.168.56.31 192.168.56.32; do
        ip -4 addr add "$address/32" dev lo
    done
    sip=/opt/luminor-sip
    PYTHONPATH="$proof:$sip/lab" \
        python3 -B "$sip/research/performance-lab-v3/kernel-forwarding/verify_kernel_sip.py" "$sip" "$out/sip" \
            --mixed --g729-fixture "$proof/uac.g729" \
            --g729-sha256 7b8bfbf94c4730cdf8a526119a7b044f521ebbe37d98a520fa19b42a4bf277b4
fi
python3 -B - "${pids[0]}" "${pids[1]}" "$user_pid" > "$out/stats-mappings.json" <<'PYTHON'
import json
from pathlib import Path
import sys

prefix = "/proc/rtpengine/"
results = []
for pid, table in zip(sys.argv[1:], (43, 44, -1), strict=True):
    proc = Path("/proc") / pid
    if (proc / "exe").resolve(strict=True) != Path("/usr/bin/rtpengine"):
        raise ValueError("processo de coleta não é o daemon da fixture")
    regions = []
    for line in (proc / "maps").read_text().splitlines():
        fields = line.split(maxsplit=5)
        if len(fields) != 6 or not fields[5].startswith(prefix):
            continue
        addresses, access, _, _, _, name = fields
        low, high = (int(part, 16) for part in addresses.split("-", maxsplit=1))
        if table < 0 or name != f"{prefix}{table}/control" or access != "rw-s" or high <= low:
            raise ValueError(f"mapeamento inesperado de controle para tabela {table}")
        regions.append(high - low)
    if table >= 0 and not regions:
        raise ValueError(f"tabela {table} sem memória compartilhada")
    results.append({"table": table, "shared_control_mappings": len(regions), "mapped_bytes": sum(regions)})
print(json.dumps({"status": "PASS", "scope": "disposable_guest_rtpengine_statistics_mappings",
                  "capacity_eligible": False, "profiles": results}, indent=2))
PYTHON

nft -s list ruleset > "$out/rules-after.txt"
cmp -- "$out/rules-before.txt" "$out/rules-after.txt"
