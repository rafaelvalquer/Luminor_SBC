#!/usr/bin/env bash
# Entry point do contêiner criado com --network none, PID padrão e --cgroupns private.
# Use --cpuset-cpus 16,18,20,22 --memory 1g --pids-limit 512 e limite de tempo externo.
# Monte a revisão em /suite:ro, o bundle em /bundle:ro e a trava Linux em /reservation.
# Preserve /evidence no contêiner encerrado ou em um volume Linux privado.
set -euo pipefail
umask 077
export LC_ALL=C PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

[[ ( $# == 3 || ( $# == 4 && $4 =~ ^(pcmu|g722|g729|opus|tcp-pcma|auto-pcma|sdes-(ingress|egress|both)|standard-(pcmu|g722|opus)|direction-(pcma|pcmu)-(encoder|decoder)-(reference|optimized))$ ) ) && $1 =~ ^(1|3)$ &&
   $2 =~ ^[1-9][0-9]{0,2}$ && $3 =~ ^[1-9][0-9]{0,2}$ ]] || {
    echo "uso: rc2_ryzen.sh <séries 1 ou 3> <chamadas> <CAPS> [codec, standard-<codec> ou direction-<codec>-<sentido>-<engine>]" >&2
    exit 2
}
series=$1 calls=$2 caps=$3
(( calls <= 496 && caps <= calls && calls <= 3*caps ))
mode=${4:-rc2}
case "$mode" in
    rc2) ;;
    standard-*) (( series == 1 && calls >= 2 && calls <= 150 && calls == caps )) ;;
    direction-*) (( series == 1 && calls <= 25 && calls == caps )) ;;
    tcp-pcma) (( series == 1 && calls <= 50 && calls == caps )) ;;
    auto-pcma) (( series == 1 && calls <= 10 && calls == caps )) ;;
    sdes-*) (( series == 1 && calls <= 25 && calls == caps )) ;;
    *) (( series == 1 && calls >= 2 && calls == caps )) ;;
esac
[[ -f /.dockerenv && $(cat /proc/self/cgroup) == 0::/ ]]
[[ $(readlink /proc/self/ns/net) == "$(readlink /proc/1/ns/net)" ]]
[[ $(ip -o link show | wc -l) -eq 1 ]]
ip link show dev lo >/dev/null
[[ -z $(ip -4 route show table all default) && -z $(ip -6 route show table all default) ]]
for mountpoint in /suite /bundle; do
    options=$(findmnt -nr -o OPTIONS --mountpoint "$mountpoint")
    [[ ,$options, == *,ro,* ]]
done
findmnt -n --mountpoint /reservation >/dev/null
exec 9>/reservation/bridge.lock
flock -n -E 75 9

mkdir -p -m 700 /evidence
cd /evidence
[[ ! -e origens.sha256 && ! -e rodadas ]]
memory_bytes=$(python3 -B /suite/lab/performance/routed_resource.py effective-memory-limit)
pids=$(cat /sys/fs/cgroup/pids.max)
[[ $memory_bytes =~ ^[1-9][0-9]{8,9}$ && $pids =~ ^[1-9][0-9]{1,2}$ ]]
(( memory_bytes >= 350*1024*1024 && memory_bytes <= 2*1024*1024*1024 && pids >= 96 && pids <= 512 ))
if [[ $mode == opus || $mode == standard-opus ]] && (( calls > 176 || 2*calls + 160 > pids )); then
    echo "FAIL_RESOURCE_LIMIT orçamento de processos para reprodução PCAP Opus" >&2
    exit 1
fi
ram_kib=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
disk_kib=$(df -Pk . | awk 'NR==2 {print $4}')
file_mib=$((calls/4+16))
if ((file_mib < 32)); then file_mib=32; fi
disk_min_kib=$(((1024 + file_mib*series*8) * 1024))
if ((ram_kib < memory_bytes/1024+1024*1024 || disk_kib < disk_min_kib)); then
    echo "FAIL_RESOURCE_LIMIT RAM ou disco abaixo das reservas do RC.2 Ryzen" >&2
    exit 1
fi
ulimit -f "$((file_mib*1024))"

printf "RAM cgroup=%s bytes\nPIDs cgroup=%s\nDisco=%s KiB\nLimite por arquivo=%s MiB\n" \
    "$memory_bytes" "$pids" "$disk_kib" "$file_mib" > recursos.txt
ip -j link > interfaces-iniciais.json
cat /sys/fs/cgroup/cpuset.cpus.effective > cpuset.txt

archive_hash=$(cat /bundle/archive-sha256.txt)
[[ $archive_hash =~ ^[a-f0-9]{64}$ ]]
printf "%s  %s\n" "$archive_hash" /bundle/paired-runtime.tar.gz | sha256sum -c --strict -
inputs_hash=$(PYTHONPATH=/suite/lab/performance python3 -B -c 'from rc2_report import PRIVATE_INPUTS_SHA256; print(PRIVATE_INPUTS_SHA256)')
printf "%s  %s\n" "$inputs_hash" /bundle/inputs.tar.gz | sha256sum -c --strict -
sha256sum /bundle/{paired-runtime.tar.gz,runtime-sha256sums.txt,runtime-index.json,inputs.tar.gz} > origens.sha256
mkdir -m 700 /tmp/luminor-rc2-ryzen
mkdir -m 700 /tmp/luminor-rc2-ryzen/{runtime,inputs}
tar --no-same-owner -xzf /bundle/paired-runtime.tar.gz -C /tmp/luminor-rc2-ryzen/runtime
(cd /tmp/luminor-rc2-ryzen/runtime; sha256sum -c --strict /bundle/runtime-sha256sums.txt) > runtime-verificado.log
tar --no-same-owner -xzf /bundle/inputs.tar.gz -C /tmp/luminor-rc2-ryzen/inputs
(cd /tmp/luminor-rc2-ryzen/inputs; sha256sum -c --strict SHA256SUMS) > fixtures-verificadas.log

runtime_private=
record_teardown() {
    local status=$?
    trap - EXIT
    ss -H -lun > sockets.after || status=1
    ss -H -ltn >> sockets.after || status=1
    if grep -Eq "192\.168\.56\.(10|20|30):|127\.0\.0\.1:2223([01])?([[:space:]]|$)" sockets.after; then
        echo "Socket SIP ou NG residual no namespace RC.2 Ryzen" >&2
        status=1
    fi
    if [[ $runtime_private ]]; then rmdir -- "$runtime_private" || status=1; fi
    exit "$status"
}
trap record_teardown EXIT

if [[ $mode == sdes-* ]]; then
    [[ $(findmnt -n -o FSTYPE --mountpoint /run) == tmpfs ]]
    runtime_private="/run/luminor-perf-generator-$(python3 -B -c 'import secrets; print(secrets.token_hex(6))')"
    mkdir -m 700 -- "$runtime_private"
    export RUNTIME_DIRECTORY="$runtime_private"
fi
if [[ $mode == sdes-* ]]; then
    options=$(findmnt -nr -o OPTIONS --mountpoint /wheels)
    [[ ,$options, == *,ro,* ]]
    cat > wheels.sha256 <<'HASHES'
b62ce867176a75d03a665bad002af8e6d54644fad99a3c70905c543130e39d93  /wheels/cffi-1.17.1-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
c3702b6d3dd8c7abc1afa565d7e63d53a1d0bd86cdc24edd75470f4de499cfcc  /wheels/pycparser-2.22-py3-none-any.whl
33e3e223102989b71f07e1deeb804170ed53fb4e1b283762eb031bd45bb425d4  /wheels/pylibsrtp-0.12.0-cp39-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
HASHES
    sha256sum -c --strict wheels.sha256 > wheels-verificados.log
    python3 -B -m pip install --no-index --no-deps --no-cache-dir --disable-pip-version-check \
        --target /tmp/luminor-sdes-python \
        /wheels/cffi-1.17.1-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl \
        /wheels/pycparser-2.22-py3-none-any.whl \
        /wheels/pylibsrtp-0.12.0-cp39-abi3-manylinux_2_17_x86_64.manylinux2014_x86_64.whl > wheels-install.log
    export PYTHONPATH=/tmp/luminor-sdes-python
fi

if [[ $mode == pcmu || $mode == g722 || $mode == g729 || $mode == opus ]]; then
    python3 -B -u /suite/lab/performance/pcmu_load.py --docker-ryzen --runtime /bundle/runtime-index.json \
        --inputs /tmp/luminor-rc2-ryzen/inputs --codec "${mode^^}" --chamadas "$calls" --evidencias /evidence/rodadas
    result=rodadas/piloto.json
elif [[ $mode == standard-* ]]; then
    codec=${mode#standard-}
    python3 -B -u /suite/lab/performance/standard_transcoding_load.py --docker-ryzen \
        --runtime /bundle/runtime-index.json --inputs /tmp/luminor-rc2-ryzen/inputs \
        --codec-destino "${codec^^}" --chamadas "$calls" --evidencias /evidence/rodadas
    result=rodadas/piloto.json
elif [[ $mode == tcp-pcma ]]; then
    python3 -B -u /suite/lab/performance/transport_cohort.py --docker-ryzen \
        --runtime /bundle/runtime-index.json --inputs /tmp/luminor-rc2-ryzen/inputs \
        --chamadas "$calls" --evidencias /evidence/rodadas
    result=rodadas/piloto.json
elif [[ $mode == auto-pcma ]]; then
    python3 -B -u /suite/lab/performance/ryzen_auto_probe.py \
        --runtime /bundle/runtime-index.json --inputs /tmp/luminor-rc2-ryzen/inputs \
        --chamadas "$calls" --evidencias /evidence/rodadas
    result=rodadas/piloto.json
elif [[ $mode == sdes-* ]]; then
    python3 -B -u /suite/lab/performance/secure_cohort.py --docker-ryzen \
        --runtime /bundle/runtime-index.json --inputs /tmp/luminor-rc2-ryzen/inputs \
        --perfil "$mode" --chamadas "$calls" --evidencias /evidence/rodadas
    result=rodadas/piloto.json
elif [[ $mode == direction-* ]]; then
    IFS=- read -r _ codec sense engine <<< "$mode"
    python3 -B -u /suite/lab/performance/rc2_direction_probe.py --docker-ryzen \
        --runtime /bundle/runtime-index.json --inputs /tmp/luminor-rc2-ryzen/inputs \
        --codec "${codec^^}" --sentido "$sense" --engine "$engine" --chamadas "$calls" --evidencias /evidence/rodadas
    result=rodadas/piloto.json
else
    python3 -B -u /suite/lab/performance/rc2_runner.py --docker-ryzen --runtime /bundle/runtime-index.json \
        --inputs /tmp/luminor-rc2-ryzen/inputs --series "$series" --calls "$calls" --caps "$caps" --evidencias /evidence/rodadas
    result=rodadas/comparacao.json
fi
sha256sum "$result" > resultado.sha256
