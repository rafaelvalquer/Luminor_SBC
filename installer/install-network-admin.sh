#!/bin/bash
set -euo pipefail
umask 077
if (( EUID != 0 )); then
    printf 'Execute como root no SBC Debian.\n' >&2
    exit 77
fi

bundle=$(readlink -e /opt/luminor/sbc/alpha/current)
[[ $bundle == /opt/luminor/sbc/alpha/releases/* ]]
cd -- "$bundle"
entries=$(grep -E '^[0-9a-f]{64}  (bin/luminor-network-admin|network-admin/luminor-network-admin\.service)$' SHA256SUMS)
test "$(printf '%s\n' "$entries" | wc -l)" -eq 2
printf '%s\n' "$entries" | sha256sum --strict --quiet -c -
test -x bin/luminor-network-admin
test -f network-admin/luminor-network-admin.service
systemctl is-active --quiet systemd-networkd.service
for competing in NetworkManager.service networking.service; do
    if systemctl is-active --quiet "$competing"; then
        printf 'Gerenciador concorrente ativo: %s\n' "$competing" >&2
        exit 69
    fi
done
if ! getent group luminor-network-api >/dev/null; then
    groupadd --system luminor-network-api
fi
install -m 0644 network-admin/luminor-network-admin.service /etc/systemd/system/luminor-network-admin.service
install -d -m 0755 /etc/systemd/system/luminor-sbc-api.service.d
printf '[Service]\nSupplementaryGroups=luminor-network-api\n' >/etc/systemd/system/luminor-sbc-api.service.d/network-admin.conf
chmod 0644 /etc/systemd/system/luminor-sbc-api.service.d/network-admin.conf
systemctl daemon-reload
printf 'Executor instalado. Habilitação e reinício administrativo seguem o procedimento documentado.\n'
