#!/bin/bash
set -euo pipefail
umask 077
ulimit -c 0
[[ $# -ge 2 && $# -le 5 && $1 =~ ^[0-9]+$ && $2 =~ ^[0-9]+$ ]]
calls=$1 caps=$2
shm_mib=${3:-32} window=${4:-60} topology=${5:-bridge}
[[ $topology == bridge || $topology == generator ]]
partitions=${LUMINOR_PERF_RYZEN_PARTITIONS:-}
if [[ $partitions ]]; then
    [[ $partitions =~ ^[2-8]$ ]]
    case "$shm_mib" in
        64) ;;
        96|128) [[ $topology == bridge ]] ;;
        *) exit 2 ;;
    esac
else
    [[ $shm_mib == 32 || $shm_mib == 64 ]]
fi
if [[ $window == 1800 ]]; then
    [[ $partitions && $topology == bridge && ${LUMINOR_PERF_RYZEN_CAPTURE_RAM:-0} == 1 ]]
else
    [[ $window == 60 || $window == 300 ]]
fi
export LUMINOR_PERF_SBC_SHM_MIB=$shm_mib
cpu_profile=${LUMINOR_PERF_RYZEN_CPU_PROFILE:-}
if [[ $cpu_profile ]]; then
    profile_topology=bridge
    if [[ $cpu_profile == generator-p5 ]]; then profile_topology=generator; fi
    if [[ ! $partitions || $window != 60 || $topology != "$profile_topology" ||
          ${LUMINOR_PERF_RYZEN_SBC_CPUS+x} || ${LUMINOR_PERF_RYZEN_GENERATOR_CPUS+x} ]]; then
        echo "FAIL_RESOURCE_LIMIT perfil de CPU exige topologia $profile_topology particionada de 60 s e afinidade definida pelo perfil" >&2
        exit 2
    fi
else
    sbc_cpus=${LUMINOR_PERF_RYZEN_SBC_CPUS:-16,18}
    case "$sbc_cpus" in
        16|16,18|16,18,24,26) ;;
        16,18,28,30) [[ $partitions && $topology == bridge ]] ;;
        0,2,4,6,16,18,28,30) [[ $partitions && $topology == bridge ]] ;;
        *) echo "Afinidade do SBC fora da matriz Ryzen" >&2; exit 2 ;;
    esac
    generator_cpus=${LUMINOR_PERF_RYZEN_GENERATOR_CPUS:-20,22}
    case "$generator_cpus" in
        20,22) ;;
        20,22,24,26) [[ $partitions && $sbc_cpus != 16,18,24,26 ]] ;;
        12,14,20,22,24,26) [[ $partitions && $sbc_cpus != 16,18,24,26 ]] ;;
        *) echo "Afinidade do gerador fora da matriz Ryzen" >&2; exit 2 ;;
    esac
fi
[[ ${LUMINOR_PERF_CONTAINER:-} == 1 && -f /.dockerenv && $(ip -o link show | wc -l) -eq 1 ]]
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
check_affinity() {
    local expected=$1 actual
    actual=$(taskset -c "$expected" awk '/^Cpus_allowed_list:/ { print $2 }' /proc/self/status)
    if [[ $actual != "$expected" ]]; then
        echo "FAIL_RESOURCE_LIMIT afinidade efetiva $actual divergiu de $expected" >&2
        return 1
    fi
}
if [[ ! $cpu_profile ]]; then
    if [[ $sbc_cpus == 0,2,4,6,16,18,28,30 ]]; then
        [[ $generator_cpus == 12,14,20,22,24,26 ]]
    fi
    check_affinity "$generator_cpus"
    if [[ $topology == bridge ]]; then
        check_affinity "$sbc_cpus"
        if [[ $partitions ]]; then
            read -r -a benchmark_cpus <<< "${sbc_cpus//,/ } ${generator_cpus//,/ }"
            declare -A sibling_groups=()
            for cpu in "${benchmark_cpus[@]}"; do
                siblings=$(<"/sys/devices/system/cpu/cpu$cpu/topology/thread_siblings_list")
                if [[ ! $siblings || ${sibling_groups[$siblings]:-} ]]; then
                    echo "FAIL_RESOURCE_LIMIT CPUs compartilham núcleo na topologia exposta" >&2
                    exit 2
                fi
                sibling_groups[$siblings]=1
            done
        fi
    fi
fi
[[ -d /reservation ]]
exec 9>/reservation/bridge.lock
flock -n -E 75 9
export PATH=/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin
mkdir -m 700 /evidence /tmp/luminor-25375d0-runtime
cd /evidence
tar -xf /bundle/scripts.tar
if [[ $cpu_profile ]]; then
    if [[ $(uname -r) != *microsoft-standard-WSL2* ]]; then
        echo "FAIL_RESOURCE_LIMIT perfil de CPU exige o kernel WSL2 observado" >&2
        exit 2
    fi
    selected=$(python3 -B lab/performance/ryzen_affinity.py "$cpu_profile")
    read -r generator_cpus sbc_cpus <<< "$selected"
    check_affinity "$generator_cpus"
    if [[ $topology == bridge ]]; then check_affinity "$sbc_cpus"; fi
fi
cp /runtime/opensips-example.cfg /tmp/luminor-25375d0-runtime/
cp -a /runtime/bin /runtime/modules /runtime/lib /tmp/luminor-25375d0-runtime/
for script in routed_sbc.sh routed_hold.sh; do tr -d '\015' < /bundle/"$script" > "$script"; done
cp lab/sipp/p0-uac.xml lab/sipp/p0-uas.xml .
budget=(2048 256 256 1024)
if [[ $partitions ]] || ((calls > 496)); then
    budget=(4096 1024 512 1024 ryzen-pcma-sipp373)
    if [[ $topology == bridge ]]; then (( $(ulimit -Sn) >= 4*calls+256 )); fi
    python3 -B lab/performance/hold_plan.py verify-ryzen-sipp /usr/bin/sipp
fi
if ((window == 300)); then
    budget[0]=12288
    budget[1]=2048
fi
node_plan=(node)
if [[ $partitions ]]; then
    node_plan=(node-partitioned "$partitions")
    budget[1]=2048
    budget[0]=${LUMINOR_PERF_RYZEN_CAPTURE_MAX_MIB:-${budget[0]}}
    case "${budget[0]}" in
        4096|6144|12288|24576) ;;
        *) exit 2 ;;
    esac
    python3 -B lab/performance/pcma_shard_plan.py --source /tmp/luminor-25375d0-runtime/opensips-example.cfg \
        --output pcma-shard --calls "$calls" --caps "$caps" --window "$window" \
        --partitions "$partitions" --capture-mib "${budget[0]}"
fi
python3 -B lab/performance/hold_plan.py "${node_plan[@]}" "$calls" "$caps" "$window" "${budget[@]}" > hold-plan.txt
read -r lifetime _ disk_min _ ram_min sbc_port_max _ < hold-plan.txt
disk=$(df -Pk . | awk 'NR==2 {print $4}')
available_ram=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
(( disk >= disk_min && available_ram >= ram_min ))
if [[ ${LUMINOR_PERF_RYZEN_CAPTURE_RAM:-0} == 1 ]]; then
    [[ $partitions && ${LUMINOR_PERF_CAPTURE_SINK:-0} == 0 &&
       ${LUMINOR_PERF_RYZEN_CAPTURE_QUEUE_BATCHES:-8} == 8 &&
       $(findmnt -n -o FSTYPE --mountpoint /capture-ram) == tmpfs ]]
    capture_kib=$((disk_min - budget[1] * 1024))
    tmpfs_kib=$(df -Pk /capture-ram | awk 'NR==2 {print $4}')
    cgroup_bytes=$(python3 -B lab/performance/routed_resource.py effective-memory-limit)
    if ((tmpfs_kib < capture_kib || available_ram < capture_kib + 2*1024**2 ||
        cgroup_bytes < 1024*(capture_kib + 2*1024**2))); then
        echo "FAIL_RESOURCE_LIMIT RAM insuficiente para captura integral em tmpfs" >&2
        exit 2
    fi
    printf '%s\n' "$cgroup_bytes" > capture-memory-max.bytes
    printf '%s\n' "$capture_kib" > capture-ram-budget.kib
fi
ulimit -f "$((disk_min - budget[1]*1024))"
sha256sum /usr/bin/sipp /tmp/luminor-25375d0-runtime/bin/{opensips,rtpengine} /tmp/luminor-25375d0-runtime/opensips-example.cfg > inputs.sha256
uname -r > kernel.txt
cat /sys/fs/cgroup/cpuset.cpus.effective > cpuset.txt
printf 'SBC=%s\nSIPp_e_captura=%s\n' "$sbc_cpus" "$generator_cpus" > affinity.txt
if [[ ! $cpu_profile ]]; then
    IFS=, read -r -a sbc_cpu_list <<< "$sbc_cpus"
    IFS=, read -r -a generator_cpu_list <<< "$generator_cpus"
    for n in "${sbc_cpu_list[@]}" "${generator_cpu_list[@]}"; do cat "/sys/devices/system/cpu/cpu$n/topology/thread_siblings_list"; done > siblings.txt
fi
printf "%s\n" "$shm_mib" > opensips-shm-mib.txt
ip -br addr > network.before
ip addr add 192.168.56.10/32 dev lo
ip addr add 192.168.56.30/32 dev lo
if [[ $topology == bridge ]]; then
    ip addr add 192.168.56.20/32 dev lo
    taskset -c "$sbc_cpus" bash routed_sbc.sh routed hold userspace hostinger "$lifetime" "$sbc_port_max" > sbc.log 2>&1 &
    sbc=$!
    trap 'kill -TERM "$sbc" 2>/dev/null || true; wait "$sbc" || true' EXIT
    for ((attempt=0; attempt<65; attempt++)); do
        if grep -Fxq 'READY SBC' sbc.log; then break; fi
        kill -0 "$sbc"
        sleep .1
    done
    grep -Fxq 'READY SBC' sbc.log
    device=local-bridge
else
    device=lo
fi
taskset -c "$generator_cpus" prlimit --nofile=1024:1024 -- bash routed_hold.sh "$calls" "$caps" "$window" "$device" "${budget[@]}" > bridge.json
if [[ $topology == bridge ]]; then
    python3 -B lab/rtpengine_ng.py list > ng-after.json
fi
python3 - "$calls" "$caps" "$window" "$topology" <<'PY'
import json
import os
import sys
from pathlib import Path
proof = json.loads(Path("bridge.json").read_text())["hold"]
calls, caps, window = map(int, sys.argv[1:4])
topology = sys.argv[4]
if not proof["capture_complete"] or not proof["rtp"] or not proof["rtp"]["valid"]:
    raise SystemExit("Captura ou RTP inválido")
if (not proof["sip"] or proof["sip"]["min_established"] != calls or proof["sip"]["completed"] != calls
        or proof["window_s"] != window):
    raise SystemExit("Patamar SIP incompleto")
pairs = proof["sip"].get("partitions")
partition_count = int(os.environ.get("LUMINOR_PERF_RYZEN_PARTITIONS", "1"))
rates = [(pair["uac"]["caps_observed"], pair["caps_configured"]) for pair in pairs] if pairs else [
    (proof["sip"]["caps_observed"], caps)]
if (len(rates) != partition_count or sum(planned for _, planned in rates) != caps or
        any(abs((observed or 0) / planned - 1) > .01 for observed, planned in rates) or
        proof["uac_status"] or proof["uas_status"]):
    raise SystemExit("Carga ofertada ou SIPp divergiu")
metrics = proof["metrics"]
if not metrics or not metrics["rede"]["udp_delta"] or not metrics["processos"]["processos"]:
    raise SystemExit("Telemetria do patamar incompleta")
events = metrics["cgroup"]["memoria"]["delta_eventos"]
if events is None or any(events.get(name, 0) for name in ("oom", "oom_kill", "oom_group_kill")):
    raise SystemExit("Contadores OOM indisponíveis ou acima de zero")
if calls > 496 or partition_count > 1:
    processes = {}
    for line in Path("samples.jsonl").read_text().splitlines():
        for proc in json.loads(line)["processes"]:
            if proc["comm"] == "sipp" and proc["highest_fd"] is not None:
                key = proc["pid"], proc["start_ticks"]
                processes[key] = max(processes.get(key, -1), proc["highest_fd"])
    if len(processes) != 2 * partition_count or not all(
            calls // partition_count - 1 <= fd < 992 for fd in processes.values()):
        raise SystemExit("Faltou amostra dos endpoints ativos ou a reserva de descritores foi consumida")
    Path("sipp-fd-peak.json").write_text(json.dumps(sorted(processes.values())) + "\n")
if topology == "bridge":
    if os.environ.get("LUMINOR_PERF_SAMPLE_WORKERS") == "1":
        workers = (metrics.get("workers") or {}).get("threads", [])
        engines = {"opensips", "rtpengine"}
        expected = {(p["nome"], p["pid"]) for p in metrics["processos"]["processos"]
                    if p["nome"] in engines and p["observado_em_toda_a_janela"]}
        leaders = {(row["engine"], row["pid"]) for row in workers if row["pid"] == row["tid"]}
        if {engine for engine, _ in expected} != engines or not expected <= leaders:
            raise SystemExit("Amostragem de workers não cobre os dois processos de engine")
    if json.loads(Path("ng-after.json").read_text())["calls"]:
        raise SystemExit("Sessões NG residuais")
    log = Path("sip.log").read_text(encoding="utf-8")
    if any(token in log for token in ("free shm memory", "oom for creating RTP relay context")):
        raise SystemExit("OpenSIPS registrou falha de alocação SHM")
PY
if [[ $topology == bridge ]]; then
    kill -TERM "$sbc"
    wait "$sbc"
    trap - EXIT
fi
ss -H -lun > sockets.after
if grep -Eq '192\\.168\\.56\\.(10|20|30):506[0-7]|127\\.0\\.0\\.1:2223' sockets.after; then
    echo "Socket SIP ou NG residual no namespace" >&2
    exit 1
fi
printf "PASS Ryzen %s PCMA %s/%s, %s s\\n" "$topology" "$calls" "$caps" "$window"
