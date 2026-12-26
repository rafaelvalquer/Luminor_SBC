#!/usr/bin/env bash
# Instala e valida o bundle r2 em dois boots de um guest descartável.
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
uuids=$(for mount in / "$input" "$evidence" "$storage"; do findmnt -n -o UUID -T "$mount"; done)
[[ $(printf '%s\n' "$uuids" | sed '/^$/d' | sort -u | wc -l) == 4 ]]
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
    printf 'LUMINOR_R2_REBOOT_%s_STATUS=%s\n' "${mode^^}" "$status" >/dev/ttyS0
    systemctl poweroff --no-block || exit 1
    exit "$status"
}
trap finish EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
trap 'status=$?; printf "R2_GUEST_FAIL line=%s status=%s\n" "$LINENO" "$status" >&2' ERR
(cd "$input" && sha256sum --check --strict --quiet SHA256SUMS)
printf 'boot_id=%s\n' "$(cat /proc/sys/kernel/random/boot_id)"
bash "$input/lab/verify-systemd-native-credentials.sh" >"$evidence/$mode-credential.log" 2>&1

if [[ $mode == prepare ]]; then
    [[ ! -e /etc/luminor/sbc && ! -e /opt/luminor/sbc/alpha/current ]]
    for package in opensips rtpengine-daemon postgresql-17; do
        if dpkg-query -s "$package" 2>/dev/null | grep -Fxq 'Status: install ok installed'; then exit 1; fi
    done
    bundle=$input/bundle
    digest=$(sha256sum "$bundle/SHA256SUMS" | cut -d' ' -f1)
    args=(--release-dir "$bundle" --manifest-sha256 "$digest" --profile "$input/profile.json"
        --media "$input/rtpengine.conf" --private-ip 192.168.56.20 --node fixture-node --offline
        --observability-storage "$storage")
    config_debs=("$bundle/packages/"luminor-sbc-config_*.deb)
    [[ ${#config_debs[@]} == 1 ]]
    verified_message='Routing provenance r2 release artifacts and input profile verified'
    case $(dpkg-deb -f "${config_debs[0]}" X-Luminor-RTCP-W2-Activation) in
        '') ;;
        paired-codec-defer-v1)
            args+=(--rtcp-w2-capture-id 271 --rtcp-w2-deferred)
            verified_message='RTCP W2 deferred package pair and selected input verified'
            ;;
        *) exit 69 ;;
    esac
    scratch_clean() {
        [[ -z $(find /var/tmp -maxdepth 1 -type d -name 'luminor-unified.*' -print -quit) ]]
    }
    dpkg-query -W >"$evidence/packages-before-preflight.txt"
    if bash "$bundle/installer/install-v0.1.sh" "${args[@]}" --manifest-sha256 "$(printf '%064d' 0)" --validate-input >"$evidence/preflight-negative.log" 2>&1; then
        exit 1
    fi
    grep -Fq 'release manifest digest mismatch' "$evidence/preflight-negative.log"
    scratch_clean
    bash "$bundle/installer/install-v0.1.sh" "${args[@]}" --validate-input >"$evidence/preflight.log" 2>&1
    grep -Fxq "$verified_message" "$evidence/preflight.log"
    scratch_clean
    dpkg-query -W >"$evidence/packages-after-preflight.txt"
    cmp "$evidence/packages-before-preflight.txt" "$evidence/packages-after-preflight.txt"
    bash "$bundle/installer/install-v0.1.sh" "${args[@]}" >"$evidence/install.log" 2>&1
    scratch_clean
    dpkg-query -W >"$evidence/packages-installed.txt"
fi
bash "$input/lab/verify-p7-routing-r2-persistent.sh" "$mode" "$storage" "$input/profile.json" "$evidence/proof"
if [[ $mode == check ]]; then
    current_debs=("$input/bundle/packages/"luminor-sbc-cdr-spool_*.deb)
    [[ ${#current_debs[@]} == 1 && -f ${current_debs[0]} && -f $input/legacy-spool.deb ]]
    bash "$input/lab/verify-p7-routing-r2-persistent-downgrade.sh" "$storage" "$input/profile.json" \
        "$evidence/proof/downgrade" "$input/legacy-spool.deb" "${current_debs[0]}"
fi
completed=1
