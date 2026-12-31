#!/usr/bin/env bash
set -euo pipefail
repo=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/../.." && pwd)
out=$(realpath -- "${1:?Informe o diretório de saída}")
install -d "$out"
cd "$repo"
CGO_ENABLED=0 go build -trimpath -o "$out/luminor-support-ssh" ./apps/support-ssh
cc -shared -fPIC -O2 -D_FORTIFY_SOURCE=2 -fstack-protector-strong \
    -Wl,-z,relro,-z,now -Wall -Wextra -Werror \
    -o "$out/pam_luminor_support.so" installer/support-ssh/pam_luminor_support.c -lpam
install -m 0644 installer/support-ssh/luminor-support-sshd.pam "$out/luminor-support-sshd"
install -m 0644 installer/support-ssh/sshd_config.example "$out/sshd_config.example"
(
    cd "$out"
    sha256sum luminor-support-ssh pam_luminor_support.so luminor-support-sshd sshd_config.example > SHA256SUMS
)
