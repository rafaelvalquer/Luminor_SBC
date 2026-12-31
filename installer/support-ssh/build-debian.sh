#!/usr/bin/env bash
set -euo pipefail
umask 077
export LC_ALL=C

[[ $# == 1 ]] || { printf 'Uso: %s DIRETORIO_DE_SAIDA\n' "$0" >&2; exit 2; }
. /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 && $(dpkg --print-architecture) == amd64 && $(uname -m) == x86_64 ]] ||
    { printf '%s\n' 'Compile o suporte SSH em Debian 13 amd64.' >&2; exit 1; }

repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd -P)
out=$(realpath -m -- "$1")
authority=$repo/installer/support-ssh/authority.pem
fingerprint=$(openssl x509 -in "$authority" -noout -fingerprint -sha256)
fingerprint=${fingerprint#*=}
[[ ${fingerprint//:/} == EF03071E3797C9FB42AAB9D803C89E3AC3FEEA8C9C31E2358BD10DB304D6E4CD ]] ||
    { printf '%s\n' 'A CA pública do suporte SSH não corresponde à impressão digital aprovada.' >&2; exit 1; }

install -d "$out"
cd "$repo"
CGO_ENABLED=0 GOOS=linux GOARCH=amd64 GOTOOLCHAIN=local go build -trimpath -buildvcs=false \
    -o "$out/luminor-support-ssh" ./apps/support-ssh
cc -shared -fPIC -O2 -D_FORTIFY_SOURCE=2 -fstack-protector-strong \
    -Wl,-z,relro,-z,now -Wall -Wextra -Werror \
    -o "$out/pam_luminor_support.so" installer/support-ssh/pam_luminor_support.c -lpam
# Normalize Windows checkouts before hashing and matching the OpenSSH template.
sed 's/\r$//' installer/support-ssh/luminor-support-sshd.pam >"$out/luminor-support-sshd"
sed 's/\r$//' installer/support-ssh/sshd_config.example >"$out/sshd_config.example"
chmod 0644 "$out/luminor-support-sshd" "$out/sshd_config.example"
openssl x509 -in "$authority" -out "$out/authority.pem"

(
    cd "$out"
    sha256sum -- luminor-support-ssh pam_luminor_support.so luminor-support-sshd \
        sshd_config.example authority.pem > SHA256SUMS
)
