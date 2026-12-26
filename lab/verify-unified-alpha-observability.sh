#!/usr/bin/env bash
# Compose the Alpha, SIP, media and Standard observability restore in two offline guests.
set -euo pipefail
umask 077
export LC_ALL=C LUMINOR_CLEAN_VM=1
input=${1:?read-only fixture}
evidence=${2:?evidence directory}
mode=${3:?capture or restore}
digest=${4:-}
routing_format=${5:-r1}
[[ $EUID == 0 && $(systemd-detect-virt --vm) == qemu && $(ls /sys/class/net) == lo ]]
[[ $mode == capture || ( $mode == restore && $digest =~ ^[0-9a-f]{64}$ ) ]]
[[ $routing_format == r1 || $routing_format == r2 ]]
[[ $(findmnt -n -o OPTIONS -T "$input") =~ (^|,)ro(,|$) ]]
lab=$(dirname -- "$0")
node=unified-node
root=/etc/luminor/sbc
journal=/mnt/proof-journal
archive=/mnt/proof-archive
backup=/mnt/proof-backup
install -d "$evidence" "$journal" "$archive" "$backup"
trap 'journalctl --no-pager -u postgresql@17-main.service -u "luminor-sbc-*" >"$evidence/systemd.log" || :' EXIT
mount /dev/vdc "$journal"
mount /dev/vdd "$archive"
if [[ $mode == restore ]]; then mount -o ro /dev/vde "$backup"; else mount /dev/vde "$backup"; fi
for stream in cdr routing; do install -d -m 0700 "$archive/$stream"; done
(cd "$input/packages" && sha256sum --check --strict SHA256SUMS) >"$evidence/packages.log"
dpkg -i "$input/packages/"*.deb >>"$evidence/packages.log" 2>&1
[[ -z $(dpkg --audit) ]]
# Select NG only from the installed pair, before installing configurations or Alpha.
ng_modules=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-B2B-NG-Identity}' luminor-sbc-opensips-modules)
ng_config=$(dpkg-query -W -f='${db:Status-Status}:${X-Luminor-B2B-NG-Identity}' luminor-sbc-config)
ng_manifest=/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256
ng_env=$root/ng-context-identity.env
ng_launcher=/usr/lib/luminor/sbc/opensips-runtime.sh
ng_flags=()
if [[ $ng_modules == installed:v1 && $ng_config == installed:v1 ]]; then
    [[ -f $ng_manifest && ! -L $ng_manifest &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_manifest") == 0:0:644:1 &&
       ${LUMINOR_B2B_NG_CONTEXT_IDENTITY:-1} == 1 ]] ||
        { echo 'Invalid installed B2B NG identity capability' >&2; exit 69; }
    if [[ -e $ng_env || -L $ng_env ]]; then
        [[ -f $ng_env && ! -L $ng_env && $(stat -c '%u:%g:%a:%h' -- "$ng_env") == 0:0:600:1 ]] &&
            printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_env" - ||
            { echo 'Invalid persistent B2B NG identity selection' >&2; exit 69; }
    fi
    export LUMINOR_B2B_NG_CONTEXT_IDENTITY=1
    ng_flags+=(--ng-context-identity)
elif [[ $ng_modules != installed: || $ng_config != installed: ||
        -e $ng_manifest || -L $ng_manifest || -e $ng_env || -L $ng_env ||
        ${LUMINOR_B2B_NG_CONTEXT_IDENTITY:-0} != 0 ]]; then
    echo 'Incompatible B2B NG identity package selection' >&2
    exit 69
fi
check_ng_fixture() {
    if ((${#ng_flags[@]})); then
        "$ng_launcher" --check-ng-identity-artifact "$1"
    elif grep -Eq '^# luminor-requires: b2b-ng-context-identity|^[[:space:]]*modparam[[:space:]]*\([[:space:]]*[^,]+,[[:space:]]*"b2b_ng_context_identity"' "$1"; then
        echo 'Configuration requires B2B NG identity v1 packages' >&2
        return 69
    fi
}
check_ng_fixture /usr/share/luminor/sbc/examples/opensips.cfg
install -d -m 0755 "$root"
ip link set lo up
for address in 10 20 30; do ip addr add "192.168.56.$address/32" dev lo; done
install -m 0644 /usr/share/luminor/sbc/examples/opensips.cfg "$root/opensips.cfg"
cat >"$root/rtpengine.conf" <<'CFG'
[rtpengine]
interface = 192.168.56.20
listen-ng = 127.0.0.1:2223
port-min = 20000
port-max = 20199
table = -1
delete-delay = 0
CFG
chmod 0644 "$root/rtpengine.conf"
if [[ ! -f /etc/postgresql/17/main/postgresql.conf ]]; then
    pg_createcluster --start-conf=manual 17 main >"$evidence/postgresql-init.log" 2>&1
fi
install -d -m 0755 /etc/postgresql/17/main/conf.d
printf "listen_addresses = ''\n" >/etc/postgresql/17/main/conf.d/p8-offline.conf
chmod 0644 /etc/postgresql/17/main/conf.d/p8-offline.conf
systemctl daemon-reload
systemctl restart postgresql@17-main.service

# The local QEMU kernel has failed systemd's native credential mount in
# this fixture before. Deliver equivalent private files to the same UIDs.
credential_bridge() {
    local unit=$1 user=$2 entry key source runtime
    shift 2
    runtime=p8-${unit}-credentials
    install -d "/etc/systemd/system/luminor-sbc-$unit.service.d"
    {
        printf '[Service]\nLoadCredential=\nRuntimeDirectory=%s\nRuntimeDirectoryMode=0700\nEnvironment=CREDENTIALS_DIRECTORY=/run/%s\n' \
            "$runtime" "$runtime"
        for entry in "$@"; do
            key=${entry%%:*}
            source=${entry#*:}
            printf 'ExecStartPre=+/usr/bin/install -m 0600 -o %s -g %s %s /run/%s/%s\n' \
                "$user" "$user" "$source" "$runtime" "$key"
        done
    } >"/etc/systemd/system/luminor-sbc-$unit.service.d/zz-p8-proof-credentials.conf"
}
credential_bridge api luminor_alpha_api "db_url:$root/alpha/db-url" "totp_key:$root/alpha/totp-key"
credential_bridge cdr-spool luminor_cdr_writer "cdr-postgres-dsn:$root/cdr-postgres-dsn"
credential_bridge sip-trace luminor_sip_trace_writer "sip-trace-postgres-dsn:$root/sip-trace-postgres-dsn"
printf 'private QEMU credential bridge\n' >"$evidence/credential-mode.txt"
work=$(mktemp -d)
trap 'rm -rf -- "$work"; journalctl --no-pager -u postgresql@17-main.service -u "luminor-sbc-*" >"$evidence/systemd.log" || :' EXIT
mkdir "$work/alpha"
tar -xzf "$input/alpha.tar.gz" -C "$work/alpha"
revision=$(cat "$work/alpha/COMMIT")
install_alpha() {
    bash "$input/install-alpha-console.sh" "$revision" "$work/alpha" >"$evidence/alpha-$1.log" 2>&1
}
telemetry() {
    bash "$input/install-telemetry.sh" "$node" '192.168.56.20:5060,127.0.0.1:15060' 1 "$journal" "$1" \
        >"$evidence/telemetry-$2.log" 2>&1
}
install_alpha initial
seed=$(openssl rand -hex 16)
telemetry "$seed" initial
source "$lab/restore-unified-clean-debian.sh"
build_route() {
    local number=$1 output="$work/opensips-$1.cfg"
    python3 - "$work/alpha/fixtures/p1-trunks.example.json" "$work/profile.json" "$number" "$routing_format" <<'PY'
import json
from pathlib import Path
import sys

source, output = map(Path, sys.argv[1:3])
profile = json.loads(source.read_text())
for rule in profile["routes"]:
    if rule.get("number") == "7000" and rule.get("outbound") == "operator_a":
        rule["number"] = sys.argv[3]
profile["observability"] = {"level": "standard", "sip_ladder_trunks": ["pbx"]}
if sys.argv[4] == "r2":
    profile["observability"]["routing_journal_format"] = "r2"
output.write_text(json.dumps(profile))
PY
    (
        set -a
        source "$root/observability-compiler.env"
        set +a
        python3 -B "$work/alpha/opensips/compile-trunks.py" "$work/profile.json" "${ng_flags[@]}" --out "$output"
    )
    check_ng_fixture "$output"
    install -m 0644 "$output" "$root/opensips.cfg"
}
build_route 7000
systemctl start luminor-sbc-media.service
stop_writers() {
    systemctl stop luminor-sbc-signaling.service luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service \
        luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service
    systemctl start postgresql@17-main.service
}
call_proof() {
    LUMINOR_CLEAN_VERIFY_ONLY=1 \
        bash "$input/verify-integrated-clean-debian.sh" "$input" "$evidence/call"
}
check_active_routing() {
    if [[ $routing_format == r2 ]]; then
        /opt/luminor/sbc/bin/luminor-cdr-spool verify-active-routing-r2 "$journal/routing/events.log"
    fi
}
check_routing() {
    local expected=$1 routing="$journal/routing/events.log"
    [[ $(wc -l <"$routing") == "$expected" ]]
    [[ $(grep -c "^$routing_format|" "$routing") == "$expected" ]]
    if [[ $routing_format == r2 ]]; then
        # Match both provenance fields to each individual attempt.
        awk -F'|' 'NF != 18 || $17 != "operator_a" {exit 1}
            {print $2 "|" $3 "|" $4 "|" $5 "|" $17 "|" $18}' "$routing" | sort >"$work/routing-facts"
        pg -c "SELECT node,boot,logical_call,attempt,facts->>'egress_trunk',facts->>'profile_sha256' FROM luminor.call_routing_attempt" \
            | sort | cmp "$work/routing-facts" -
    fi
    printf '%s attempts=%s\n' "$routing_format" "$expected"
}
check_login() {
    for _ in {1..30}; do
        if curl -fsS --max-time 1 http://127.0.0.1:8080/ >/dev/null 2>&1; then break; fi
        sleep .2
    done
    curl -fsS --max-time 2 http://127.0.0.1:8080/ >/dev/null
    python3 - "$@" <<'PY'
import json
from pathlib import Path
import sys
import time
from urllib.error import HTTPError
from urllib.request import Request, urlopen

def request(path, code, payload=None, token=None, method=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None if payload is None else json.dumps(payload).encode()
    req = Request("http://127.0.0.1:8080/api/v1" + path, data=body, headers=headers, method=method)
    try:
        with urlopen(req, timeout=4) as response:
            assert response.status == code
            return json.loads(response.read()) if response.status != 204 else None
    except HTTPError as error:
        assert error.code == code

password = Path(sys.argv[1]).read_text().strip()
if len(sys.argv) == 3:
    previous = Path(sys.argv[2]).read_text().strip()
    request("/auth/login", 401, {"username": "admin", "password": previous})
    time.sleep(0.3)
    print("Previous destination password 401")
result = request("/auth/login", 200, {"username": "admin", "password": password})
token = result["access_token"]
request("/auth/logout", 204, token=token, method="POST")
request("/network/interfaces", 401, token=token)
print("Alpha login 200, logout 204, revoked token 401")
PY
}

if [[ $mode == capture ]]; then
    check_login "$root/alpha/initial-admin-password" >"$evidence/login.txt"
    systemctl start luminor-sbc-signaling.service
    call_proof
    check_active_routing
    stop_writers
    check_routing 1 >"$evidence/routing.txt"
    if [[ $routing_format == r2 ]]; then
        profile_hash=$(sha256sum "$work/profile.json" | cut -d' ' -f1)
        [[ $(cut -d'|' -f18 "$journal/routing/events.log") == "$profile_hash" ]]
    fi
    build_route 7042
    python3 -B "$lab/capture-unified-observability.py" --include-alpha "$archive" "$backup/complete"
    sha256sum "$backup/complete/manifest.json" | cut -d' ' -f1 >"$evidence/manifest.sha256"
    printf 'P8 COMPOSED ALPHA CAPTURE PASS\n' | tee "$evidence/status.txt"
    exit
fi

cp "$root/alpha/initial-admin-password" "$work/bootstrap-before"
stop_writers
restore() { python3 -B "$lab/restore-unified-observability.py" "$backup/complete" "$digest" "$archive"; }
ng_selection_state() {
    stat -c '%d:%i:%a:%u:%g:%h' "$ng_env"
    sha256sum <"$ng_env"
}
alpha_state() {
    for path in "$root/"{opensips.cfg,rtpengine.conf,observability-compiler.env,alpha/totp-key,alpha/initial-admin-password}; do
        stat -c '%d:%i:%a' "$path"
        sha256sum <"$path"
    done
    if ((${#ng_flags[@]})); then ng_selection_state; fi
}
alpha_state >"$work/alpha-before"
if [[ ${LUMINOR_P8_RESTORE_CUT:-} ]]; then
    for path in "$journal/"{cdr,routing}/events.log; do
        stat -c '%i:%a' "$path"
        sha256sum <"$path"
    done >/var/lib/p8-proof-before
    for path in "$root/"{opensips.cfg,rtpengine.conf,observability-compiler.env,alpha/totp-key,alpha/initial-admin-password}; do
        stat -c '%i:%a' "$path"
        sha256sum <"$path"
    done >>/var/lib/p8-proof-before
    sync
    python3 -B "$lab/restore-unified-observability.py" "$backup/complete" "$digest" "$archive" \
        --pause-after "$LUMINOR_P8_RESTORE_CUT"
    printf 'hard-cut restore returned unexpectedly\n' >&2
    exit 1
fi
if ((${#ng_flags[@]})); then
    ng_selection_state >"$work/ng-selection-before"
    if LUMINOR_B2B_NG_CONTEXT_IDENTITY=0 restore >"$evidence/ng-selection-rejected.log" 2>&1; then
        printf 'restore accepted selection 0 with installed NG v1 pair\n' >&2
        exit 1
    fi
    grep -Fq 'invalid persistent B2B NG identity selection' "$evidence/ng-selection-rejected.log"
    alpha_state | cmp "$work/alpha-before" -
    [[ $(pg -c "$counts_sql") == '0|0|0' ]]
fi
pg -c 'CREATE VIEW public.composed_restore_dependency AS SELECT * FROM luminor.commercial_session'
if restore >"$evidence/sql-rollback.log" 2>&1; then
    printf 'composed restore accepted a failed database transaction\n' >&2
    exit 1
fi
grep -Fq 'composed_restore_dependency' "$evidence/sql-rollback.log"
alpha_state | cmp "$work/alpha-before" -
[[ $(pg -c "$counts_sql") == '0|0|0' ]]
[[ $(systemctl show -p ActiveState --value luminor-sbc-api.service) == inactive ]]
pg -c 'DROP VIEW public.composed_restore_dependency'
restore
check_routing 1 >"$evidence/routing.txt"
cmp "$backup/complete/routing.journal" "$journal/routing/events.log"
if ((${#ng_flags[@]})); then
    ng_selection_state | cmp "$work/ng-selection-before" -
    check_ng_fixture "$root/opensips.cfg"
fi
if cmp -s "$work/bootstrap-before" "$root/alpha/initial-admin-password"; then
    printf 'Alpha bootstrap fixture was not replaced\n' >&2
    exit 1
fi
for file in opensips.cfg rtpengine.conf observability-compiler.env; do
    cmp "$root/$file" "$backup/complete/alpha/$file"
done
for file in totp-key initial-admin-password; do
    cmp "$root/alpha/$file" "$backup/complete/alpha/$file"
done
install_alpha restored
seed=$(sed -n 's/^LUMINOR_OBSERVABILITY_GENERATION=//p' "$root/observability-compiler.env")
telemetry "$seed" restored
check_login "$root/alpha/initial-admin-password" "$work/bootstrap-before" >"$evidence/login.txt"
systemctl start luminor-sbc-signaling.service
mkdir "$work/restored"
cp "$root/opensips.cfg" "$root/rtpengine.conf" "$work/restored/"
printf '%s\n' "$revision" >"$work/restored/revision.txt"
pg -c "$counts_sql" >"$work/restored/counts.txt"
grep -Fxq '1|5|10' "$work/restored/counts.txt"
LUMINOR_CLEAN_BACKUP="$work/restored" call_proof
check_active_routing
[[ $(pg -c "$counts_sql") == '2|10|20' ]]
[[ $(pg -c 'SELECT count(*) FROM luminor.call_routing_attempt') == 2 ]]
check_routing 2 >>"$evidence/routing.txt"
[[ -z $(find /var/lib/luminor-cdr-spool /var/lib/luminor-cdr-routing -name '*.cdr' -print -quit) ]]
printf 'P8 COMPOSED ALPHA RESTORE PASS\n' | tee "$evidence/status.txt"
