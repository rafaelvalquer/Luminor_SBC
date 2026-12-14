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
systemctl start postgresql@17-main.service
pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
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
    --cdr-node "$node" --cdr-generation "$(openssl rand -hex 16)" \
    --cdr-socket "$socket" --sip-ladder-trunk pbx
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
