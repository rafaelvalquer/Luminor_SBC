#!/usr/bin/env bash
# Restore the lab backup after a fresh installation, using the bundle telemetry helper.
set -euo pipefail
umask 077
export LC_ALL=C
input=${1:?input directory}
evidence=${2:?evidence directory}
backup=${3:?read-only backup directory}
[[ $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ ${LUMINOR_CLEAN_VM:-0} == 1 && $(systemd-detect-virt --vm) == qemu ]]
[[ $backup == /opt/lab-backup && $(findmnt -n -o OPTIONS -T "$backup") =~ (^|,)ro(,|$) ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
(cd "$backup" && sha256sum --check --strict --quiet SHA256SUMS)
release=$(cat "$backup/revision.txt")
app=/opt/luminor/sbc/alpha/current
config=/etc/luminor/sbc
[[ $(cat "$app/COMMIT") == "$release" ]]
[[ $(cat "$config/cdr-spool.env") == LUMINOR_CDR_NODE=unified-node ]]
mapfile -t trace_env <"$config/sip-trace.env"
[[ ${#trace_env[@]} == 2 && ${trace_env[0]} == LUMINOR_SIP_TRACE_NODE=unified-node ]]
[[ ${trace_env[1]} == LUMINOR_SIP_TRACE_LISTENERS=192.168.56.20:5060,127.0.0.1:15060 ]]
listeners=${trace_env[1]#*=}
pg() { runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
counts() {
    pg -c 'SELECT (SELECT count(*) FROM luminor.commercial_session),(SELECT count(*) FROM luminor.cdr_milestone),(SELECT count(*) FROM luminor.sip_trace_message)'
}
systemctl stop luminor-sbc-signaling.service luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service \
    luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service postgresql@17-main.service
systemctl start postgresql@17-main.service
[[ $(counts) == '0|0|0' ]]
runuser -u postgres -- dropdb luminor_alpha
runuser -u postgres -- createdb luminor_alpha
runuser -u postgres -- pg_restore --exit-on-error --single-transaction --no-owner --no-privileges \
    --dbname=luminor_alpha <"$backup/backup.dump"
[[ $(counts) == "$(cat "$backup/counts.txt")" ]]
install -m 0600 "$backup/totp-key" "$backup/initial-admin-password" "$config/alpha/"
bundle=$(mktemp -d)
trap 'rm -rf -- "$bundle"' EXIT
tar -xzf "$input/alpha.tar.gz" -C "$bundle"
bash "$input/lab/install-alpha-console.sh" "$release" "$bundle" >"$evidence/alpha-restored.log" 2>&1
bash "$input/installer/install-telemetry.sh" unified-node "$listeners" 1
install -m 0644 "$backup/opensips.cfg" "$backup/rtpengine.conf" "$config/"
systemctl restart luminor-sbc-media.service luminor-sbc-signaling.service
counts >"$evidence/restored-counts.txt"
(cd "$backup" && sha256sum backup.dump opensips.cfg rtpengine.conf profile.json) >"$evidence/restored.sha256"
