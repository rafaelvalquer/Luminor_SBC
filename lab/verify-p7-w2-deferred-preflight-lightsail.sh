#!/usr/bin/env bash
# Run under the exclusive Lightsail suite lock. Validate only, without APT or service installation.
set -Eeuo pipefail
umask 077
export LC_ALL=C
[[ $# == 2 && $EUID == 0 ]]
input=$(realpath -e -- "$1")
expected=$2
[[ $expected =~ ^[a-f0-9]{64}$ && $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(uname -m) == x86_64 && -f $input/bundle.tgz ]]
cd "$input"
printf '%s  bundle.tgz\n' "$expected" | sha256sum --check --strict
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
        if [[ $work =~ ^/var/tmp/luminor-w2-deferred-preflight\.[[:alnum:]]+$ ]]; then
            rm -rf -- "$work" || status=1
        else
            status=1
        fi
    fi
    free -h >"$out/free-after.txt" || status=1
    touch "$out/status" || status=1
    chown --reference="$input" -R "$out" || status=1
    printf '%s\n' "$status" >"$out/status"
    if ((status == 0)); then printf 'LIGHTSAIL_W2_DEFERRED_PREFLIGHT=PASS\n'; fi
    exit "$status"
}
trap finish EXIT
work=$(mktemp -d /var/tmp/luminor-w2-deferred-preflight.XXXXXXXX)
snapshot >"$out/before.txt"
grep -Fxq 'alpha=200' "$out/before.txt"
baseline_ready=1
free -h >"$out/free-before.txt"
df -h /var/tmp >"$out/disk-before.txt"

# The disposable run has a private network/mount namespace and a hard memory limit.
systemd-run --quiet --wait --pipe --collect -p MemoryHigh=96M -p MemoryMax=128M \
    -p TasksMax=48 -p CPUQuota=50% -p Nice=10 -p RuntimeMaxSec=120s \
    unshare --mount --net bash -s "$work" "$input" <<'SH' >"$out/preflight.log" 2>&1
set -euo pipefail
mount --make-rprivate /
work=$1
input=$2
tar -xzf "$input/bundle.tgz" --no-same-owner --no-same-permissions -C "$work"
mkdir -p "$work/run/lock" "$work/storage"
mount --bind "$work/run" /run
mount -t tmpfs -o size=4m,mode=0755 tmpfs "$work/storage"
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
bundle=$work/bundle
digest=$(sha256sum "$bundle/SHA256SUMS" | cut -d' ' -f1)
bash "$bundle/installer/install-v0.1.sh" --validate-input --offline --release-dir "$bundle" --manifest-sha256 "$digest" \
    --profile "$work/profile.json" --media "$work/rtpengine.conf" --private-ip 192.168.56.20 --node fixture-node \
    --observability-storage "$work/storage" --rtcp-w2-capture-id 271 --rtcp-w2-deferred
SH
grep -Fx 'RTCP W2 deferred package pair and selected input verified' "$out/preflight.log"
