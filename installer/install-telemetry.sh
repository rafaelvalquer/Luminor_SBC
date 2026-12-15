#!/usr/bin/env bash
# Provision the local CDR writer and optional SIP Ladder for the unified installer.
set -euo pipefail
umask 077
[[ $EUID == 0 && $# == 3 ]]
node=$1
listeners=$2
ladder=$3
[[ $node =~ ^[A-Za-z0-9][A-Za-z0-9_.-]{0,63}$ && $ladder =~ ^[01]$ ]]
config=/etc/luminor/sbc
pg() { runuser -u postgres -- psql -Xq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
for role in luminor_cdr_writer luminor_sip_trace_writer; do
    if ! id "$role" >/dev/null 2>&1; then
        useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$role"
    fi
done
if ! getent group luminor-sbc-evi >/dev/null; then groupadd --system luminor-sbc-evi; fi
install -d -m 0755 /etc/tmpfiles.d
printf '%s\n' 'd /run/luminor-sbc-evi 0750 luminor_cdr_writer luminor-sbc-evi -' >/etc/tmpfiles.d/luminor-sbc-evi.conf
chmod 0644 /etc/tmpfiles.d/luminor-sbc-evi.conf
systemd-tmpfiles --create /etc/tmpfiles.d/luminor-sbc-evi.conf
pg <<'SQL'
SELECT 'CREATE ROLE luminor_cdr_writer LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='luminor_cdr_writer') \gexec
SELECT 'CREATE ROLE luminor_sip_trace_writer LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='luminor_sip_trace_writer') \gexec
GRANT CONNECT ON DATABASE luminor_alpha TO luminor_cdr_writer, luminor_sip_trace_writer;
GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer, luminor_sip_trace_writer;
GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.cdr_milestone TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.call_routing_attempt TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.routing_admission TO luminor_cdr_writer;
GRANT UPDATE (observed_us,sip_response,producer_sequence) ON luminor.cdr_milestone TO luminor_cdr_writer;
GRANT SELECT, INSERT, UPDATE (first_us,last_us,partial), DELETE ON luminor.sip_trace TO luminor_sip_trace_writer;
GRANT SELECT, INSERT, UPDATE (expired_us), DELETE ON luminor.sip_trace_expired TO luminor_sip_trace_writer;
GRANT SELECT, INSERT, UPDATE (leg, attempt) ON luminor.sip_trace_message TO luminor_sip_trace_writer;
GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO luminor_sip_trace_writer;
GRANT SELECT ON luminor.sip_trace,luminor.sip_trace_expired,luminor.cdr_milestone TO luminor_alpha_api;
GRANT SELECT ON luminor.call_routing_attempt TO luminor_alpha_api;
GRANT SELECT ON luminor.routing_admission TO luminor_alpha_api;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO luminor_alpha_api;
GRANT SELECT (trace_id,id,observed_us,leg,direction,attempt,method,cseq,status,diagnostic_transport,diagnostic_sip_bytes) ON luminor.sip_trace_message TO luminor_alpha_api;
SQL

printf 'LUMINOR_CDR_NODE=%s\n' "$node" >"$config/cdr-spool.env"
printf 'host=/var/run/postgresql dbname=luminor_alpha user=luminor_cdr_writer sslmode=disable\n' >"$config/cdr-postgres-dsn"
for unit in signaling cdr-spool sip-trace; do
    install -d -m 0755 "/etc/systemd/system/luminor-sbc-$unit.service.d"
done
cat >/etc/systemd/system/luminor-sbc-signaling.service.d/integrated.conf <<'UNIT'
[Unit]
Wants=luminor-sbc-cdr-spool.service
After=luminor-sbc-cdr-spool.service
[Service]
DynamicUser=no
User=opensips
Group=opensips
SupplementaryGroups=luminor-sbc-evi
UNIT
cat >/etc/systemd/system/luminor-sbc-cdr-spool.service.d/integrated.conf <<UNIT
[Unit]
Wants=postgresql@17-main.service
After=systemd-tmpfiles-setup.service postgresql@17-main.service
[Service]
DynamicUser=no
User=luminor_cdr_writer
SupplementaryGroups=luminor-sbc-evi
ReadWritePaths=/run/luminor-sbc-evi
ExecStart=
ExecStart=/opt/luminor/sbc/bin/luminor-cdr-spool --node $node --state-dir /var/lib/luminor-cdr-spool --admission-socket /run/luminor-cdr-admission/events.sock --evi-socket /run/luminor-sbc-evi/events.sock --evi-uid $(id -u opensips) --evi-gid $(getent group luminor-sbc-evi | cut -d: -f3)
UNIT
if ((ladder)); then
    printf 'LUMINOR_SIP_TRACE_NODE=%s\nLUMINOR_SIP_TRACE_LISTENERS=%s\n' "$node" "$listeners" >"$config/sip-trace.env"
    printf 'host=/var/run/postgresql dbname=luminor_alpha user=luminor_sip_trace_writer sslmode=disable\n' >"$config/sip-trace-postgres-dsn"
    cat >/etc/systemd/system/luminor-sbc-sip-trace.service.d/integrated.conf <<'UNIT'
[Unit]
Wants=postgresql@17-main.service
After=postgresql@17-main.service
[Service]
DynamicUser=no
User=luminor_sip_trace_writer
UNIT
fi
chmod 0644 /etc/systemd/system/luminor-sbc-{signaling,cdr-spool}.service.d/integrated.conf
if ((ladder)); then chmod 0644 /etc/systemd/system/luminor-sbc-sip-trace.service.d/integrated.conf; fi
systemctl daemon-reload
systemctl enable --now luminor-sbc-cdr-spool.service
if ((ladder)); then systemctl enable --now luminor-sbc-sip-trace.service; fi
for _ in {1..50}; do
    if [[ -S /run/luminor-sbc-evi/events.sock ]]; then break; fi
    sleep .1
done
[[ -S /run/luminor-sbc-evi/events.sock ]]
