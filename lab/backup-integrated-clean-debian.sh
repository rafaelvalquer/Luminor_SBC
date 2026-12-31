#!/usr/bin/env bash
# Build a private recovery fixture from the preceding disposable guest only.
set -euo pipefail
umask 077
export LC_ALL=C
destination=${1:?backup directory}
[[ $EUID == 0 && $(ps -p 1 -o comm=) == systemd ]]
if [[ ${LUMINOR_CLEAN_VM:-0} == 1 ]]; then
    [[ $(systemd-detect-virt --vm) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
else
    [[ $(cat /run/systemd/container) == systemd-nspawn ]]
fi
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip route show default) && -z $(ip -6 route show default) ]]
[[ -d $destination && -z $(find "$destination" -mindepth 1 -maxdepth 1 -print -quit) ]]
app=/opt/luminor/sbc/alpha/current
config=/etc/luminor/sbc
[[ -f $app/COMMIT && -f $config/opensips.cfg && -f $config/rtpengine.conf ]]
if [[ -e $config/registrant.enabled || -L $config/registrant.enabled ]] ||
   grep -Fqx '# luminor-requires: registrant-unix-v1' "$config/opensips.cfg"; then
    printf 'O backup integrado ainda não inclui a base protegida do REGISTER.\n' >&2
    exit 1
fi
# Derive identity from the installed package pair before touching configuration or DB.
ng_modules=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-opensips-modules)
ng_config=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-config)
ng_manifest=/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256
ng_env=/etc/luminor/sbc/ng-context-identity.env
ng_launcher=/usr/lib/luminor/sbc/opensips-runtime.sh
ng_flags=()
if [[ $ng_modules == v1 && $ng_config == v1 ]]; then
    [[ -f $ng_manifest && ! -L $ng_manifest && -f $ng_env && ! -L $ng_env &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_manifest") == 0:0:644:1 &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_env") == 0:0:600:1 ]] &&
        printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_env" - ||
        { echo 'Invalid persistent B2B NG identity selection' >&2; exit 69; }
    export LUMINOR_B2B_NG_CONTEXT_IDENTITY=1
    ng_flags+=(--ng-context-identity)
elif [[ $ng_modules || $ng_config || -e $ng_manifest || -L $ng_manifest ||
        -e $ng_env || -L $ng_env || ${LUMINOR_B2B_NG_CONTEXT_IDENTITY:-0} != 0 ]]; then
    echo 'Incompatible B2B NG identity package selection' >&2
    exit 69
fi
check_ng_fixture() {
    if ((${#ng_flags[@]})); then
        "$ng_launcher" --check-ng-identity-artifact "$1"
    elif grep -Eq '^# luminor-requires: b2b-ng-context-identity|^[[:space:]]*modparam[[:space:]]*\([[:space:]]*[^,]+,[[:space:]]*"b2b_ng_context_identity"' "$1"; then
        echo 'Recovery configuration requires B2B NG identity v1 packages' >&2
        return 69
    fi
}
check_ng_fixture "$config/opensips.cfg"
systemctl start postgresql@17-main.service
pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
if [[ $(pg -c "SELECT EXISTS (SELECT FROM luminor.users u
    WHERE to_jsonb(u)->>'password_change_required' = 'true')") != f ]]; then
    echo 'Conclua a primeira troca de senha do administrador antes do backup.' >&2
    exit 69
fi
[[ $(pg -c 'SELECT count(*) FROM luminor.commercial_session') == 1 ]]
python3 - "$app/fixtures/p1-trunks.example.json" "$destination/profile.json" <<'PY'
import json
import sys
from pathlib import Path

source, destination = map(Path, sys.argv[1:])
profile = json.loads(source.read_text())
matched = [rule for rule in profile['routes'] if rule.get('number') == '7000']
assert len(matched) == 1 and matched[0]['outbound'] == 'operator_a'
assert all(rule.get('number') != '7042' for rule in profile['routes'])
matched[0]['number'] = '7042'
destination.write_text(json.dumps(profile, indent=2) + '\n')
PY
node=clean-node
socket=/run/luminor-clean-evi/events.sock
if [[ -S /run/luminor-sbc-evi/events.sock ]]; then
    [[ $(cat "$config/cdr-spool.env") =~ ^LUMINOR_CDR_NODE=([A-Za-z0-9][A-Za-z0-9_.-]{0,63})$ ]]
    node=${BASH_REMATCH[1]}
    socket=/run/luminor-sbc-evi/events.sock
else
    install -d -m 0750 -o luminor_cdr_writer -g luminor-clean-evi /run/luminor-clean-evi
fi
python3 -B "$app/opensips/compile-trunks.py" "$destination/profile.json" --out "$destination/opensips.cfg" \
    "${ng_flags[@]}" --cdr-node "$node" --cdr-generation "$(openssl rand -hex 16)" \
    --cdr-socket "$socket" --sip-ladder-trunk pbx
check_ng_fixture "$destination/opensips.cfg"
install -m 0644 "$destination/opensips.cfg" "$config/opensips.cfg"
ip link set lo up
for ip in 192.168.56.{10,20,30}; do ip addr replace "$ip/32" dev lo; done
systemctl start luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service
systemctl restart luminor-sbc-signaling.service
for _ in {1..50}; do
    if ss -Hlun 'sport = :5060' | grep -Fq 192.168.56.20:5060; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -Fq 192.168.56.20:5060
cmp -s "$destination/opensips.cfg" "$config/opensips.cfg"
install -m 0600 "$config/rtpengine.conf" "$destination/rtpengine.conf"
install -m 0600 "$config/alpha/totp-key" "$destination/totp-key"
install -m 0600 "$config/alpha/initial-admin-password" "$destination/initial-admin-password"
install -m 0600 "$app/COMMIT" "$destination/revision.txt"
pg -c 'SELECT (SELECT count(*) FROM luminor.commercial_session), (SELECT count(*) FROM luminor.cdr_milestone), (SELECT count(*) FROM luminor.sip_trace_message)' >"$destination/counts.txt"
runuser -u postgres -- pg_dump --format=custom --no-owner --no-acl luminor_alpha >"$destination/backup.dump"
(cd "$destination" && sha256sum backup.dump opensips.cfg rtpengine.conf profile.json revision.txt counts.txt totp-key initial-admin-password >SHA256SUMS)
printf 'BACKUP_READY DID=7042\n'
