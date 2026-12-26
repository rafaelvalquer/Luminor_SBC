#!/usr/bin/env bash
# Integrate the packaged SBC in a disposable, private Debian systemd guest.
set -euo pipefail
umask 077
export LC_ALL=C
input=${1:?input directory}
evidence=${2:?evidence directory}
[[ $EUID == 0 && $(ps -p 1 -o comm=) == systemd ]]
if [[ ${LUMINOR_CLEAN_VM:-0} == 1 ]]; then
    [[ $(systemd-detect-virt --vm) == qemu && $(cat /sys/class/dmi/id/sys_vendor) == QEMU ]]
else
    [[ $(cat /run/systemd/container) == systemd-nspawn ]]
fi
[[ $(. /etc/os-release; printf '%s:%s' "$ID" "$VERSION_ID") == debian:13 ]]
[[ $(dpkg --print-architecture) == amd64 && $(ip -o link show | wc -l) == 1 ]]
[[ -z $(ip route show default) && -z $(ip -6 route show default) ]]
resume=${LUMINOR_CLEAN_RESUME:-0}
backup=${LUMINOR_CLEAN_BACKUP:-}
verify_only=${LUMINOR_CLEAN_VERIFY_ONLY:-0}
without_storage=${LUMINOR_CLEAN_WITHOUT_OBSERVABILITY_STORAGE:-0}
[[ $without_storage == 0 || ( $without_storage == 1 && $verify_only == 1 && ${LUMINOR_CLEAN_VM:-0} == 1 ) ]]
number=7000
[[ $resume =~ ^[01]$ && $verify_only =~ ^[01]$ ]]
if ((verify_only)); then [[ $resume == 0 ]]; fi
if [[ $resume == 0 && $verify_only == 0 ]]; then
    [[ ! -e /opt/luminor/sbc/alpha/current && ! -e /etc/luminor/sbc/opensips.cfg ]]
fi
[[ -z $(dpkg --audit) && $(findmnt -n -o OPTIONS -T "$input") =~ (^|,)ro(,|$) ]]
[[ -z $(dpkg-query -W -f='${db:Status-Abbrev}\n' xserver-xorg-core xwayland gdm3 2>/dev/null | grep '^ii' || true) ]]

# Derive identity from the installed package pair before touching configuration or DB.
ng_modules=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-B2B-NG-Identity}' luminor-sbc-opensips-modules)
ng_config=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-B2B-NG-Identity}' luminor-sbc-config)
ng_manifest=/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256
ng_env=/etc/luminor/sbc/ng-context-identity.env
ng_launcher=/usr/lib/luminor/sbc/opensips-runtime.sh
ng_flags=()
if [[ $ng_modules == installed:v1 && $ng_config == installed:v1 ]]; then
    [[ -f $ng_manifest && ! -L $ng_manifest &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_manifest") == 0:0:644:1 &&
       ${LUMINOR_B2B_NG_CONTEXT_IDENTITY:-1} == 1 ]] ||
        { echo 'Invalid installed B2B NG identity capability' >&2; exit 69; }
    if [[ -e $ng_env || -L $ng_env ]] || ((resume || verify_only)); then
        [[ -f $ng_env && ! -L $ng_env && $(stat -c '%u:%g:%a:%h' -- "$ng_env") == 0:0:600:1 ]] &&
            printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_env" - ||
            { echo 'Invalid persistent B2B NG identity selection' >&2; exit 69; }
    fi
    export LUMINOR_B2B_NG_CONTEXT_IDENTITY=1
    ng_flags+=(--ng-context-identity)
elif [[ $ng_modules != installed: || $ng_config != installed: || -e $ng_manifest || -L $ng_manifest ||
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
if [[ $backup ]]; then check_ng_fixture "$backup/opensips.cfg"; fi
mkdir -p "$evidence"
dpkg-query -W opensips opensips-auth-modules rtpengine-daemon luminor-sbc-config \
    luminor-sbc-opensips-modules luminor-sbc-rtpengine luminor-sbc-cdr-spool luminor-sbc-sip-trace postgresql-17 >"$evidence/packages.txt"
(cd "$input/packages" && sha256sum -c --strict SHA256SUMS) >"$evidence/package-integrity.txt"
work=$(mktemp -d /run/luminor-clean.XXXXXXXX)
pg() { runuser -u postgres -- psql -Xq -v ON_ERROR_STOP=1 -d luminor_alpha "$@"; }
counts() {
    pg -Atc 'SELECT (SELECT count(*) FROM luminor.commercial_session),(SELECT count(*) FROM luminor.cdr_milestone),(SELECT count(*) FROM luminor.sip_trace_message)'
}
if ((verify_only)); then
    cat /opt/luminor/sbc/alpha/current/COMMIT >"$evidence/revision.txt"
    if [[ $backup ]]; then
        cmp -s "$backup/revision.txt" "$evidence/revision.txt"
        if [[ ${LUMINOR_CLEAN_PREVIOUS_PROOF:-0} == 1 ]]; then
            [[ ${LUMINOR_CLEAN_VM:-0} == 1 && $(cat "$backup/counts.txt") == '1|5|10' ]]
            [[ $(counts) == '2|10|20' ]]
        else
            [[ $(counts) == "$(cat "$backup/counts.txt")" ]]
        fi
        for file in opensips.cfg rtpengine.conf; do cmp -- "$backup/$file" "/etc/luminor/sbc/$file"; done
        number=7042
    elif (( ! without_storage )); then
        [[ $(counts) == '0|0|0' ]]
    fi
    IFS='|' read -r baseline_sessions baseline_cdr baseline_messages <<<"$(counts)"
else
bundle=$work/alpha
mkdir "$bundle"
tar -xzf "$input/alpha.tar.gz" -C "$bundle"
release=$(cat "$bundle/COMMIT")
if [[ $backup ]]; then
    [[ $backup == /opt/lab-backup && $(findmnt -n -o OPTIONS -T "$backup") =~ (^|,)ro(,|$) ]]
    (cd "$backup" && sha256sum -c --strict --quiet SHA256SUMS)
    [[ $(cat "$backup/revision.txt") == "$release" ]]
    number=7042
fi
ip link set lo up
for ip in 192.168.56.{10,20,30}; do ip addr replace "$ip/32" dev lo; done
if [[ $resume == 0 ]]; then
    if [[ ! -d /etc/postgresql/17/main ]]; then pg_createcluster 17 main; fi
    bash "$input/install-alpha-console.sh" "$release" "$bundle" >"$evidence/alpha-install.log" 2>&1
    printf '%s\n' "$release" >"$evidence/revision.txt"
else
    [[ $(cat "$evidence/revision.txt") == "$release" && $(readlink /opt/luminor/sbc/alpha/current) == "releases/$release" ]]
fi

if [[ $backup && ! -e $evidence/restored-counts.txt ]]; then
    systemctl stop luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service postgresql@17-main.service
    systemctl start postgresql@17-main.service
    if [[ $(runuser -u postgres -- psql -XAtq -v ON_ERROR_STOP=1 -d postgres \
        -c "SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname='luminor_alpha')") == t ]]; then
        [[ $(counts) == '0|0|0' ]]
        runuser -u postgres -- dropdb luminor_alpha
    fi
    runuser -u postgres -- createdb luminor_alpha
    runuser -u postgres -- pg_restore --exit-on-error --single-transaction --no-owner --no-privileges \
        --dbname=luminor_alpha <"$backup/backup.dump"
    [[ $(counts) == "$(cat "$backup/counts.txt")" ]]
    install -m 0600 "$backup/totp-key" "$backup/initial-admin-password" /etc/luminor/sbc/alpha/
    bash "$input/install-alpha-console.sh" "$release" "$bundle" >"$evidence/alpha-restored.log" 2>&1
    counts >"$evidence/restored-counts.txt"
    (cd "$backup" && sha256sum backup.dump opensips.cfg rtpengine.conf profile.json) >"$evidence/restored.sha256"
fi
IFS='|' read -r baseline_sessions baseline_cdr baseline_messages <<<"$(counts)"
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
SELECT 'GRANT UPDATE (capture_gap) ON luminor.sip_trace TO luminor_sip_trace_writer'
WHERE EXISTS (SELECT FROM pg_attribute WHERE attrelid = 'luminor.sip_trace'::regclass
              AND attname = 'capture_gap' AND NOT attisdropped) \gexec
GRANT SELECT, INSERT, UPDATE (expired_us), DELETE ON luminor.sip_trace_expired TO luminor_sip_trace_writer;
GRANT SELECT, INSERT, UPDATE (leg, attempt) ON luminor.sip_trace_message TO luminor_sip_trace_writer;
GRANT USAGE ON SEQUENCE luminor.sip_trace_message_id_seq TO luminor_sip_trace_writer;
GRANT SELECT ON luminor.sip_trace,luminor.sip_trace_expired,luminor.cdr_milestone TO luminor_alpha_api;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO luminor_alpha_api;
GRANT SELECT (trace_id,id,observed_us,leg,direction,attempt,method,cseq,status,diagnostic_transport,diagnostic_sip_bytes) ON luminor.sip_trace_message TO luminor_alpha_api;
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
if [[ $backup ]]; then
    install -m 0644 "$backup/opensips.cfg" "$backup/rtpengine.conf" "$work/profile/"
else
python3 -B "$bundle/opensips/compile-trunks.py" "$bundle/fixtures/p1-trunks.example.json" \
    --out "$work/profile/opensips.cfg" "${ng_flags[@]}" --cdr-node clean-node --cdr-generation "$(openssl rand -hex 16)" \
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
fi
check_ng_fixture "$work/profile/opensips.cfg"
install -m 0644 "$work/profile/"*.cfg "$work/profile/"*.conf "$config/"
if [[ $backup ]]; then
    for file in opensips.cfg rtpengine.conf; do cmp -- "$backup/$file" "$config/$file"; done
fi
systemctl daemon-reload
systemctl restart luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service
for _ in {1..20}; do [[ -S /run/luminor-clean-evi/events.sock ]] && break; sleep .15; done
[[ -S /run/luminor-clean-evi/events.sock ]]
package=$(find "$input/packages" -maxdepth 1 -name 'luminor-sbc-config_*.deb' -print)
hash=$(sha256sum "$package" | cut -d' ' -f1)
bash "$input/install.sh" --package "$package" --sha256 "$hash" --config-dir "$work/profile" \
    --private-ip 192.168.56.20 --non-interactive --start >"$evidence/engines-install.log" 2>&1
fi
for unit in luminor-sbc-signaling luminor-sbc-media luminor-sbc-cdr-spool luminor-sbc-sip-trace luminor-sbc-api luminor-sbc-agent postgresql@17-main; do
    if ((without_storage)) && [[ $unit == luminor-sbc-cdr-spool ]]; then
        [[ $(systemctl is-active "$unit") == inactive ]]
    else
        systemctl is-active --quiet "$unit"
    fi
    systemctl show "$unit" -p Id -p ActiveState -p MainPID -p InvocationID >>"$evidence/services.txt"
done
for _ in {1..40}; do
    if ss -Hlun 'sport = :5060' | grep -q 192.168.56.20:5060; then break; fi
    sleep .1
done
ss -Hlun 'sport = :5060' | grep -q 192.168.56.20:5060
if [[ $backup ]]; then
    python3 -B - >"$evidence/old-route.txt" <<'PY'
import socket

server = ('192.168.56.20', 5060)
with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sip:
    sip.bind(('192.168.56.10', 5060))
    sip.settimeout(3)
    invite = ('INVITE sip:7000@192.168.56.20 SIP/2.0\r\n'
              'Via: SIP/2.0/UDP 192.168.56.10:5060;branch=z9hG4bK-luminor-restore-negative\r\n'
              'From: <sip:fixture@192.168.56.10>;tag=negative\r\n'
              'To: <sip:7000@192.168.56.20>\r\n'
              'Call-ID: restore-negative@fixture\r\nCSeq: 1 INVITE\r\n'
              'Max-Forwards: 70\r\nContent-Length: 0\r\n\r\n')
    sip.sendto(invite.encode('ascii'), server)
    while True:
        response, peer = sip.recvfrom(8192)
        assert peer == server
        status = int(response.split(b' ', 2)[1])
        if status >= 200:
            assert status == 404, status
            print('7000: SIP 404')
            break
PY
fi
mkdir "$work/call"
cd "$work/call"
ffmpeg -nostdin -v error -f lavfi -i 'sine=frequency=440:sample_rate=8000:duration=4' -ac 1 -f alaw uac.alaw
ffmpeg -nostdin -v error -f lavfi -i 'sine=frequency=880:sample_rate=8000:duration=4' -ac 1 -f alaw uas.alaw
sed "s/7000/$number/g" "$input/sipp/p0-uac.xml" >uac.xml
sed "s/7000/$number/g" "$input/sipp/p0-uas.xml" >uas.xml
capture= callee= spool_paused=0
cleanup() {
    local result=$? child
    for child in "$callee" "$capture"; do
        if [[ $child ]]; then kill -TERM "$child" 2>/dev/null || true; wait "$child" || true; fi
    done
    if ((spool_paused)); then systemctl start luminor-sbc-cdr-spool.service || true; fi
    return "$result"
}
trap cleanup EXIT
replay_journal=${LUMINOR_CLEAN_REPLAY_JOURNAL:-}
if [[ $replay_journal ]]; then
    [[ $verify_only == 1 && ${LUMINOR_CLEAN_VM:-0} == 1 && -f $replay_journal ]]
    signaling_pid=$(systemctl show -p MainPID --value luminor-sbc-signaling.service)
    spool_paused=1
    systemctl stop luminor-sbc-cdr-spool.service
    [[ $(systemctl show -p MainPID --value luminor-sbc-signaling.service) == "$signaling_pid" ]]
fi
tcpdump --immediate-mode -ni lo -U -w call.pcap 'udp port 5060 or udp portrange 20000-20199 or udp port 21000 or udp port 22000' >"$evidence/capture.log" 2>&1 & capture=$!
sipp -sf uas.xml -i 192.168.56.30 -p 5060 -mi 192.168.56.30 -min_rtp_port 22000 -max_rtp_port 22001 -m 1 -timeout 15s -timeout_error >"$evidence/uas.log" 2>&1 & callee=$!
sleep .4
sipp 192.168.56.20:5060 -sf uac.xml -i 192.168.56.10 -p 5060 -mi 192.168.56.10 -min_rtp_port 21000 -max_rtp_port 21001 -m 1 -timeout 15s -timeout_error >"$evidence/uac.log" 2>&1
wait "$callee"; callee=
if [[ $replay_journal ]]; then
    [[ $(systemctl is-active luminor-sbc-cdr-spool.service) == inactive ]]
    [[ $(systemctl show -p MainPID --value luminor-sbc-signaling.service) == "$signaling_pid" ]]
    [[ $(pg -Atc 'SELECT count(*) FROM luminor.cdr_milestone') == "$baseline_cdr" ]]
    [[ $(wc -l <"$replay_journal") == 5 ]]
    systemctl start luminor-sbc-cdr-spool.service
    spool_paused=0
    printf 'OpenSIPS PID %s remained active with spool stopped\n' "$signaling_pid" >"$evidence/replay-gap.txt"
fi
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
if ((without_storage)); then
    IFS='|' read -r sessions cdr messages <<<"$(counts)"
    (( sessions == baseline_sessions && cdr == baseline_cdr ))
    printf 'SIP, audio and NG teardown passed while CDR storage was unavailable\n' >"$evidence/without-storage.txt"
    exit 0
fi
for _ in {1..45}; do
    IFS='|' read -r sessions cdr messages <<<"$(counts)"
    if (( sessions == baseline_sessions + 1 && cdr == baseline_cdr + 5 && messages >= baseline_messages + 9 )); then break; fi
    sleep .2
done
(( sessions == baseline_sessions + 1 && cdr == baseline_cdr + 5 && messages >= baseline_messages + 9 ))
pg -At <<'SQL' >"$evidence/storage.txt"
SELECT count(*),count(*) FILTER (WHERE m.leg='ingress'),count(*) FILTER (WHERE m.leg='egress'),count(*) FILTER (WHERE m.leg='unknown')
FROM luminor.sip_trace_message m WHERE m.trace_id=(SELECT id FROM luminor.sip_trace ORDER BY first_us DESC,id DESC LIMIT 1);
SELECT attempt,phase,COALESCE(sip_response::text,'-') FROM luminor.cdr_milestone
WHERE logical_call=(SELECT id FROM luminor.sip_trace ORDER BY first_us DESC,id DESC LIMIT 1) ORDER BY attempt, producer_sequence;
SQL
grep -Fxq '0|cdr.answered|200' "$evidence/storage.txt"
grep -Fxq '0|cdr.ended|200' "$evidence/storage.txt"
[[ $(pg -Atc 'SELECT count(*) FROM luminor.sip_trace t JOIN luminor.commercial_session c ON (c.node,c.boot,c.logical_call)=(t.node,t.boot,t.id)') == "$sessions" ]]
pg -Atc 'SELECT left(id,8) FROM luminor.sip_trace ORDER BY first_us DESC,id DESC LIMIT 1' >"$evidence/latest-trace-prefix.txt"
printf '%s\n' "$number" >"$evidence/did.txt"
printf 'READY\n' >"$evidence/status"
