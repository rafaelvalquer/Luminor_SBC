#!/usr/bin/env bash
# Preserva a rodada Bridge VirtIO em volumes sem espaço para dois PCAPs brutos.
set -euo pipefail
umask 077
[[ $# -ge 2 && $# -le 3 && $EUID == 0 ]] || { printf 'Uso (root): %s SAÍDA RUNTIME [c10|c128|c128-drain|c128-shards|c128-shards-drain]\n' "$0" >&2; exit 2; }
here=$(cd -- "$(dirname -- "$0")" && pwd)
out=$(realpath -m -- "$1")
runtime=$(realpath -e -- "$2")
profile=${3:-c10}
[[ $profile == c10 || $profile == c128 || $profile == c128-drain || $profile == c128-shards || $profile == c128-shards-drain ]]
if [[ $profile != c10 && $(df -Pk -- "$(dirname -- "$out")" | awk 'END {print $4}') -lt 262144 ]]; then
    printf 'c128 requer 256 MiB livres no destino do arquivo\n' >&2
    exit 2
fi
mkdir -- "$out"
scratch=$(mktemp -d /dev/shm/luminor-virtio-archive.XXXXXXXX)
printf '%s\n' "$scratch" > "$out/scratch"
run="$scratch/run"
rc=0
bash "$here/run_virtio_probe.sh" "$run" "$runtime" "$profile" > "$out/launcher.log" 2>&1 || rc=$?
printf '%s\n' "$rc" > "$out/launcher-status"
if [[ ! -s $run/manifest.sha256 ]]; then
    if [[ $rc == 0 ]]; then rc=1; fi
    printf '%s\n' "$rc" > "$out/archive-status"
    rmdir -- "$scratch" 2>/dev/null || true
    printf 'Executor encerrou sem manifesto. Consulte %s/launcher.log\n' "$out" >&2
    exit "$rc"
fi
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
for name in audit.json result-status run-status egress-gap.json egress-gap-errors.log egress-gap-status \
    delete-drain.json delete-drain-errors.log delete-drain-status load-audit.json load-audit-errors.log load-audit-status; do
    if [[ -f $run/$name ]]; then cp -- "$run/$name" "$out/"; fi
done
printf '%s\n' "$rc" > "$out/archive-status"
(cd -- "$out" && find . -maxdepth 1 -type f ! -name manifest.sha256 ! -name manifest.sha256.tmp -print0 |
    sort -z | xargs -0 sha256sum > manifest.sha256.tmp)
mv -- "$out/manifest.sha256.tmp" "$out/manifest.sha256"
[[ $scratch == /dev/shm/luminor-virtio-archive.* && -d $run && ! -L $scratch ]]
rm -r -- "$scratch"
exit "$rc"
