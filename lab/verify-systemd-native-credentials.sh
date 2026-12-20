#!/usr/bin/env bash
# Verifica a entrega nativa de uma credencial fictícia antes de instalar o SBC.
set -Eeuo pipefail
umask 077
export LC_ALL=C

if [[ $EUID != 0 || $(cat /proc/1/comm) != systemd ]]; then
    printf 'BLOCKED: execute como root em um sistema com systemd PID 1\n' >&2
    exit 1
fi

source_file=$(mktemp /run/luminor-credential-probe.XXXXXXXX)
trap 'rm -f -- "$source_file"' EXIT
printf '%s\n' 'luminor-fixture-probe' >"$source_file"

systemctl --version
printf 'virtualization=%s\n' "$(systemd-detect-virt || true)"
printf 'kernel=%s boot_id=%s\n' "$(uname -r)" "$(cat /proc/sys/kernel/random/boot_id)"
findmnt -T /run -o TARGET,SOURCE,FSTYPE,OPTIONS

probe() {
    local label=$1 expected_uid=$2
    shift 2
    printf '\ncase=%s\n' "$label"
    systemd-run --wait --pipe --collect --property=Type=oneshot \
        --property="LoadCredential=fixture-probe:$source_file" "$@" \
        /bin/bash -eu -c '
            test "$(id -u)" = "$1" || exit 1
            printf "uid=%s credential_directory=%s\n" "$(id -u)" "${CREDENTIALS_DIRECTORY:-}"
            test -n "${CREDENTIALS_DIRECTORY:-}" || exit 1
            stat -c "%a %u %g %n" "$CREDENTIALS_DIRECTORY" "$CREDENTIALS_DIRECTORY/fixture-probe" || exit 1
            test "$(cat "$CREDENTIALS_DIRECTORY/fixture-probe")" = luminor-fixture-probe || exit 1
            if [[ $1 != 0 ]]; then
                test ! -r "$2" || exit 1
            fi
        ' probe "$expected_uid" "$source_file"
}

status=0
probe root 0 || status=1
probe distinct-uid "$(id -u nobody)" --property=User=nobody || status=1
probe api-hardening "$(id -u nobody)" --property=User=nobody \
    --property=NoNewPrivileges=yes --property=ProtectSystem=strict \
    --property=ProtectHome=yes --property=PrivateTmp=yes --property=PrivateDevices=yes \
    --property='RestrictAddressFamilies=AF_UNIX AF_INET' || status=1

if ((status != 0)); then
    printf 'NATIVE_CREDENTIAL_PROBE=BLOCKED\n' >&2
    exit 1
fi
printf 'NATIVE_CREDENTIAL_PROBE=PASS\n'
