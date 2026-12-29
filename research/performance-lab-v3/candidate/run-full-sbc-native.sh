#!/usr/bin/env bash
# Executa o Perfil F existente em um rootfs descartável no WSL, sem Docker.
set -euo pipefail
umask 077

here=$(cd -- "$(dirname -- "$0")" && pwd)
repo=$(cd -- "$here/../../.." && pwd)
root=$(realpath -e -- "${1:?rootfs preparado}")
runtime=$(realpath -e -- "${2:?runtime selado}")
services=$(realpath -e -- "${3:?binários administrativos}")
console=$(realpath -e -- "${4:?Console compilado e node_modules}")
sipp=$(realpath -e -- "${5:?binário SIPp}")
evidence=$(realpath -m -- "${6:?novo diretório de evidência}")
shift 6
[[ $# == 5 && $EUID == 0 && $root == /var/tmp/luminor-native-perf.*/rootfs ]]
[[ -f $root/.luminor-profile-f-root && -x $root/usr/lib/postgresql/17/bin/pg_ctl ]]
[[ -s ${root%/*}/packages.tsv && -x $root/usr/bin/chromium && -x $root/usr/local/bin/p4-console-browser ]]
[[ -f $console/dist/index.html && -f $console/node_modules/playwright/package.json ]]
[[ -x $sipp && ${evidence%/*} == "${root%/*}" && ! -e $evidence ]]
external=${LUMINOR_NATIVE_EXTERNAL_OBSERVATIONS:-}
[[ -z $external || ( $external == /* && -f $external && -r $external ) ]]
shard_count=${LUMINOR_NATIVE_SHARD_COUNT:-8}
if [[ $shard_count != 4 && $shard_count != 8 ]]; then
    printf '%s\n' 'O Perfil F nativo aceita quatro ou oito shards SIPp.' >&2
    exit 2
fi
if [[ ! $2 =~ ^[1-9][0-9]{0,3}$ ]] || (( $2 % shard_count != 0 )); then
    printf '%s\n' 'As chamadas solicitadas devem ser divisíveis pelo número de shards SIPp.' >&2
    exit 2
fi
udp_diagnostic=${LUMINOR_NATIVE_UDP_STAGE_DIAGNOSTIC:-0}
cdr_nice=${LUMINOR_NATIVE_CDR_NICE:-0}
rc1_ports=${LUMINOR_NATIVE_RC1_PORTS:-0}
rc1_mi=${LUMINOR_NATIVE_RC1_MI_MODULE:-}
sip_order=${LUMINOR_NATIVE_SIP_PROCESS_ORDER_DIAGNOSTIC:-0}
early_ingress=${LUMINOR_NATIVE_CLOCK_EARLY_INGRESS:-0}
sched_diagnostic=${LUMINOR_NATIVE_SCHED_DIAGNOSTIC:-0}
sched_profile=
[[ $rc1_ports == 0 || ( $rc1_ports == 1 && $1 == passthrough_g729 && $4 == 4 &&
   $5 == 10 && $shard_count == 4 && $udp_diagnostic == 0 && -n $external ) ]]
if [[ -n $rc1_mi ]]; then
    if [[ $rc1_ports != 1 || ! (
        ( $2 == 32 && $3 == 30 ) ||
        ( $cdr_nice == 5 && (
            ( ( $2 == 1500 || $2 == 1640 ) && ( $3 == 300 || $3 == 1800 ) ) ||
            ( $2 == 2000 && $3 == 300 && ${LUMINOR_DOCKER_RTP_SAMPLE_PACKETS:-} == 2000000 )
        ) )
    ) ]]; then
        printf '%s\n' 'MI RC.1: c32/30 s, c1500/c1640 por 300/1800 s ou c2000/300 s com teto de dois milhões; cargas com CDR nice 5.' >&2
        exit 2
    fi
    rc1_mi=$(realpath -e -- "$rc1_mi")
    [[ -f $rc1_mi && ${rc1_mi##*/} == mi_datagram.so ]]
fi
if [[ $sip_order != 0 && ! ( $sip_order == 1 && $rc1_ports == 1 && -n $rc1_mi &&
    $1 == passthrough_g729 && $2 == 32 && $3 == 30 && $4 == 4 && $5 == 10 && $shard_count == 4 &&
    $udp_diagnostic == 0 && -n $external ) ]]; then
    printf '%s\n' 'O diagnóstico de ordem SIP/NG nativo aceita apenas G.729 RC.1 selada c32/30 s a 10 CAPS.' >&2
    exit 2
fi
if [[ $early_ingress == passive-c2000 ]]; then
    if [[ $rc1_ports != 1 || $2 != 2000 || $3 != 300 || $cdr_nice != 5 || $sip_order != 0 ||
        -z $rc1_mi || -z $external || ${LUMINOR_DOCKER_RTP_SAMPLE_PACKETS:-} != 2000000 ]]; then
        printf '%s\n' 'O tap passivo exige G.729 RC.1 c2000/300 s, CDR nice 5, MI selada e 2 milhões de pacotes por recorte.' >&2
        exit 2
    fi
    if ! printf '%s  %s\n' 'e69da45f00689508dcab569fc2888eebcd2a66a5e2a05a50e7a030adc42a67b2' \
        "$rc1_mi" | sha256sum --strict --check --status -; then
        printf '%s\n' 'O módulo MI diverge do insumo selado do c2000.' >&2
        exit 2
    fi
elif [[ $early_ingress != 0 && ! ( $early_ingress == 1 && $sip_order == 1 && $cdr_nice == 5 ) ]]; then
    printf '%s\n' 'O tap antecipado exige o diagnóstico SIP/NG G.729 RC.1 selado com CDR nice 5.' >&2
    exit 2
fi
rc1_first_port=24000
rc1_last_port=31503
if [[ $rc1_ports == 1 ]] && (( $2 > 1500 )); then
    [[ -n $rc1_mi ]] || { echo 'A RC.1 expandida exige admissão selada.' >&2; exit 2; }
    case "$2" in
        1640) rc1_last_port=32207 ;;
        2000) rc1_first_port=22400; rc1_last_port=32399 ;;
        *) echo 'Patamar RC.1 expandido sem plano de portas.' >&2; exit 2 ;;
    esac
fi
if [[ $cdr_nice != 0 ]] &&
   [[ $cdr_nice != 5 || $1 != passthrough_g729 || $4 != 4 || $5 != 10 || $udp_diagnostic != 0 || -z $external ]]; then
    printf '%s\n' 'O ajuste de prioridade CDR exige G.729 4×1 a 10 CAPS, sem sonda e com observação externa.' >&2
    exit 2
fi
[[ $udp_diagnostic == 0 || $udp_diagnostic == 1 ]]
if [[ $sched_diagnostic != 0 ]]; then
    if [[ $sched_diagnostic != 1 || $early_ingress != passive-c2000 ]]; then
        printf '%s\n' 'O tracefs nativo opt-in exige o perfil passivo G.729 RC.1 c2000/300 s selado.' >&2
        exit 2
    fi
    sched_profile=g729-c2000
fi
diagnostic_env=(LUMINOR_DOCKER_UDP_STAGE_DIAGNOSTIC=0 LUMINOR_DOCKER_UDP_STAGE_RECORDS=
    LUMINOR_DOCKER_SCHED_DIAGNOSTIC=0 LUMINOR_DOCKER_SCHED_RTP_SAMPLE=0 LUMINOR_DOCKER_SCHED_CPU_OCCUPANCY=0)
if [[ $udp_diagnostic == 1 ]]; then
    if [[ $4 != 4 || $5 != 10 || -z $external ||
        ( ! ( $1 == bridge && $2 == 32 && $3 == 30 ) &&
          ! ( $1 == passthrough_g729 && ( ( $2 == 32 && $3 == 30 ) || ( $2 == 640 && $3 == 90 ) ) ) ) ]]; then
        printf '%s\n' 'A sonda UDP nativa exige 4×1 a 10 CAPS com observação externa. Use Bridge c32/30 s ou G.729 c32/30 s ou c640/90 s.' >&2
        exit 2
    fi
    diagnostic_env=(LUMINOR_DOCKER_UDP_STAGE_DIAGNOSTIC=1 LUMINOR_DOCKER_UDP_STAGE_RECORDS=131072
        LUMINOR_DOCKER_SCHED_DIAGNOSTIC=1 LUMINOR_DOCKER_SCHED_RTP_SAMPLE=1 LUMINOR_DOCKER_SCHED_CPU_OCCUPANCY=1)
elif [[ -n $sched_profile ]]; then
    diagnostic_env=(LUMINOR_DOCKER_UDP_STAGE_DIAGNOSTIC=0 LUMINOR_DOCKER_UDP_STAGE_RECORDS=
        LUMINOR_DOCKER_SCHED_DIAGNOSTIC=1 LUMINOR_DOCKER_SCHED_RTP_SAMPLE=1 LUMINOR_DOCKER_SCHED_CPU_OCCUPANCY=1)
fi

if [[ -z ${LUMINOR_NATIVE_PARENT_NET:-} ]]; then
    exec flock -n -o /dev/shm/luminor-native-profile-f.lock \
        env LUMINOR_NATIVE_PARENT_NET="$(readlink /proc/self/ns/net)" \
        unshare --mount --propagation private --net -- "$BASH" "$0" \
        "$root" "$runtime" "$services" "$console" "$sipp" "$evidence" "$@"
fi
[[ $(readlink /proc/self/ns/net) != "$LUMINOR_NATIVE_PARENT_NET" ]]
[[ $(ip -o link show | awk -F': ' '{print $2}') == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
if [[ $rc1_ports == 1 ]]; then
    read -r ephemeral_min ephemeral_max < /proc/sys/net/ipv4/ip_local_port_range
    if (( ephemeral_min <= rc1_last_port && ephemeral_max >= rc1_first_port )); then
        printf '%s\n' 'Os pools da RC.1 sobrepõem a faixa efêmera efetiva do namespace.' >&2
        exit 2
    fi
fi
for process in sipp opensips rtpengine qemu-system-x86; do
    if pgrep -x "$process" >/dev/null; then
        printf 'Bancada ocupada por %s\n' "$process" >&2
        exit 2
    fi
done

mkdir -- "$evidence"
printf 'Evidência %s\n' "$evidence"
tr -d '\r' < "$here/docker-isolated.sh" > "$evidence/runner.sh"
cp -- "${root%/*}/packages.tsv" "$evidence/native-rootfs-packages.tsv"
{
    printf 'revision %s\n' "${LUMINOR_NATIVE_REVISION:-unavailable}"
    printf 'rootfs_packages_sha256 %s\n' "$(sha256sum "$evidence/native-rootfs-packages.tsv" | cut -d ' ' -f 1)"
    printf 'udp_stage_diagnostic %s\n' "$udp_diagnostic"
    if [[ -n $sched_profile ]]; then printf 'sched_diagnostic_profile %s\n' "$sched_profile"; fi
    if [[ $early_ingress == passive-c2000 ]]; then
        printf 'clock_control_tap ETH_P_ALL\nclock_control_profile passive-c2000\n'
    elif [[ $sip_order == 1 ]]; then
        if [[ $early_ingress == 1 ]]; then
            printf 'clock_control_tap ETH_P_ALL\n'
        else
            printf 'clock_control_tap ETH_P_IP\n'
        fi
    fi
    if [[ $shard_count != 8 ]]; then printf 'shard_count %s\n' "$shard_count"; fi
    if [[ $cdr_nice != 0 ]]; then printf 'cdr_nice %s\n' "$cdr_nice"; fi
    if [[ $rc1_ports == 1 ]]; then
        printf 'rc1_ports %s–%s\n' "$rc1_first_port" "$rc1_last_port"
        printf 'rc1_ephemeral_port_range %s–%s\n' "$ephemeral_min" "$ephemeral_max"
    fi
    if [[ -n $rc1_mi ]]; then
        printf 'rc1_mi_datagram_sha256 %s\n' "$(sha256sum "$rc1_mi" | cut -d ' ' -f 1)"
    fi
    sha256sum "$here/run-full-sbc-native.sh" "$evidence/runner.sh" "$sipp" "$runtime/SHA256SUMS"
    sha256sum "$services"/{admin-bootstrap,cdr-spool,management-api,node-agent}
    sha256sum "$console/dist/index.html" "$console/node_modules/playwright/package.json"
    sha256sum "$repo/research/performance-lab-v3/multi-instance/p4_console_probe.cjs"
    chroot "$root" dpkg-query -W
} > "$evidence/native-inputs.txt"

mount_ro() {
    mount --bind "$1" "$root/$2"
    mount -o remount,bind,ro "$root/$2"
}
# O namespace PID do navegador remonta /proc depois do chroot.
# Torne a raiz descartável um ponto de montagem na montagem privada.
mount --bind "$root" "$root"
mkdir -p "$root"/{repo,runtime,bin-lab,web,modules,browser/probe,evidence,shared,scratch,clock-bin} \
    "$root"/sys/{fs/cgroup,devices/system/cpu} "$root/dev/shm"
install -d -m 0755 "$root/browser" "$root/browser/probe" "$root/modules"
mount_ro "$repo" repo
mount_ro "$runtime" runtime
mount_ro "$services" bin-lab
mount_ro "$console/dist" web
mount_ro "$console/node_modules" modules
touch "$root/browser/probe/p4_console_probe.cjs"
mount_ro "$repo/research/performance-lab-v3/multi-instance/p4_console_probe.cjs" browser/probe/p4_console_probe.cjs
touch "$root/usr/bin/sipp"
mount_ro "$sipp" usr/bin/sipp
chroot "$root" /lib64/ld-linux-x86-64.so.2 --list /usr/bin/sipp > "$evidence/sipp-libraries.txt"
mount_ro /sys/devices/system/cpu sys/devices/system/cpu
mount --bind "$evidence" "$root/evidence"
mount -t tmpfs -o size=512m,mode=1777 tmpfs "$root/tmp"
mount -t tmpfs -o size=160m,mode=1777 tmpfs "$root/dev/shm"
mount -t tmpfs -o size=96m,mode=755 tmpfs "$root/shared"
mount -t tmpfs -o size=1024m,mode=755 tmpfs "$root/scratch"
rc1_mi_guest=
if [[ -n $rc1_mi ]]; then
    rc1_mi_guest=/scratch/mi_datagram.so
    touch "$root$rc1_mi_guest"
    mount_ro "$rc1_mi" "${rc1_mi_guest#/}"
fi
mount -t tmpfs -o size=8m,mode=755 tmpfs "$root/clock-bin"

pg_pid=
monitor_pid=
service_monitor_pid=
trial_pid=
cgroup=
stop_namespace() {
    local parent=$1 attempts=$2 init attempt
    init=$(awk 'NF == 1 {print $1}' "/proc/$parent/task/$parent/children" 2>/dev/null || true)
    if [[ $init =~ ^[1-9][0-9]*$ && $(readlink "/proc/$init/root") == "$root" &&
          $(awk '/^NSpid:/ {print $NF}' "/proc/$init/status") == 1 ]]; then
        kill -TERM "$init" 2>/dev/null || true
        for ((attempt=0; attempt<attempts; attempt++)); do
            kill -0 "$parent" 2>/dev/null || break
            sleep .2
        done
    fi
    kill -KILL "$parent" 2>/dev/null || true
    wait "$parent" 2>/dev/null || true
}
cleanup() {
    if [[ -n $service_monitor_pid ]]; then
        kill -TERM "$service_monitor_pid" 2>/dev/null || true
        wait "$service_monitor_pid" 2>/dev/null || true
    fi
    if [[ -n $monitor_pid ]]; then
        kill -TERM "$monitor_pid" 2>/dev/null || true
        wait "$monitor_pid" 2>/dev/null || true
    fi
    if [[ -n $trial_pid ]]; then
        stop_namespace "$trial_pid" 150
        if [[ ! -d $evidence/bridge && -d $root/scratch/bridge ]]; then
            cp -a -- "$root/scratch/bridge" "$evidence/bridge-partial" ||
                printf 'Cópia do scratch interrompida.\n' >> "$evidence/invalidated-host-observation.txt"
        fi
    fi
    if [[ -n $external ]]; then
        cp -- "$external" "$evidence/native-external-host-observations.tsv" ||
            printf 'Falha ao preservar a observação externa.\n' >&2
    fi
    if [[ -n $pg_pid ]]; then stop_namespace "$pg_pid" 25; fi
    if [[ -n $cgroup ]]; then
        for group in "$cgroup/postgres" "$cgroup/sbc" "$cgroup"; do
            if [[ -d $group ]]; then rmdir -- "$group"; fi
        done
    fi
}
trap cleanup EXIT
cgroup=$(mktemp -d /sys/fs/cgroup/luminor-native-profile-f.XXXXXXXX)
printf '+cpuset +cpu +memory\n' > "$cgroup/cgroup.subtree_control"
mkdir "$cgroup/postgres" "$cgroup/sbc"
postgres_cpus=4
sbc_cpus=6,8,10,12,14,16,18,20,22,24,26,28,30
printf '%s\n' "$postgres_cpus" > "$cgroup/postgres/cpuset.cpus"
printf '%s\n' "$sbc_cpus" > "$cgroup/sbc/cpuset.cpus"

enter() {
    local role=$1 cpus=$2
    shift 2
    printf '%s\n' "$BASHPID" > "$cgroup/$role/cgroup.procs"
    exec taskset -c "$cpus" unshare --cgroup --mount --propagation private --pid --fork --kill-child \
        "--mount-proc=$root/proc" /bin/bash -ec '
            root=$1
            shift
            mount -t cgroup2 -o ro none "$root/sys/fs/cgroup"
            exec chroot "$root" "$@"
        ' profile-f "$root" "$@"
}

taskset -c 2 bash "$here/sample-native-lab.sh" > "$evidence/native-host-observations.tsv" 2> "$evidence/native-host-monitor.log" &
monitor_pid=$!
for ((attempt=0; attempt<50; attempt++)); do
    [[ -s $evidence/native-host-observations.tsv ]] && break
    kill -0 "$monitor_pid" 2>/dev/null || break
    sleep .1
done
if ! awk -F '\t' 'NR == 1 && $2 == "quiet" && $3 == "" {ready=1} END {exit !ready}' \
    "$evidence/native-host-observations.tsv" || ! kill -0 "$monitor_pid" 2>/dev/null; then
    printf 'O preflight de concorrência não confirmou uma bancada livre.\n' \
        | tee "$evidence/invalidated-host-observation.txt" >&2
    exit 2
fi
enter postgres "$postgres_cpus" env PATH=/usr/lib/postgresql/17/bin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    sh -ec 'tr -d "\r" < /repo/research/performance-lab-v3/multi-instance/p4_inventory_postgres.sh > /tmp/p4-pg.sh
        exec sh /tmp/p4-pg.sh /repo/database/migrations /bin-lab/admin-bootstrap' \
    > "$evidence/postgres-provision.log" 2>&1 &
pg_pid=$!
for ((attempt=0; attempt<90; attempt++)); do
    [[ -f $root/shared/ready ]] && break
    kill -0 "$pg_pid"
    sleep 1
done
[[ -f $root/shared/ready ]]
kill -0 "$monitor_pid"
{
    for resource in cpuset.cpus.effective cpu.max cpu.stat memory.max memory.current memory.events; do
        printf '%s\n' "$resource"
        cat "$cgroup/postgres/$resource"
    done
} > "$evidence/postgres-resources-sample.txt"
if [[ $1 == passthrough_g729 && ( $udp_diagnostic == 1 || -n $sched_profile ) ]]; then
    service_sampler="$here/sample-native-g729-service-tids.py"
    sha256sum -- "$service_sampler" > "$evidence/native-service-tids-sampler.sha256"
    taskset -c 2 python3 -Bu "$service_sampler" "$cgroup/sbc" "$root" \
        > "$evidence/native-service-tids.jsonl" 2> "$evidence/native-service-tids.log" &
    service_monitor_pid=$!
    for ((attempt=0; attempt<35; attempt++)); do
        [[ -s $evidence/native-service-tids.jsonl ]] && break
        kill -0 "$service_monitor_pid" 2>/dev/null || break
        sleep .1
    done
    if [[ ! -s $evidence/native-service-tids.jsonl ]] || ! kill -0 "$service_monitor_pid"; then
        printf '%s\n' 'A coleta de TIDs próprios não confirmou prontidão.' >&2
        exit 2
    fi
fi
enter sbc "$sbc_cpus" \
    env LUMINOR_LAB_MACHINE=ryzen-wsl2-native LUMINOR_DOCKER_WIRE=1 LUMINOR_DOCKER_WIRE_FORMAT=gzip \
    LUMINOR_DOCKER_CLOCK_CONTROL=1 LUMINOR_DOCKER_CLOCK_EARLY_INGRESS="$early_ingress" \
    LUMINOR_DOCKER_SCHED_PROFILE="$sched_profile" \
    LUMINOR_DOCKER_P4_FULL=1 LUMINOR_DOCKER_P4_SHARD_COUNT="$shard_count" \
    LUMINOR_DOCKER_P4_RTP_QUIET=1 LUMINOR_DOCKER_P4_SAMPLE_GUARD=1 LUMINOR_DOCKER_WIRE_BUFFER_KIB=131072 \
    LUMINOR_DOCKER_ROTATE_RELAY_CPUS=0 LUMINOR_DOCKER_SIP_PROCESS_ORDER="$sip_order" LUMINOR_DOCKER_NG_DIAGNOSTIC=0 \
    LUMINOR_DOCKER_P4_CDR_NICE="$cdr_nice" LUMINOR_DOCKER_P4_RC1_PORTS="$rc1_ports" \
    LUMINOR_DOCKER_P4_RC1_MI_MODULE="$rc1_mi_guest" "${diagnostic_env[@]}" \
    /bin/bash /evidence/runner.sh "$@" > "$evidence/executor.log" 2>&1 &
trial_pid=$!
trial_status=0
finished=
watch_pids=("$trial_pid" "$monitor_pid")
if [[ -n $service_monitor_pid ]]; then watch_pids+=("$service_monitor_pid"); fi
wait -n -p finished "${watch_pids[@]}" || trial_status=$?
if [[ -n $service_monitor_pid ]] && ! kill -0 "$service_monitor_pid"; then
    service_monitor_pid=
    if [[ ${finished:-} == "$trial_pid" ]]; then trial_pid=; fi
    printf '%s\n' 'A coleta de TIDs próprios encerrou durante o diagnóstico.' \
        | tee "$evidence/invalidated-host-observation.txt" >&2
    exit 2
fi
if [[ ${finished:-} == "$trial_pid" ]]; then trial_pid=; fi
if [[ -n $trial_pid ]] || ! kill -0 "$monitor_pid" || ! bash "$here/sample-native-lab.sh" --check-external ||
   ! awk -F '\t' 'NF {if ($2 != "quiet") invalid=1; count++} END {exit (invalid || count < 2)}' \
    "$evidence/native-host-observations.tsv"; then
    printf 'Observação do host interrompida ou com concorrência. Consulte native-host-observations.tsv.\n' \
        | tee "$evidence/invalidated-host-observation.txt" >&2
    # Após sair o último SIPp, dê aos gravadores tempo limitado para fechar a evidência privada.
    if [[ -n $trial_pid && -f $root/scratch/bridge/traffic-ended ]] &&
       timeout 120 tail --pid="$trial_pid" --sleep-interval=.2 -f /dev/null; then
        wait "$trial_pid" || true
        trial_pid=
    fi
    exit 2
fi
exit "$trial_status"
