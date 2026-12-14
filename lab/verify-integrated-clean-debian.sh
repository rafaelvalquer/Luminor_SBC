#!/usr/bin/env bash
# Integrate the packaged SBC in a disposable, private Debian systemd guest.
set -euo pipefail
umask 077
export LC_ALL=C
input=${1:?input directory}
evidence=${2:?evidence directory}
[[ $EUID == 0 && $(ps -p 1 -o comm=) == systemd && $(cat /run/systemd/container) == systemd-nspawn ]]
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
resume=${LUMINOR_CLEAN_RESUME:-0}
[[ $resume == 0 || $resume == 1 ]]
if [[ $resume == 0 ]]; then
    [[ ! -e /opt/luminor/sbc/alpha/current && ! -e /etc/luminor/sbc/opensips.cfg ]]
fi
[[ -z $(dpkg --audit) && $(findmnt -n -o OPTIONS -T "$input") =~ (^|,)ro(,|$) ]]
[[ -z $(dpkg-query -W -f='${db:Status-Abbrev}\n' xserver-xorg-core xwayland gdm3 2>/dev/null | grep '^ii' || true) ]]

mkdir -p "$evidence"
dpkg-query -W opensips opensips-auth-modules rtpengine-daemon luminor-sbc-config \
    luminor-sbc-opensips-modules luminor-sbc-rtpengine luminor-sbc-cdr-spool luminor-sbc-sip-trace postgresql-17 >"$evidence/packages.txt"
(cd "$input/packages" && sha256sum -c --strict SHA256SUMS) >"$evidence/package-integrity.txt"
work=$(mktemp -d /run/luminor-clean.XXXXXXXX)
bundle=$work/alpha
mkdir "$bundle"
tar -xzf "$input/alpha.tar.gz" -C "$bundle"
release=$(cat "$bundle/COMMIT")
ip link set lo up
for ip in 192.168.56.{10,20,30}; do ip addr replace "$ip/32" dev lo; done
if [[ $resume == 0 ]]; then
    if [[ ! -d /etc/postgresql/17/main ]]; then pg_createcluster 17 main; fi
    bash "$input/install-alpha-console.sh" "$release" "$bundle" >"$evidence/alpha-install.log" 2>&1
    printf '%s\n' "$release" >"$evidence/revision.txt"
else
    [[ $(cat "$evidence/revision.txt") == "$release" && $(readlink /opt/luminor/sbc/alpha/current) == "releases/$release" ]]
fi

pg() { runuser -u postgres -- psql -Xq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
for role in luminor_cdr_writer luminor_sip_trace_writer; do
    if ! id "$role" >/dev/null 2>&1; then
        useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$role"
    fi
done
if ! getent group luminor-clean-evi >/dev/null; then groupadd --system luminor-clean-evi; fi
install -d -m 0750 -o luminor_cdr_writer -g luminor-clean-evi /run/luminor-clean-evi
pg <<'SQL'
SELECT 'CREATE ROLE luminor_cdr_writer LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='luminor_cdr_writer') \gexec
SELECT 'CREATE ROLE luminor_sip_trace_writer LOGIN' WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname='luminor_sip_trace_writer') \gexec
GRANT CONNECT ON DATABASE luminor_alpha TO luminor_cdr_writer, luminor_sip_trace_writer;
GRANT USAGE ON SCHEMA luminor TO luminor_cdr_writer, luminor_sip_trace_writer;
GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session TO luminor_cdr_writer;
GRANT SELECT, INSERT ON luminor.cdr_milestone TO luminor_cdr_writer;
GRANT UPDATE (observed_us,sip_response,producer_sequence) ON luminor.cdr_milestone TO luminor_cdr_writer;
GRANT SELECT, INSERT, UPDATE (first_us,last_us,partial), DELETE ON luminor.sip_trace TO luminor_sip_trace_writer;
GRANT SELECT, INSERT, UPDATE (expired_us), DELETE ON luminor.sip_trace_expired TO luminor_sip_trace_writer;
GRANT SELECT, INSERT ON luminor.sip_trace_message TO luminor_sip_trace_writer;
GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO luminor_sip_trace_writer;
GRANT SELECT ON luminor.sip_trace,luminor.sip_trace_expired,luminor.cdr_milestone TO luminor_alpha_api;
GRANT SELECT (trace_id,id,observed_us,leg,direction,attempt,method,cseq,status) ON luminor.sip_trace_message TO luminor_alpha_api;
SQL
config=/etc/luminor/sbc
printf 'LUMINOR_CDR_NODE=clean-node\n' >"$config/cdr-spool.env"
printf 'LUMINOR_SIP_TRACE_NODE=clean-node\nLUMINOR_SIP_TRACE_LISTENERS=192.168.56.20:5060\n' >"$config/sip-trace.env"
for entry in 'cdr-postgres-dsn luminor_cdr_writer' 'sip-trace-postgres-dsn luminor_sip_trace_writer'; do
    read -r name role <<<"$entry"
    printf 'host=/var/run/postgresql dbname=luminor_alpha user=%s sslmode=disable\n' "$role" >"$config/$name"
done

for unit in signaling cdr-spool sip-trace; do
    install -d "/etc/systemd/system/luminor-sbc-$unit.service.d"
done
cat >/etc/systemd/system/luminor-sbc-signaling.service.d/clean.conf <<'UNIT'
[Service]
DynamicUser=no
User=opensips
Group=opensips
SupplementaryGroups=luminor-clean-evi
UNIT
cat >/etc/systemd/system/luminor-sbc-cdr-spool.service.d/clean.conf <<UNIT
[Service]
DynamicUser=no
User=luminor_cdr_writer
SupplementaryGroups=luminor-clean-evi
ReadWritePaths=/run/luminor-clean-evi
ExecStart=
ExecStart=/opt/luminor/sbc/bin/luminor-cdr-spool --node clean-node --state-dir /var/lib/luminor-cdr-spool --admission-socket /run/luminor-cdr-admission/events.sock --evi-socket /run/luminor-clean-evi/events.sock --evi-uid $(id -u opensips) --evi-gid $(getent group luminor-clean-evi | cut -d: -f3)
UNIT
cat >/etc/systemd/system/luminor-sbc-sip-trace.service.d/clean.conf <<'UNIT'
[Service]
DynamicUser=no
User=luminor_sip_trace_writer
UNIT
mkdir "$work/profile"
python3 -B "$bundle/opensips/compile-trunks.py" "$bundle/fixtures/p1-trunks.example.json" \
    --out "$work/profile/opensips.cfg" --cdr-node clean-node --cdr-generation "$(openssl rand -hex 16)" \
    --cdr-socket /run/luminor-clean-evi/events.sock --sip-ladder-trunk pbx
cat >"$work/profile/rtpengine.conf" <<'CONF'
[rtpengine]
interface = 192.168.56.20
listen-ng = 127.0.0.1:2223
port-min = 20000
port-max = 20199
table = -1
delete-delay = 0
CONF
install -m 0644 "$work/profile/"*.cfg "$work/profile/"*.conf "$config/"
systemctl daemon-reload
systemctl restart luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service
for _ in {1..20}; do [[ -S /run/luminor-clean-evi/events.sock ]] && break; sleep .15; done
[[ -S /run/luminor-clean-evi/events.sock ]]
package=$(find "$input/packages" -maxdepth 1 -name 'luminor-sbc-config_*.deb' -print)
hash=$(sha256sum "$package" | cut -d' ' -f1)
bash "$input/install.sh" --package "$package" --sha256 "$hash" --config-dir "$work/profile" \
    --private-ip 192.168.56.20 --non-interactive --start >"$evidence/engines-install.log" 2>&1
for unit in luminor-sbc-signaling luminor-sbc-media luminor-sbc-cdr-spool luminor-sbc-sip-trace luminor-sbc-api luminor-sbc-agent postgresql@17-main; do
    systemctl is-active --quiet "$unit"
    systemctl show "$unit" -p Id -p ActiveState -p MainPID -p InvocationID >>"$evidence/services.txt"
done
for _ in {1..40}; do
    if ss -Hlun 'sport = :5060' | grep -q 192.168.56.20:5060; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q 192.168.56.20:5060
mkdir "$work/call"
cd "$work/call"
ffmpeg -nostdin -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
ffmpeg -nostdin -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
capture= callee=
cleanup() { for child in "$callee" "$capture"; do if [[ $child ]]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" || true; fi; done; }
trap cleanup EXIT
tcpdump --immediate-mode -ni lo -U -w call.pcap 'udp port 5060 or udp portrange 20000-20199 or udp port 21000 or udp port 22000' >"$evidence/capture.log" 2>&1 & capture=$!
sipp -sf "$input/sipp/p0-uas.xml" -i 192.168.56.30 -p 5060 -mi 192.168.56.30 -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -timeout 15s -timeout_error >"$evidence/uas.log" 2>&1 & callee=$!
sleep .4
sipp 192.168.56.20:5060 -sf "$input/sipp/p0-uac.xml" -i 192.168.56.10 -p 5060 -mi 192.168.56.10 -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -timeout 15s -timeout_error >"$evidence/uac.log" 2>&1
wait "$callee"; callee=
sleep .3
kill -INT "$capture"; wait "$capture"; capture=
grep -Fxq '0 packets dropped by kernel' "$evidence/capture.log"
python3 -B "$input/sipp/extract-pcma.py" call.pcap uac.wav --endpoint 192.168.56.10 --port 21000 >"$evidence/rtp-uac.txt"
python3 -B "$input/sipp/extract-pcma.py" call.pcap uas.wav --endpoint 192.168.56.30 --port 22000 >"$evidence/rtp-uas.txt"
python3 -B "$input/sipp/check-pcma-tones.py" uac.wav uas.wav >"$evidence/audio.txt"
sha256sum call.pcap >"$evidence/capture.sha256"
python3 -B "$input/rtpengine_ng.py" list >"$evidence/ng-final.json"
python3 - "$evidence/ng-final.json" <<'PY'
import json, sys
with open(sys.argv[1]) as capture:
    assert not json.load(capture)['calls']
PY
for _ in {1..45}; do
    counts=$(pg -Atc 'SELECT (SELECT count(*) FROM luminor.cdr_milestone),(SELECT count(*) FROM luminor.sip_trace_message)')
    if [[ $counts == '5|9' || $counts == '5|10' ]]; then break; fi
    sleep .2
done
pg -At <<'SQL' >"$evidence/storage.txt"
SELECT count(*),count(*) FILTER (WHERE m.leg='ingress'),count(*) FILTER (WHERE m.leg='egress'),count(*) FILTER (WHERE m.leg='unknown')
FROM luminor.sip_trace_message m;
SELECT attempt,phase,COALESCE(sip_response::text,'-') FROM luminor.cdr_milestone ORDER BY attempt, producer_sequence;
SQL
grep -Fxq '0|cdr.answered|200' "$evidence/storage.txt"
grep -Fxq '0|cdr.ended|200' "$evidence/storage.txt"
[[ $(pg -Atc 'SELECT count(*) FROM luminor.sip_trace t JOIN luminor.commercial_session c ON (c.node,c.boot,c.logical_call)=(t.node,t.boot,t.id)') == 1 ]]
printf 'READY\n' >"$evidence/status"
