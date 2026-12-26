#!/usr/bin/env bash
# Preserva a rodada Bridge VirtIO em volumes sem espaço para dois PCAPs brutos.
set -euo pipefail
umask 077
[[ $# == 2 && $EUID == 0 ]] || { printf 'Uso (root): %s SAÍDA RUNTIME\n' "$0" >&2; exit 2; }
here=$(cd -- "$(dirname -- "$0")" && pwd)
out=$(realpath -m -- "$1")
runtime=$(realpath -e -- "$2")
mkdir -- "$out"
scratch=$(mktemp -d /dev/shm/luminor-virtio-archive.XXXXXXXX)
printf '%s\n' "$scratch" > "$out/scratch"
run="$scratch/run"
rc=0
bash "$here/run_virtio_probe.sh" "$run" "$runtime" > "$out/launcher.log" 2>&1 || rc=$?
printf '%s\n' "$rc" > "$out/launcher-status"
(cd -- "$run" && sha256sum -c --quiet manifest.sha256)
cadence_rc=0
if python3 -B "$here/audit_virtio_cadence.py" "$run" > "$scratch/cadence.json" 2> "$out/cadence-errors.log"; then
    cp -- "$scratch/cadence.json" "$out/cadence.json"
else
    cadence_rc=$?
fi
printf '%s\n' "$cadence_rc" > "$out/cadence-status"
if [[ $rc == 0 && $cadence_rc != 0 ]]; then rc=$cadence_rc; fi
if [[ ${LUMINOR_VIRTIO_SCHED_TRACE:-0} == 1 ]]; then
    sched_rc=0
    if python3 -B "$here/audit_virtio_sched_trace.py" "$run" > "$scratch/scheduler.json" 2> "$out/scheduler-errors.log"; then
        cp -- "$scratch/scheduler.json" "$out/scheduler.json"
    else
        sched_rc=$?
    fi
    printf '%s\n' "$sched_rc" > "$out/scheduler-status"
    if [[ $rc == 0 && $sched_rc != 0 ]]; then rc=$sched_rc; fi
fi
archive="$scratch/trial.tar.gz"
tar -C "$run" -czf "$archive" .
tar -C "$run" -dzf "$archive"
bytes=$(stat -c %s -- "$archive")
free_kib=$(df -Pk -- "$out" | awk 'END {print $4}')
[[ $free_kib =~ ^[0-9]+$ && $free_kib -ge $(( (bytes + 1023) / 1024 + 1024 )) ]]
cp -- "$archive" "$out/trial.tar.gz.tmp"
cmp -- "$archive" "$out/trial.tar.gz.tmp"
mv -- "$out/trial.tar.gz.tmp" "$out/trial.tar.gz"
for name in audit.json result-status run-status; do
    if [[ -f $run/$name ]]; then cp -- "$run/$name" "$out/"; fi
done
printf '%s\n' "$rc" > "$out/archive-status"
(cd -- "$out" && find . -maxdepth 1 -type f ! -name manifest.sha256 ! -name manifest.sha256.tmp -print0 |
    sort -z | xargs -0 sha256sum > manifest.sha256.tmp)
mv -- "$out/manifest.sha256.tmp" "$out/manifest.sha256"
[[ $scratch == /dev/shm/luminor-virtio-archive.* && -d $run && ! -L $scratch ]]
rm -r -- "$scratch"
exit "$rc"
