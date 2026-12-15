#!/usr/bin/env bash
# Verify a restored guest only after an ungraceful shutdown and reboot.
set -euo pipefail
umask 077
input=${1:?fixture directory}
evidence=${2:?output directory}
cut=${3:?cut point}
[[ $EUID == 0 && $(systemd-detect-virt --vm) == qemu && $(ls /sys/class/net) == lo ]]
[[ $cut == preparation || $cut == publication || $cut == commit ]]
lab=$(dirname -- "$0")
root=/etc/luminor/sbc
journal=/mnt/proof-journal
archive=/mnt/proof-archive
backup=/mnt/proof-backup
spool=luminor-sbc-cdr-spool.service
mkdir -p "$evidence"
mount /dev/vdc "$journal"
mount /dev/vdd "$archive"
mount -o ro /dev/vde "$backup"
source "$lab/restore-unified-clean-debian.sh"
systemctl start postgresql@17-main.service
[[ -s $root/observability-restore.pending ]]
for unit in luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service \
    luminor-sbc-signaling.service "$spool" luminor-sbc-sip-trace.service \
    luminor-sbc-cdr-archive-retention.timer luminor-sbc-routing-archive-retention.timer; do
    systemctl start "$unit" || :
    [[ $(systemctl show -p ActiveState --value "$unit") == inactive ]]
    [[ $(systemctl show -p ConditionResult --value "$unit") == no ]]
    printf '%s condition=no\n' "$unit"
done >"$evidence/guards.txt"
state() {
    for path in "$journal/"{cdr,routing}/events.log \
        "$root/"{opensips.cfg,rtpengine.conf,observability-compiler.env,alpha/totp-key,alpha/initial-admin-password}; do
        stat -c '%i:%a' "$path"
        sha256sum <"$path"
    done
}
state >"$evidence/pre-recovery.txt"
if [[ $cut == preparation ]]; then
    cmp /var/lib/p8-proof-before "$evidence/pre-recovery.txt"
    [[ $(find "$journal/cdr" -maxdepth 1 -type f -name '.restore-*' -printf '%s\n') == 1 ]]
elif cmp -s /var/lib/p8-proof-before "$evidence/pre-recovery.txt"; then
    printf 'cut did not interrupt a published file\n' >&2
    exit 1
fi
python3 -B "$lab/restore-unified-observability.py" --recover >"$evidence/recovery.txt"
[[ ! -e $root/observability-restore.pending ]]
[[ $(systemctl show -p ActiveState --value "$spool") == inactive ]]
if [[ $cut != commit ]]; then
    if [[ $cut == preparation ]]; then
        grep -Fxq 'Discarded interrupted restore preparation' "$evidence/recovery.txt"
    else
        grep -Fxq 'Rolled back interrupted restore' "$evidence/recovery.txt"
    fi
    state | cmp /var/lib/p8-proof-before -
    [[ $(pg -c "$counts_sql") == '0|0|0' ]]
else
    grep -Fxq 'Recovered committed restore' "$evidence/recovery.txt"
    for stream in cdr routing; do
        cmp "$journal/$stream/events.log" "$backup/complete/$stream.journal"
    done
    for name in opensips.cfg rtpengine.conf observability-compiler.env; do
        cmp "$root/$name" "$backup/complete/alpha/$name"
    done
    for name in totp-key initial-admin-password; do
        cmp "$root/alpha/$name" "$backup/complete/alpha/$name"
    done
    [[ $(pg -c "$counts_sql") == '1|5|10' ]]
fi
state >"$evidence/post-recovery.txt"
python3 -B "$lab/restore-unified-observability.py" --recover >"$evidence/repeat.txt"
grep -Fxq 'No pending observability restore' "$evidence/repeat.txt"
state | cmp "$evidence/post-recovery.txt" -
[[ -z $(find "$journal" "$archive" "$root" /var/lib/luminor-cdr-spool /var/lib/luminor-cdr-routing -name '.restore-*' -print -quit) ]]
if [[ $cut == commit ]]; then
    work=$(mktemp -d)
    trap 'rm -rf -- "$work"' EXIT
    tar -xzf "$input/alpha.tar.gz" -C "$work"
    bash "$input/install-alpha-console.sh" "$(cat "$work/COMMIT")" "$work" >"$evidence/alpha.log" 2>&1
    seed=$(sed -n 's/^LUMINOR_OBSERVABILITY_GENERATION=//p' "$root/observability-compiler.env")
    bash "$input/install-telemetry.sh" unified-node '192.168.56.20:5060,127.0.0.1:15060' 1 "$journal" "$seed" \
        >"$evidence/telemetry.log" 2>&1
    for _ in {1..45}; do
        if curl -fsS --max-time 1 -o /dev/null http://127.0.0.1:8080/ 2>/dev/null; then break; fi
        sleep .2
    done
    curl -fsS --max-time 2 -o /dev/null http://127.0.0.1:8080/
    systemctl is-active --quiet "$spool"
    [[ $(pg -c "$counts_sql") == '1|5|10' ]]
    [[ $(pg -c 'SELECT count(*) FROM luminor.call_routing_attempt') == 1 ]]
    [[ -z $(find /var/lib/luminor-cdr-spool /var/lib/luminor-cdr-routing -name '*.cdr' -print -quit) ]]
    printf 'Alpha HTTP 200, CDR and Routing Trace unchanged\n' >"$evidence/services.txt"
fi
printf 'P8 CRASH RECOVERY %s PASS\n' "$cut" | tee "$evidence/status.txt"
