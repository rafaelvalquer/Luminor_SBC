#!/usr/bin/env bash
# Exercise the unified installer in a fresh guest, then run the integrated call proof.
set -euo pipefail
umask 077
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
input=${1:?read-only release and fixture directory}
evidence=${2:?evidence directory}
digest=${LUMINOR_UNIFIED_DIGEST:?trusted release manifest SHA-256}
[[ $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
if [[ ${LUMINOR_CLEAN_VM:-0} == 1 ]]; then
    [[ $(systemd-detect-virt --vm) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
else
    [[ $(cat /run/systemd/container) == systemd-nspawn ]]
fi
[[ $(find /sys/class/net -mindepth 1 -maxdepth 1 -printf '%f\n') == lo ]]
[[ $(findmnt -n -o OPTIONS -T "$input") =~ (^|,)ro(,|$) ]]
[[ ! -e /etc/luminor/sbc && ! -e /opt/luminor/sbc/alpha/current ]]
for package in opensips rtpengine-daemon postgresql-17; do
    if dpkg-query -s "$package" 2>/dev/null | grep -Fxq 'Status: install ok installed'; then exit 1; fi
done
mkdir -p "$evidence"
if ! command -v ip >/dev/null; then
    apt-get install -y --no-download --no-install-recommends iproute2 >"$evidence/test-network-tool.log" 2>&1
fi
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
ip link set lo up
for ip in 192.168.56.{10,20,30}; do ip addr replace "$ip/32" dev lo; done
snapshot() { ip -o link show; ip -4 route show; ip -6 route show; }
snapshot >"$evidence/network-before.txt"
args=(--release-dir "$input" --profile "$input/profile.json" --media "$input/rtpengine.conf"
      --private-ip 192.168.56.20 --node unified-node --offline)
storage=${LUMINOR_CLEAN_OBSERVABILITY_STORAGE:-}
if [[ $storage ]]; then
    [[ ${LUMINOR_CLEAN_VM:-0} == 1 ]]
    args+=(--observability-storage "$storage")
else
    args+=(--sip-ladder-trunk pbx)
fi
if bash "$input/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$(printf '%064d' 0)" >"$evidence/invalid-release.log" 2>&1; then
    exit 1
fi
grep -Fq 'release manifest digest mismatch' "$evidence/invalid-release.log"
[[ ! -e /etc/luminor/sbc && ! -e /etc/postgresql/17/main ]]
if [[ $storage ]]; then
    if bash "$input/installer/install-v0.1.sh" --release-dir "$input" --profile "$input/profile.json" \
        --media "$input/rtpengine.conf" --private-ip 192.168.56.20 --node unified-node --offline \
        --manifest-sha256 "$digest" >"$evidence/missing-observability-storage.log" 2>&1; then
        exit 1
    fi
    grep -Fq 'declared observability requires --observability-storage' "$evidence/missing-observability-storage.log"
    [[ ! -e /etc/luminor/sbc && ! -e /etc/postgresql/17/main ]]
    if dpkg-query -s luminor-sbc-config 2>/dev/null | grep -Fxq 'Status: install ok installed'; then exit 1; fi
fi
bash "$input/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$digest" >"$evidence/unified-install.log" 2>&1
snapshot >"$evidence/network-after.txt"
cmp -s "$evidence/network-before.txt" "$evidence/network-after.txt"
sha256sum /etc/luminor/sbc/opensips.cfg /etc/luminor/sbc/rtpengine.conf >"$evidence/profile-before.sha256"
if bash "$input/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$digest" >"$evidence/reinstall-rejected.log" 2>&1; then
    exit 1
fi
grep -Fq 'existing installation' "$evidence/reinstall-rejected.log"
sha256sum --check --quiet "$evidence/profile-before.sha256"
for tool in htop sngrep; do
    [[ $(command -v "$tool") == "/usr/bin/$tool" ]]
    [[ $(dpkg-query -W -f='${db:Status-Abbrev}' "$tool") == 'ii ' ]]
    [[ $(apt-mark showmanual "$tool") == "$tool" ]]
done
runuser -u nobody -- /usr/bin/htop --version >"$evidence/diagnostics.txt"
runuser -u nobody -- /usr/bin/sngrep -V >>"$evidence/diagnostics.txt"
test_dependencies=(sip-tester ffmpeg)
capture_paths=(/usr/bin/htop /usr/bin/sngrep)
if [[ -f $input/installer/diagnostics-packages.txt ]]; then
    while read -r package binary; do
        command -v "$binary"
        [[ $(dpkg-query -W -f='${db:Status-Abbrev}' "$package") == 'ii ' ]]
        [[ $(apt-mark showmanual "$package") == "$package" ]]
    done <"$input/installer/diagnostics-packages.txt" >"$evidence/diagnostic-commands.txt"
    runuser -u nobody -- nc.openbsd -h >"$evidence/netcat-help.txt" 2>&1 || [[ $? == 1 ]]
    grep -Fq 'OpenBSD netcat' "$evidence/netcat-help.txt"
    runuser -u nobody -- tcpdump --version >>"$evidence/diagnostics.txt"
    runuser -u nobody -- tshark --version >>"$evidence/diagnostics.txt"
    [[ $(stat -c '%u:%g:%a' /usr/bin/mtr-packet) =~ ^0:0:4?750$ ]]
    runuser -u nobody -- test ! -x /usr/bin/mtr-packet
    grep -Eq '^ENABLED=(false|"false")$' /etc/default/sysstat
    for unit in sysstat.service sysstat-collect.timer sysstat-rotate.timer sysstat-summary.timer; do
        [[ $(systemctl is-enabled "$unit" || true) == masked ]]
        ! systemctl is-active --quiet "$unit" || exit 1
    done
    capture_paths+=(/usr/bin/dumpcap "$(command -v tcpdump)" "$(command -v tshark)" "$(command -v ngrep)" "$(command -v iftop)")
else
    test_dependencies+=(tcpdump tshark)
fi
python3 - "${capture_paths[@]}" <<'PY'
import errno
import os
import stat
import sys

for path in sys.argv[1:]:
    metadata = os.stat(path)
    assert not metadata.st_mode & (stat.S_ISUID | stat.S_ISGID), path
    try:
        capabilities = os.getxattr(path, "security.capability")
    except OSError as error:
        if error.errno != errno.ENODATA:
            raise
    else:
        raise AssertionError((path, capabilities))
PY
if pgrep -x 'sngrep|dumpcap|tcpdump|tshark|ngrep|iftop|nload|iotop|sadc' >/dev/null; then
    echo 'Unexpected running diagnostics process' >&2
    exit 1
fi
for unit in luminor-sbc-alpha.target luminor-sbc-signaling.service luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service; do
    systemctl is-enabled --quiet "$unit"
done
ss -H -ltn 'sport = :8080' | awk '$4 == "127.0.0.1:8080" { found=1 } END { exit !found }'
[[ -z $(ss -H -ltn 'sport = :5432') ]]
apt-get install -y --no-download --no-install-recommends "${test_dependencies[@]}" >"$evidence/test-tools.log" 2>&1
if [[ ${LUMINOR_CLEAN_BACKUP:-} ]]; then
    bash "$input/restore-unified-clean-debian.sh" "$input" "$evidence" "$LUMINOR_CLEAN_BACKUP"
fi
if [[ $storage ]]; then
    agent=luminor-sbc-agent.service
    socket=/run/luminor-sbc-agent/control.sock
    contract=/etc/luminor/sbc/observability-compiler.env
    journal=$storage/cdr/events.log
    routing=$storage/routing/events.log
    stat -c '%a:%U:%G:%h' "$journal" "$routing" >"$evidence/journal-permissions.txt"
    [[ $(grep -Fxc '640:opensips:luminor-sbc-evi:1' "$evidence/journal-permissions.txt") == 2 ]]
    sha256sum "$contract" >"$evidence/contract.sha256"
    systemctl restart "$agent"
    for _ in {1..40}; do
        if curl -fsS --max-time 2 --unix-socket "$socket" --data-binary @"$input/profile.json" \
            http://localhost/v1/config/compile >"$evidence/recompiled.cfg"; then break; fi
        sleep .15
    done
    cmp -s "$evidence/recompiled.cfg" /etc/luminor/sbc/opensips.cfg
    sha256sum --check --quiet "$evidence/contract.sha256"
    export LUMINOR_CLEAN_REPLAY_JOURNAL=$journal
fi
LUMINOR_CLEAN_VERIFY_ONLY=1 bash "$input/verify-integrated-clean-debian.sh" "$input" "$evidence"
if [[ $storage ]]; then
    [[ $(wc -l <"$journal") == 5 ]]
    routing_format=$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["observability"].get("routing_journal_format", "r1"))' "$input/profile.json")
    grep -q "^$routing_format|" "$routing"
    if [[ $routing_format == r2 ]]; then
        /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-routing-r2 "$routing"
        profile_sha=$(sha256sum "$input/profile.json" | cut -d ' ' -f1)
        awk -F'|' -v hash="$profile_sha" '$1 == "r2" { if (NF != 18 || $18 != hash) exit 1; found=1 } END { if (!found) exit 1 }' "$routing"
    fi
    for _ in {1..40}; do
        matched=$(runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha -c \
          'SELECT count(*) FROM luminor.call_routing_attempt r JOIN luminor.commercial_session c USING (node,boot,logical_call) JOIN luminor.sip_trace t ON (t.node,t.boot,t.id)=(r.node,r.boot,r.logical_call) WHERE r.attempt=1')
        [[ $matched == 1 ]] && break
        sleep .15
    done
    [[ $matched == 1 ]]
    printf 'Routing Trace attempts persisted and linked to CDR and Ladder: %s\n' "$matched" >"$evidence/routing-replay.txt"
    printf 'CDR journal entries: %s\n' "$(wc -l <"$journal")" >"$evidence/observability-summary.txt"
    printf 'Routing Trace journal entries: %s\n' "$(wc -l <"$routing")" >>"$evidence/observability-summary.txt"
    mount_unit=$(systemd-escape --path --suffix=mount "$storage")
    fallback_files=()
    restore_storage_on_exit() {
        local result=$? file
        systemctl stop luminor-sbc-signaling.service >/dev/null 2>&1 || true
        if ! mountpoint -q -- "$storage"; then
            for file in "${fallback_files[@]}"; do rm -f -- "$file" || true; done
            rmdir -- "$storage/cdr" "$storage/routing" 2>/dev/null || true
            systemctl unmask --runtime "$mount_unit" >/dev/null 2>&1 || true
            mount -- "$storage" || true
        fi
        systemctl start luminor-sbc-cdr-spool.service luminor-sbc-signaling.service || true
        return "$result"
    }
    trap restore_storage_on_exit EXIT
    systemctl stop luminor-sbc-signaling.service luminor-sbc-cdr-spool.service
    umount -- "$storage"
    systemctl mask --runtime "$mount_unit"
    install -d -m 0750 -o opensips -g luminor-sbc-evi "$storage/cdr" "$storage/routing"
    for path in "$journal" "$routing"; do
        [[ ! -e $path && ! -L $path ]]
        install -m 0640 -o opensips -g luminor-sbc-evi /dev/null "$path"
        fallback_files+=("$path")
    done
    systemctl start luminor-sbc-signaling.service
    if mountpoint -q -- "$storage" || grep -q 'flatstore:' /run/luminor-sbc-signaling/opensips.cfg; then exit 1; fi
    unset LUMINOR_CLEAN_REPLAY_JOURNAL
    LUMINOR_CLEAN_VERIFY_ONLY=1 LUMINOR_CLEAN_WITHOUT_OBSERVABILITY_STORAGE=1 \
        bash "$input/verify-integrated-clean-debian.sh" "$input" "$evidence/without-storage"
    [[ ! -s $journal && ! -s $routing ]]
    systemctl stop luminor-sbc-signaling.service
    rm -- "$journal" "$routing"
    rmdir -- "$storage/cdr" "$storage/routing"
    systemctl unmask --runtime "$mount_unit"
    mount -- "$storage"
    systemctl start luminor-sbc-cdr-spool.service luminor-sbc-signaling.service
    [[ $(wc -l <"$journal") == 5 ]]
    trap - EXIT
fi
