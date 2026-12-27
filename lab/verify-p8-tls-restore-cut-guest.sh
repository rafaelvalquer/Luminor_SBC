#!/usr/bin/env bash
# Run once before the host cuts QEMU, then resume on the same guest disks.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $EUID == 0 && $(systemd-detect-virt --vm) == qemu &&
   $(cat /proc/1/comm) == systemd && $(ls /sys/class/net) == lo ]]
input=/mnt/luminor-proof-input
evidence=/mnt/luminor-proof-evidence
lab=$input/lab
root=/etc/luminor/sbc
journal=/var/lib/luminor-observability
archive=/mnt/proof-archive
backup=/mnt/proof-backup
postgres=postgresql@17-main.service
spool=luminor-sbc-cdr-spool.service
units=(luminor-sbc-{signaling,media,cdr-spool,sip-trace,rtcp-capture,rtcp-admission,api,agent}.service luminor-sbc-alpha.target)
phase=$(cat "$input/phase")
[[ $phase == preparation || $phase == publication || $phase == commit ]]
boot=before
[[ ! -e $evidence/baseline.ready ]] || boot=after
exec >>"$evidence/$boot.log" 2>&1
finish() {
    local status=$?
    trap - EXIT
    printf '%s\n' "$status" >"$evidence/$boot.status"
    sync
    printf 'P8 TLS CUT %s %s STATUS=%s\n' "$phase" "$boot" "$status" >/dev/ttyS0
    systemctl poweroff --no-block
    exit "$status"
}
trap finish EXIT
trap 'exit 143' TERM
trap 'rc=$?; printf "P8 TLS CUT FAIL phase=%s boot=%s line=%s status=%s\n" "$phase" "$boot" "$LINENO" "$rc"' ERR

mount -t ext4 /dev/vde "$archive"
mount -t ext4 -o ro,noload /dev/vdf "$backup"
for path in "$input" "$evidence" "$journal" "$archive" "$backup"; do mountpoint -q "$path"; done
[[ $(stat -c %d / "$input" "$evidence" "$journal" "$archive" "$backup" | sort -u | wc -l) == 6 ]]
for path in "$input" "$backup"; do
    [[ $(findmnt -n -o OPTIONS -T "$path") =~ (^|,)ro(,|$) ]]
done
(cd "$input" && sha256sum --strict --quiet -c SHA256SUMS)
[[ $(cat /opt/luminor/sbc/alpha/current/COMMIT) == 76eb3a72d45375b636ea1a273e9bb04d2e07af98 ]]
source "$lab/check-p7-routing-ng-selection.sh"
[[ $ng_selection == 1 && $w2_selection == 1 ]]
export P8_W2_SNAPSHOT_SCOPE=inventory
source "$lab/w2-oracle.sh"
digest=$(cat "$input/manifest.sha256")

if [[ $boot == before ]]; then
    # Wait for enabled boot jobs before stopping the call path and its writers.
    systemctl start "${units[@]}"
    systemctl stop "${units[@]}"
    systemctl start "$postgres"
    cut=baseline
    verify_w2 "$digest" "$backup/complete"
    printf '1\n' >"$evidence/baseline.ready"
    sync
    python3 -B "$lab/restore-unified-observability.py" "$backup/complete" "$digest" "$archive" --pause-after "$phase"
    echo 'restore exited before the requested cut' >&2
    exit 1
fi

systemctl start "$postgres"
cut=$phase
verify_w2 "$digest" "$backup/complete"
pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
if [[ $phase == commit ]]; then
    [[ $(pg -c 'SELECT count(*) FROM luminor_lab_recovery.observability_commit') == 1 ]]
    [[ $(pg -c "SELECT count(*) FROM luminor.sip_trace_message WHERE diagnostic_transport = 'tls'") == 10 ]]
    probe=(restore --expected-history "$input/source-ladder-history.json")
else
    [[ $(pg -c "SELECT to_regclass('luminor_lab_recovery.observability_commit') IS NULL") == t ]]
    probe=(baseline)
fi

until=$(date -u -d '+15 min' '+%FT%TZ')
sed -i "/^LUMINOR_SIP_TRACE_DIAGNOSTIC_UNTIL=/s/=.*/=$until/" "$root/sip-trace.env"
grep -Fxq "LUMINOR_SIP_TRACE_DIAGNOSTIC_UNTIL=$until" "$root/sip-trace.env"
# The isolated loopback aliases from the first boot do not survive a reboot.
ip address replace 192.168.56.21/32 dev lo
systemctl start "${units[@]}"
python3 -B "$lab/check-p8-tls-restore.py" "${probe[0]}" "$input/profile.json" "$evidence" \
    /etc/luminor-p4-tls-fixture "${probe[@]:1}"
printf 'P8_TLS_CUT_%s=PASS\n' "${phase^^}"
