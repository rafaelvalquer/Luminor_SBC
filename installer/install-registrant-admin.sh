#!/usr/bin/env bash
# Prepare the private editor on a node with the managed REGISTER runtime.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 0 ]] || { echo 'Execute como root, sem argumentos.' >&2; exit 77; }

alpha=$(readlink -e /opt/luminor/sbc/alpha/current)
[[ $alpha == /opt/luminor/sbc/alpha/releases/* ]]
cd -- "$alpha"
test -f /etc/luminor/sbc/registrant.enabled
test -f /etc/luminor/sbc/registrant-bindings.json
test -f /usr/lib/luminor/sbc/registrant.py
grep -Fxq 'registrant-unix-v1' /etc/luminor/sbc/registrant.enabled
entries=$(grep -E '^[0-9a-f]{64}  (registrant-admin/(broker\.py|registrant\.py|preflight-existing\.py|luminor-registrant-admin\.service)|opensips/opensips-runtime\.sh)$' SHA256SUMS)
test "$(printf '%s\n' "$entries" | wc -l)" -eq 5
printf '%s\n' "$entries" | sha256sum --strict --quiet -c -
wrapper=/etc/luminor/sbc/opensips-registrant-runtime.sh
staged=$(mktemp)
trap 'rm -f -- "$staged"' EXIT
python3 -IB "$alpha/registrant-admin/preflight-existing.py" --stage-admin-launcher >"$staged"
if [[ -e $wrapper || -L $wrapper ]]; then
    [[ ! -L $wrapper && $(stat -c '%u:%g:%a:%h' "$wrapper") == 0:0:755:1 ]]
    cmp -s "$staged" "$wrapper"
else
    install -m 0755 "$staged" "$wrapper"
fi
python3 -IB "$alpha/registrant-admin/preflight-existing.py" --check-admin-artifact
group=luminor-registrant-api
getent group "$group" >/dev/null || groupadd --system "$group"
unit_dir=/etc/systemd/system
signal="$unit_dir/luminor-sbc-signaling.service.d"
api="$unit_dir/luminor-sbc-api.service.d"
install -d -m 0755 -- "$signal" "$api"
install -m 0644 -- registrant-admin/luminor-registrant-admin.service "$unit_dir/"
cat >"$signal/registrant-console.conf" <<'UNIT'
[Service]
Environment=LUMINOR_REGISTRANT_ADMIN=1
BindReadOnlyPaths=/etc/luminor/sbc/opensips-registrant-runtime.sh:/usr/lib/luminor/sbc/opensips-runtime.sh
UNIT
cat >"$api/registrant-console.conf" <<'UNIT'
[Service]
SupplementaryGroups=luminor-registrant-api
UNIT
chmod 0644 "$signal/registrant-console.conf" "$api/registrant-console.conf"
systemctl daemon-reload
systemctl enable luminor-registrant-admin.service
echo 'Broker preparado. Os serviços passam a usar a integração na próxima inicialização planejada.'
