#!/usr/bin/env bash
# Execute under the operator's exclusive Lightsail suite lock.
set -Eeuo pipefail
umask 077
export LC_ALL=C
if (($# != 2 || EUID != 0)); then
    echo 'Usage under aws-suite.lock: verify-p7-w2-transport-lightsail.sh STAGING_DIR BUNDLE_SHA256' >&2
    exit 2
fi
input=$(realpath -e -- "$1")
expected=$2
[[ $expected =~ ^[a-f0-9]{64}$ && $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(uname -m) == x86_64 && -f $input/bundle.tgz ]]
cd "$input"
printf '%s  bundle.tgz\n' "$expected" | sha256sum --check --strict
mkdir -m 0700 runtime evidence
run="$input/runtime"
out="$input/evidence"
baseline_ready=0
snapshot() {
    ip -o link show || return 1
    ip -o addr show | sed -E 's/(valid_lft|preferred_lft) [0-9]+sec/\1 <lifetime>/g' || return 1
    { ip -4 route show table all && ip -6 route show table all; } | sed -E 's/ expires [0-9]+sec//g' || return 1
    ss -H -lntu | awk '{ print $1, $2, $5, $6 }' | sort || return 1
    ip netns list | awk '{print $1}' | sort || return 1
    sha256sum /etc/luminor/sbc/{opensips.cfg,rtpengine.conf} /var/lib/dpkg/status || return 1
    systemctl show ssh.service luminor-sbc-alpha.target luminor-sbc-api.service \
        luminor-sbc-agent.service postgresql@17-main.service luminor-sbc-signaling.service \
        luminor-sbc-media.service -p Id -p ActiveState -p SubState -p MainPID || return 1
    nft list ruleset | sed -E 's/counter packets [0-9]+ bytes [0-9]+/counter/g; s/ expires [^ ]+//g' | sha256sum || return 1
    curl --fail --silent --max-time 5 --output /dev/null --write-out 'alpha=%{http_code}\n' http://127.0.0.1:8080/
}
finish() {
    local status=$?
    trap - EXIT
    if ((baseline_ready)); then
        if ! snapshot > "$out/after.txt"; then status=1; fi
        if ! diff -u "$out/before.txt" "$out/after.txt" > "$out/invariants.diff"; then status=1; fi
    else
        status=1
    fi
    touch "$out/status"
    if ! chown --reference="$input" -R "$out"; then status=1; fi
    printf '%s\n' "$status" > "$out/status"
    if ((status == 0)); then printf 'LIGHTSAIL_TRANSPORT_LEDGER=PASS\n'; fi
    exit "$status"
}
trap finish EXIT
tar --extract --gzip --file bundle.tgz --directory "$run" --no-same-owner --no-same-permissions
(cd "$run" && sha256sum --check --quiet --strict SHA256SUMS)
test "$(cat "$run/INSTRUMENTED")" = p7-tm-destroy-observer
snapshot > "$out/before.txt"
grep -Fxq 'alpha=200' "$out/before.txt"
baseline_ready=1
for executable in "$run/bin/opensips" "$run/bin/rtpengine" "$run/modules/tm.so" "$run/modules/b2b_entities.so" "$run/modules/rtp_relay.so"; do
    ldd "$executable"
done > "$out/ldd.txt"
if grep -F 'not found' "$out/ldd.txt"; then exit 3; fi
free -h > "$out/free-before.txt"
for codec in PCMA PCMU; do
    systemd-run --quiet --wait --pipe --collect -p MemoryMax=160M -p TasksMax=96 -p CPUQuota=100% \
        --setenv "PATH=$run/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
        --setenv LUMINOR_LAB_W2_DEFERRED_JOURNAL=1 \
        --setenv LUMINOR_LAB_W2_TM_DESTROY_OBSERVER=1 \
        --setenv "LUMINOR_LAB_W2_DEFERRED_CODEC=$codec" \
        /usr/bin/timeout --kill-after=5s 75s /usr/bin/unshare -mn --propagation private -- \
        bash "$run/lab/run-p2-deferred-reinvite.sh" "$run/modules" "$run/bin/rtpengine" \
        "$out/$codec" deferred > "$out/$codec.log" 2>&1
    cat "$out/$codec/transport-lifecycle.json"
done
free -h > "$out/free-after.txt"
