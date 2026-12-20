#!/usr/bin/env bash
# Exercise normal call and re-INVITE continuity in a private lab namespace.
# The caller holds aws-suite.lock for the entire run.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $# == 3 && $EUID == 0 ]]
input=$(realpath -e -- "$1")
bundle_sha=$2
fixture_sha=$3
[[ $bundle_sha =~ ^[a-f0-9]{64}$ && $fixture_sha =~ ^[a-f0-9]{64}$ ]]
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 && $(uname -m) == x86_64 ]]
cd "$input"
printf '%s  bundle.tgz\n%s  fixture.tgz\n' "$bundle_sha" "$fixture_sha" | sha256sum --check --strict
mkdir -m 0700 evidence
out=$input/evidence
work=
baseline_ready=0

snapshot() {
    ip -o link show || return 1
    ip -o address show | sed -E 's/[[:space:]]+valid_lft [^ ]+ preferred_lft [^ ]+//g' || return 1
    { ip -4 route show table all && ip -6 route show table all; } | sed -E 's/ expires [0-9]+sec//g' || return 1
    ss -H -lntu | awk '{ print $1, $5, $6 }' | sort || return 1
    ip netns list | awk '{print $1}' | sort || return 1
    sha256sum /etc/luminor/sbc/{opensips.cfg,rtpengine.conf} /var/lib/dpkg/status || return 1
    systemctl show ssh.service luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service \
        postgresql@17-main.service luminor-sbc-signaling.service luminor-sbc-media.service \
        -p Id -p ActiveState -p SubState -p MainPID || return 1
    nft -s list ruleset | sha256sum || return 1
    curl --fail --silent --max-time 5 --output /dev/null --write-out 'alpha=%{http_code}\n' http://127.0.0.1:8080/
}
finish() {
    local status=$?
    trap - EXIT
    if ((baseline_ready)); then
        if ! snapshot >"$out/after.txt" || ! diff -u "$out/before.txt" "$out/after.txt" >"$out/invariants.diff"; then
            status=1
        fi
    else
        status=1
    fi
    if [[ $work ]]; then
        if [[ $work =~ ^/var/lib/luminor-w2-deferred-package\.[[:alnum:]]+$ ]]; then
            rm -rf -- "$work" || status=1
        else
            status=1
        fi
    fi
    free -h >"$out/free-after.txt" || status=1
    if ((status == 0)); then
        files=(before.txt after.txt invariants.diff)
        for codec in PCMA PCMU; do
            for side in caller callee; do
                case_name=$codec-$side
                files+=("$case_name.log" "$case_name/endpoints.jsonl" "$case_name/tcpdump.log"
                    "$case_name/rtpengine.log" "$case_name/call.pcap" "$case_name/windows.w2" "$case_name/journal")
            done
        done
        (cd "$out" && sha256sum -- "${files[@]}") >"$out/evidence-sha256.txt" || status=1
    fi
    touch "$out/status" || status=1
    chown --reference="$input" -R "$out" || status=1
    printf '%s\n' "$status" >"$out/status"
    if ((status == 0)); then printf 'LIGHTSAIL_W2_DEFERRED_CAPTURE=READY_FOR_OFFLINE_AUDIT\n'; fi
    exit "$status"
}
trap finish EXIT
snapshot >"$out/before.txt"
grep -Fxq 'alpha=200' "$out/before.txt"
baseline_ready=1
free -h >"$out/free-before.txt"
df -h /var/lib >"$out/disk-before.txt"
# Keep headroom for the existing administrative services before every unit.
check_resources() {
    local phase=$1 available disk attempt
    # Give the preceding transient unit time to release its page cache and
    # processes. Keep the same reserve and a bounded wait under the suite lock.
    for attempt in {1..7}; do
        available=$(awk '/^MemAvailable:/ {print $2}' /proc/meminfo)
        disk=$(df -Pk /var/lib | awk 'NR == 2 {print $4}')
        printf '%s attempt=%s available_kib=%s disk_kib=%s\n' "$phase" "$attempt" "$available" "$disk" >>"$out/resources.txt"
        if [[ ! $available =~ ^[0-9]+$ || ! $disk =~ ^[0-9]+$ ]] || ((disk < 512 * 1024)); then break; fi
        if ((available >= 180 * 1024)); then return 0; fi
        if ((attempt < 7)); then sleep 5; fi
    done
    printf 'Insufficient resource headroom for %s\n' "$phase" >"$out/resource-blocked.txt"
    exit 75
}
check_resources prepare
[[ $(dpkg-query -W -f='${Version}' opensips) == 3.6.10-1 ]]
[[ $(dpkg-query -W -f='${Version}' rtpengine-daemon) == 12.5.1.31-1 ]]
work=$(mktemp -d /var/lib/luminor-w2-deferred-package.XXXXXXXX)
systemd-run --quiet --wait --pipe --collect -p MemoryHigh=96M -p MemoryMax=128M \
    -p TasksMax=48 -p CPUQuota=50% -p Nice=10 -p RuntimeMaxSec=120s -p TimeoutStopSec=5s \
    -p KillMode=control-group /usr/bin/unshare --mount --net --propagation private -- \
    bash -s "$input" "$work" "$out" <<'SH' >"$out/prepare.log" 2>&1
set -euo pipefail
input=$1
work=$2
out=$3
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
mkdir "$work/extracted" "$work/modules" "$work/bin"
tar -xzf "$input/fixture.tgz" --no-same-owner --no-same-permissions -C "$work"
sip_deb=bundle/packages/luminor-sbc-opensips-modules_0.1.0~test1+w2deferred1_amd64.deb
media_deb=bundle/packages/luminor-sbc-rtpengine_0.1.0~test1+w2deferred1_amd64.deb
tar -xzf "$input/bundle.tgz" --no-same-owner --no-same-permissions -C "$work" -- "$sip_deb" "$media_deb"
[[ $(dpkg-deb -f "$work/$sip_deb" X-Luminor-RTCP-W2-Deferred) == sip-ng-receipts-v1 ]]
[[ $(dpkg-deb -f "$work/$media_deb" X-Luminor-RTCP-W2-Deferred) == sip-ng-receipts-v1 ]]
dpkg-deb -x "$work/$sip_deb" "$work/extracted"
dpkg-deb -x "$work/$media_deb" "$work/extracted"
sip=$work/extracted/usr/lib/luminor/sbc/opensips
media=$work/extracted/usr/lib/luminor/sbc/rtpengine
(cd "$sip" && sha256sum --check --strict --status runtime-sha256.txt)
(cd "$media" && sha256sum --check --strict --status SHA256SUMS)
sha256sum "$work/$sip_deb" "$work/$media_deb" >"$out/packages-sha256.txt"
cp -a /usr/lib/x86_64-linux-gnu/opensips/modules/. "$work/modules/"
cp -a --remove-destination "$sip/modules/." "$work/modules/"
ln -s "$sip/opensips" "$work/bin/opensips"
SH
media=$work/extracted/usr/lib/luminor/sbc/rtpengine
for codec in PCMA PCMU; do
    for side in caller callee; do
        case_out=$out/$codec-$side
        check_resources "$codec-$side"
        systemd-run --quiet --wait --pipe --collect -p MemoryHigh=96M -p MemoryMax=128M \
            -p TasksMax=96 -p CPUQuota=100% -p Nice=10 -p RuntimeMaxSec=90s -p TimeoutStopSec=5s \
            -p KillMode=control-group \
            /usr/bin/unshare --mount --net --propagation private -- /usr/bin/env -i \
            "PATH=$work/bin:/usr/sbin:/usr/bin:/sbin:/bin" LC_ALL=C \
            LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 LUMINOR_LAB_W2_CAPTURE_ONLY=1 "LUMINOR_LAB_W2_DEFERRED_CODEC=$codec" \
            "LUMINOR_REINVITE_CANCEL_SIDE=$side" \
            bash "$work/lab/run-p2-deferred-reinvite.sh" "$work/modules" "$media/rtpengine" \
            "$case_out" deferred >"$case_out.log" 2>&1
        grep -Fx 'W2_CAPTURE_READY_FOR_OFFLINE_AUDIT' "$case_out.log"
    done
done
