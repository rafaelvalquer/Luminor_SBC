#!/usr/bin/env bash
# Boot-time fixture entry point, for a fresh QEMU guest with no NIC.
set -Eeuo pipefail
umask 077
export LC_ALL=C DEBIAN_FRONTEND=noninteractive
[[ $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ $(systemd-detect-virt) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
[[ $(ip -o link show | cut -d: -f2 | xargs) == lo ]]
[[ -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
input=/mnt/luminor-proof-input
evidence=/mnt/luminor-proof-evidence
storage=/var/lib/luminor-observability
for mount in "$input" "$evidence" "$storage"; do
    mountpoint -q "$mount"
    [[ $(findmnt -n -o FSTYPE -T "$mount") == ext4 ]]
done
[[ $(findmnt -n -o OPTIONS -T "$input") =~ (^|,)ro(,|$) ]]
[[ ! -e $evidence/check.status ]]
mode=prepare
if [[ -e $evidence/prepare.status ]]; then
    [[ $(cat "$evidence/prepare.status") == 0 ]]
    mode=check
fi
exec >>"$evidence/$mode.log" 2>&1
completed=0
finish() {
    local status=$?
    trap - EXIT
    if ((status == 0 && !completed)); then status=1; fi
    printf '%s\n' "$status" >"$evidence/$mode.status"
    sync
    printf 'LUMINOR_W2_REBOOT_%s_STATUS=%s\n' "${mode^^}" "$status" >/dev/ttyS0
    systemctl poweroff --no-block || exit 1
    exit "$status"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
(cd "$input" && sha256sum --check --strict --quiet SHA256SUMS)
printf 'boot_id=%s\n' "$(cat /proc/sys/kernel/random/boot_id)"
# Probe native systemd credential delivery with a synthetic value before the SBC.
probe=$(mktemp /run/luminor-proof-credential.XXXXXXXX)
printf '%s\n' 'luminor-fixture-probe' >"$probe"
probe_status=0
systemd-run --wait --pipe --collect --quiet --property=User=nobody \
    --property=Type=oneshot --property=NoNewPrivileges=yes --property=ProtectSystem=strict \
    --property=ProtectHome=yes --property=PrivateTmp=yes --property=PrivateDevices=yes \
    --property='RestrictAddressFamilies=AF_UNIX AF_INET' \
    --property="LoadCredential=fixture-probe:$probe" /bin/bash -eu -c '
        printf "probe_uid=%s\n" "$(id -u)"
        test -n "${CREDENTIALS_DIRECTORY:-}"
        stat -c "%a %u %g %n" "$CREDENTIALS_DIRECTORY" "$CREDENTIALS_DIRECTORY/fixture-probe"
        test "$(cat "$CREDENTIALS_DIRECTORY/fixture-probe")" = luminor-fixture-probe
        printf "W2_NATIVE_CREDENTIAL=PASS\n"
    ' >"$evidence/$mode-credential.log" 2>&1 || probe_status=$?
rm -f -- "$probe"
((probe_status == 0))
if [[ $mode == prepare ]]; then
    [[ ! -e /etc/luminor/sbc && ! -e /opt/luminor/sbc/alpha/current ]]
    for package in opensips rtpengine-daemon postgresql-17; do
        if dpkg-query -s "$package" 2>/dev/null | grep -Fxq 'Status: install ok installed'; then exit 1; fi
    done
    bundle=$input/bundle
    digest=$(sha256sum "$bundle/SHA256SUMS" | cut -d' ' -f1)
    args=(--release-dir "$bundle" --manifest-sha256 "$digest" --profile "$input/profile.json"
        --media "$input/rtpengine.conf" --private-ip 192.168.56.20 --node fixture-node --offline
        --observability-storage "$storage" --rtcp-w2-capture-id 271 --rtcp-w2-deferred)
    scratch_clean() {
        [[ -z $(find /var/tmp -maxdepth 1 -type d -name 'luminor-unified.*' -print -quit) ]]
    }
    if bash "$bundle/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$(printf '%064d' 0)" --validate-input >"$evidence/preflight-negative.log" 2>&1; then
        exit 1
    fi
    grep -Fq 'release manifest digest mismatch' "$evidence/preflight-negative.log"
    scratch_clean
    bash "$bundle/installer/install-v0.1.sh" "${args[@]}" --validate-input >"$evidence/preflight.log" 2>&1
    scratch_clean
    bash "$bundle/installer/install-v0.1.sh" "${args[@]}" >"$evidence/install.log" 2>&1
    scratch_clean
fi
bash "$input/lab/verify-p7-w2-deferred-reboot.sh" "$mode" "$storage" "$input/profile.json" 271 "$evidence/proof"
completed=1
