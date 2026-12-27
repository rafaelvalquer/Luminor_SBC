#!/usr/bin/env bash
# Exercise the complete observability snapshot in the installed QEMU fixture.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 && $EUID == 0 && $(systemd-detect-virt --vm) == qemu &&
   $(cat /proc/1/comm) == systemd && $(ls /sys/class/net) == lo ]]
mode=$1
[[ $mode == capture || $mode == restore ]]
profile=$2
lab=$(cd -- "$(dirname -- "$0")" && pwd -P)
input=/mnt/luminor-proof-input
evidence=/mnt/luminor-proof-evidence
archive=/mnt/proof-archive
backup=/mnt/proof-backup
snapshot=$backup/complete
pki=/etc/luminor-p4-tls-fixture
config=/etc/luminor/sbc
storage=/var/lib/luminor-observability
postgres=postgresql@17-main.service
restore=$lab/restore-unified-observability.py
probe=(python3 -B "$lab/check-p8-tls-restore.py" "$mode" "$profile" "$evidence" "$pki")
units=(luminor-sbc-{signaling,media,cdr-spool,sip-trace,rtcp-capture,rtcp-admission,api,agent}.service luminor-sbc-alpha.target)

for dir in "$input" "$evidence" "$archive" "$backup" "$storage"; do mountpoint -q "$dir"; done
[[ $(stat -c %d / "$input" "$evidence" "$archive" "$backup" "$storage" | sort -u | wc -l) == 6 ]]
for stream in cdr routing rtcp-window; do install -d -m 0700 "$archive/$stream"; done
printf 'LUMINOR_SIP_TRACE_LEVEL=diagnostic\nLUMINOR_SIP_TRACE_DIAGNOSTIC_UNTIL=%s\n' \
    "$(date -u -d '+30 min' '+%FT%TZ')" >>"$config/sip-trace.env"
systemctl restart luminor-sbc-sip-trace

pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
quiesce() {
    systemctl stop "${units[@]}"
    systemctl start "$postgres"
}
collector_counts() {
    pg -c "SELECT count(*), count(*) FILTER (WHERE diagnostic_transport = 'tls')
           FROM luminor.sip_trace_message"
}
prerequisites() {
    local pkg core group
    core=$(dpkg-query -W -f='${Version}' opensips)
    for pkg in opensips-tls-module opensips-tls-openssl-module opensips-tlsmgm-module; do
        [[ $(dpkg-query -W -f='${db:Status-Abbrev}:${Version}:${Architecture}' "$pkg") == "ii :$core:amd64" ]] ||
            return 1
    done
    group=$(getent group luminor-tls-fixture | cut -d: -f3)
    setpriv --reuid opensips --regid opensips --groups "$group" bash -c \
        'for name in sbc.pem sbc-key.pem ca.pem; do [[ -s $1/$name && -r $1/$name ]] || exit 1; done' bash "$pki"
}
restore_state() {
    local files=("$config/"{opensips.cfg,rtpengine.conf,observability-compiler.env}
                 "$storage/"{cdr,routing,rtcp-window}/events.log)
    sha256sum "${files[@]}"
    stat -c '%n %d:%i %s %y' "${files[@]}"
    collector_counts
    pg -c 'SELECT (SELECT count(*) FROM luminor.commercial_session),
        (SELECT count(*) FROM luminor.cdr_milestone),
        (SELECT count(*) FROM luminor.call_routing_attempt),
        (SELECT count(*) FROM luminor.call_media_rtcp_window),
        (SELECT count(*) FROM luminor.call_media_rtcp_observation)'
    pg -c "SELECT to_regclass('luminor_lab_recovery.observability_commit') IS NOT NULL"
    test ! -e "$config/observability-restore.pending"
}

prerequisites
if [[ $mode == capture ]]; then
    "${probe[@]}"
    quiesce
    [[ $(collector_counts) == '10|10' ]]
    python3 -B "$lab/capture-unified-observability.py" --include-alpha "$archive" "$snapshot"
    sha256sum "$snapshot/manifest.json" | cut -d' ' -f1 >"$evidence/manifest.sha256"
    cp "$snapshot/manifest.json" "$evidence/manifest.json"
else
    [[ $(findmnt -n -o OPTIONS -T "$backup") =~ (^|,)ro(,|$) ]]
    restore_state >"$evidence/before.txt"
    [[ $(collector_counts) == '0|0' ]]
    (
        mv -- "$pki/sbc-key.pem" "$pki/sbc-key.fixture-held"
        trap 'mv -- "$pki/sbc-key.fixture-held" "$pki/sbc-key.pem"' EXIT
        if prerequisites; then echo 'TLS fixture accepted a missing key' >&2; exit 1; fi
        echo 'P8_TLS_MISSING_KEY_PREFLIGHT=PASS'
    )
    restore_state >"$evidence/after-key-control.txt"
    cmp "$evidence/before.txt" "$evidence/after-key-control.txt"
    prerequisites
    quiesce
    restore_state >"$evidence/before-digest-control.txt"
    if python3 -B "$restore" "$snapshot" "$(printf '%064d' 0)" "$archive" >"$evidence/rejected.log" 2>&1; then
        echo 'restore accepted a mismatched snapshot digest' >&2
        exit 1
    fi
    grep -q 'manifest.*digest\|manifest.*hash' "$evidence/rejected.log"
    restore_state >"$evidence/after-digest-control.txt"
    cmp "$evidence/before-digest-control.txt" "$evidence/after-digest-control.txt"
    python3 -B "$restore" "$snapshot" "$(cat "$input/snapshot.sha256")" "$archive"
    [[ $(collector_counts) == '10|10' ]]
    [[ $(pg -c 'SELECT count(*) FROM luminor_lab_recovery.observability_commit') == 1 ]]
    [[ ! -e "$config/observability-restore.pending" ]]
    for file in opensips.cfg rtpengine.conf observability-compiler.env; do
        cmp "$snapshot/alpha/$file" "$config/$file"
    done
    systemctl start "${units[@]}"
    "${probe[@]}" --expected-history "$input/source-ladder-history.json"
    [[ $(collector_counts) == '20|20' ]]
fi
echo "P8_TLS_${mode^^}=PASS"
