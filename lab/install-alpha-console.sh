#!/usr/bin/env bash
# Run as root while the caller holds ~/luminor-lab/aws-suite.lock.
set -euo pipefail
umask 077

release=${1:?informe o commit Git completo}
source=$(realpath "${2:?informe o diretório do bundle verificado}")
[[ $release =~ ^[0-9a-f]{40}$ ]]
[[ $EUID == 0 ]]
[[ $(uname -m) == x86_64 ]]
root=/opt/luminor/sbc/alpha
config=/etc/luminor/sbc/alpha
state=/var/lib/luminor-sbc-alpha
destination=$root/releases/$release
cluster=postgresql@17-main.service
api=luminor-sbc-api.service
agent=luminor-sbc-agent.service
target=luminor-sbc-alpha.target
socket=/var/run/postgresql
db=luminor_alpha
role=luminor_alpha_api

(cd "$source" && sha256sum --strict --check --quiet SHA256SUMS)
[[ $(cat "$source/COMMIT") == "$release" ]]
for path in bin/goose bin/luminor-admin-bootstrap bin/luminor-management-api bin/luminor-node-agent \
    web/index.html opensips/compile-trunks.py opensips/templates/p0.cfg fixtures/p1-trunks.example.json \
    "units/$api" "units/$agent"; do
    test -f "$source/$path"
done
test -d "$source/migrations"
test -z "$(find "$source" ! -type d ! -type f -print -quit)"
if [[ -e $source/frontend.env ]]; then
    cmp -s "$source/frontend.env" <(printf '%s\n' \
        'LUMINOR_SBC_WEB_ROOT=/opt/luminor/sbc/alpha/current/web-console-v2')
    (
        cd "$source"
        diff -q <(find web-console-v2 -type f -print | LC_ALL=C sort) \
            <(cut -c67- SHA256SUMS | sed -n '/^web-console-v2\//p' | LC_ALL=C sort)
        for path in frontend.env web-console-v2/index.html bin/luminorctl bin/luminor-config-deploy \
            units/luminor-sbc-deploy.service units/luminor-sbc-deploy-recover@.service; do
            test -f "$path"
            grep -Fxq "$path" <(cut -c67- SHA256SUMS)
        done
    )
fi

launcher=/usr/lib/luminor/sbc/opensips-runtime.sh
engine_dir=/usr/lib/luminor/sbc/opensips
launcher_manifest=/usr/lib/luminor/sbc/opensips-runtime-v1.sha256
package_query_status=0
package_info=$(dpkg-query -W -f='${db:Status-Status}\t${X-Luminor-OpenSIPS-Runtime}\n' \
    luminor-sbc-opensips-modules 2>/dev/null) || package_query_status=$?
if (( package_query_status > 1 )); then
    echo 'Não foi possível consultar os pacotes OpenSIPS instalados.' >&2
    exit 69
fi
IFS=$'\t' read -r modules_status runtime_kind <<<"$package_info"
paired_runtime=0
if [[ -n $runtime_kind || -e $launcher_manifest || -L $launcher_manifest ||
      -e $engine_dir/runtime-sha256.txt || -L $engine_dir/runtime-sha256.txt ||
      -e $engine_dir/opensips || -L $engine_dir/opensips ]] ||
   grep -Fqx 'paired_release=1' "$launcher" 2>/dev/null; then
    if [[ $modules_status != installed || $runtime_kind != ordered-media-shutdown-v1 ||
          $(dpkg-query -W -f='${db:Status-Status}' luminor-sbc-config 2>/dev/null) != installed ||
          ! -f $launcher || -L $launcher || $(stat -c '%u:%g:%a' -- "$launcher") != 0:0:755 ]] ||
       ! grep -Fqx 'paired_release=1' "$launcher"; then
        echo 'Conclua a instalação conjunta dos pacotes OpenSIPS e configuração antes de atualizar o Alpha.' >&2
        exit 69
    fi
    if ! launcher_digest=$(dpkg-query --control-show luminor-sbc-config md5sums |
        awk -v path="${launcher#/}" '$2 == path { print $1 }') ||
       [[ ! $launcher_digest =~ ^[0-9a-f]{32}$ ]] ||
       ! printf '%s  %s\n' "$launcher_digest" "$launcher" | md5sum --check --strict --status; then
        echo 'O launcher OpenSIPS instalado diverge do pacote de configuração.' >&2
        exit 69
    fi
    validator_user=nobody
    if id luminor-agent >/dev/null 2>&1; then validator_user=luminor-agent; fi
    runuser -u "$validator_user" -- "$launcher" --check /usr/share/luminor/sbc/examples/opensips.cfg
    paired_runtime=1
fi

if ! command -v pg_lsclusters >/dev/null || [[ ! -d /etc/postgresql/17/main ]]; then
    apt-get update
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends postgresql-17 postgresql-client-17
fi
[[ $(pg_lsclusters --no-header | awk '$1==17 && $2=="main" { print $3 }') == 5432 ]]

install -d -m 0755 "$root" "$root/releases"
install -d -m 0700 "$config" "$state" "$state/backups"
if [[ ! -e $destination ]]; then
    incoming=$(mktemp -d "$root/releases/.incoming.XXXXXXXX")
    cp -R -- "$source/." "$incoming/"
    (cd "$incoming" && sha256sum --strict --check --quiet SHA256SUMS)
    chmod -R a+rX,go-w "$incoming"
    chmod 0755 "$incoming"
    mv -T "$incoming" "$destination"
else
    cmp "$source/SHA256SUMS" "$destination/SHA256SUMS"
    (cd "$destination" && sha256sum --strict --check --quiet SHA256SUMS)
fi
find "$destination/bin" -maxdepth 1 -type f -exec chmod 0755 -- {} +
if [[ -f $destination/opensips/opensips-runtime.sh ]]; then
    chmod 0755 "$destination/opensips/opensips-runtime.sh"
fi

previous=$(readlink "$root/current" || :)
select_release() {
    local temporary=$root/.current.$$
    ln -s "$1" "$temporary"
    mv -Tf "$temporary" "$root/current"
}

route_before=$(ip route show default)
links_before=$(ip -o link show)
engines_before=$(systemctl show luminor-sbc-signaling.service luminor-sbc-media.service -p ActiveState -p MainPID)
for path in /etc/luminor/sbc/opensips.cfg /etc/luminor/sbc/rtpengine.conf; do
    [[ ! -f $path ]] || sha256sum "$path"
done >"$state/engine-config-before.sha256"

pg_root() { runuser -u postgres -- env PGHOST="$socket" PGPORT=5432 "$@"; }
psql() { pg_root psql -X --no-psqlrc --set=ON_ERROR_STOP=1 "$@"; }
systemctl start "$cluster"
if [[ -n $(psql -At -c "SELECT datname FROM pg_database
    WHERE datname NOT IN ('postgres', 'template0', 'template1', 'luminor_alpha')
    LIMIT 1") ]]; then
    echo 'Use um cluster PostgreSQL 17/main dedicado ao console Alpha.' >&2
    exit 1
fi

was_active=0
if systemctl is-active --quiet "$api"; then was_active=1; fi
restore_api() {
    local status=$?
    if [[ $status != 0 && -n $previous ]]; then
        select_release "$previous"
        systemctl stop "$target" "$api" "$agent" "$cluster" || :
        if [[ $was_active == 1 ]]; then systemctl start "$target" || :; fi
        echo 'Verifique a compatibilidade do schema e o backup antes de recuperar os dados.' >&2
    fi
    exit "$status"
}
trap restore_api EXIT
if [[ -n $previous ]]; then
    systemctl stop "$target" "$api" "$agent" "$cluster"
fi

setting=/etc/postgresql/17/main/conf.d/luminor-alpha.conf
pending=$(mktemp)
cat >"$pending" <<'PGCONF'
listen_addresses = ''
max_connections = 16
shared_buffers = 32MB
work_mem = 1MB
maintenance_work_mem = 16MB
max_parallel_workers = 0
jit = off
PGCONF
if ! cmp -s "$pending" "$setting"; then
    install -m 0644 "$pending" "$setting"
    systemctl restart "$cluster"
else
    systemctl start "$cluster"
fi
rm -f "$pending"
[[ -z $(psql -At -c 'show listen_addresses') ]]

if ! getent group luminor-control >/dev/null; then groupadd --system luminor-control; fi
if ! id luminor-agent >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin --gid luminor-control luminor-agent
fi
if ! id "$role" >/dev/null 2>&1; then
    useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$role"
fi
psql -q <<'SQL'
SELECT 'CREATE ROLE luminor_alpha_api LOGIN'
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'luminor_alpha_api') \gexec
SELECT 'CREATE DATABASE luminor_alpha'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'luminor_alpha') \gexec
REVOKE CONNECT, TEMP ON DATABASE luminor_alpha FROM PUBLIC;
GRANT CONNECT ON DATABASE luminor_alpha TO luminor_alpha_api;
SQL

if [[ -n $previous && $previous != "releases/$release" ]]; then
    backup=$(mktemp "$state/backups/$(date -u +%Y%m%dT%H%M%SZ)-${previous##*/}.XXXXXXXX")
    if ! pg_root pg_dump --format=custom --dbname="$db" >"$backup"; then
        rm -f "$backup"
        exit 1
    fi
fi

runuser -u postgres -- "$destination/bin/goose" -dir "$destination/migrations" \
    postgres "host=$socket port=5432 dbname=$db user=postgres sslmode=disable" up
psql -q --dbname="$db" <<'SQL'
GRANT USAGE ON SCHEMA luminor TO luminor_alpha_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_alpha_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events, luminor.user_totp TO luminor_alpha_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_alpha_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_alpha_api;
GRANT UPDATE ON luminor.user_totp TO luminor_alpha_api;
GRANT SELECT, INSERT ON luminor.configuration_revisions, luminor.configuration_validations, luminor.configuration_deployments TO luminor_alpha_api;
GRANT SELECT ON luminor.sip_trace, luminor.sip_trace_expired, luminor.cdr_milestone,
    luminor.call_routing_attempt, luminor.routing_admission TO luminor_alpha_api;
GRANT SELECT (node,boot,logical_call) ON luminor.commercial_session TO luminor_alpha_api;
GRANT SELECT (trace_id,id,observed_us,leg,direction,attempt,method,cseq,status,diagnostic_transport,diagnostic_sip_bytes)
    ON luminor.sip_trace_message TO luminor_alpha_api;
SQL

create_if_absent() {
    local path=$1
    shift
    [[ ! -e $path ]] || return 0
    local temporary
    temporary=$(mktemp "$config/.credential.XXXXXXXX")
    "$@" >"$temporary"
    mv -T "$temporary" "$path"
}
create_if_absent "$config/db-url" printf '%s\n' "host=$socket port=5432 dbname=$db user=$role sslmode=disable"
create_if_absent "$config/totp-key" openssl rand -hex 32
if [[ $(psql -At --dbname="$db" -c 'SELECT count(*) FROM luminor.users') == 0 ]]; then
    create_if_absent "$config/initial-admin-password" openssl rand -hex 32
    pg_root env PGDATABASE="$db" PGUSER=postgres "$destination/bin/luminor-admin-bootstrap" --username admin \
        <"$config/initial-admin-password"
fi
runuser -u "$role" -- psql -XAt -h "$socket" -p 5432 -d "$db" \
    -c 'SELECT count(*) >= 1 FROM luminor.users' | grep -qx t

cat >/etc/systemd/system/"$target" <<'UNIT'
[Unit]
Description=Luminor SBC console Alpha de laboratório
Requires=luminor-sbc-api.service
After=luminor-sbc-api.service

[Install]
WantedBy=multi-user.target
UNIT

for unit in "$api" "$agent"; do
    install -m 0644 "$source/units/$unit" "/etc/systemd/system/$unit"
    install -d -m 0755 "/etc/systemd/system/$unit.d"
done
install -d -m 0755 "/etc/systemd/system/$cluster.d"

cat >/etc/systemd/system/"$cluster.d"/luminor-alpha.conf <<'UNIT'
[Unit]
PartOf=luminor-sbc-alpha.target
UNIT

cat >/etc/systemd/system/"$agent.d"/alpha.conf <<'UNIT'
[Unit]
PartOf=luminor-sbc-alpha.target

[Service]
ExecStart=
ExecStart=/opt/luminor/sbc/alpha/current/bin/luminor-node-agent
Environment=GOMAXPROCS=2 GOMEMLIMIT=48MiB
BindReadOnlyPaths=/opt/luminor/sbc/alpha/current/opensips:/opt/luminor/sbc/lib/opensips
UNIT
if (( ! paired_runtime )); then
    printf 'BindReadOnlyPaths=-/opt/luminor/sbc/alpha/current/opensips/opensips-runtime.sh:%s\n' "$launcher" \
        >>"/etc/systemd/system/$agent.d/alpha.conf"
fi

cat >/etc/systemd/system/"$api.d"/alpha.conf <<'UNIT'
[Unit]
Requires=postgresql@17-main.service luminor-sbc-agent.service
After=postgresql@17-main.service luminor-sbc-agent.service
PartOf=luminor-sbc-alpha.target

[Service]
DynamicUser=no
User=luminor_alpha_api
LoadCredential=
LoadCredential=db_url:/etc/luminor/sbc/alpha/db-url
LoadCredential=totp_key:/etc/luminor/sbc/alpha/totp-key
ExecStart=
Environment=LUMINOR_SBC_WEB_ROOT=/opt/luminor/sbc/alpha/current/web
EnvironmentFile=-/opt/luminor/sbc/alpha/current/frontend.env
ExecStart=/opt/luminor/sbc/alpha/current/bin/luminor-management-api --web-root ${LUMINOR_SBC_WEB_ROOT}
Environment=GOMAXPROCS=2 GOMEMLIMIT=96MiB
UNIT
chmod 0644 "/etc/systemd/system/$target" "/etc/systemd/system/$api.d/alpha.conf" \
    "/etc/systemd/system/$agent.d/alpha.conf" "/etc/systemd/system/$cluster.d/luminor-alpha.conf"

select_release "releases/$release"
systemctl daemon-reload
systemd-analyze verify "$agent" "$api" "$target"
systemctl stop "$agent"
systemctl enable "$target"
systemctl start "$api" "$target"
for attempt in {1..30}; do
    if curl --fail --silent --max-time 2 http://127.0.0.1:8080/ | grep -q 'Luminor SBC'; then break; fi
    sleep 1
done
curl --fail --silent --output /dev/null --write-out 'HTTP localhost 8080: %{http_code}\n' \
    --max-time 3 http://127.0.0.1:8080/
[[ $(ss -Hltn '( sport = :8080 )' | awk '{print $4}') == 127.0.0.1:8080 ]]
[[ -z $(ss -Hltn '( sport = :5432 )') ]]
[[ $(ip route show default) == "$route_before" ]]
[[ $(ip -o link show) == "$links_before" ]]
[[ $(systemctl show luminor-sbc-signaling.service luminor-sbc-media.service -p ActiveState -p MainPID) == "$engines_before" ]]
if [[ -s $state/engine-config-before.sha256 ]]; then sha256sum -c "$state/engine-config-before.sha256"; fi
systemctl is-active "$target" "$api" "$agent" "$cluster"
systemctl is-enabled "$target"
printf 'Release instalada: %s\n' "$release"
trap - EXIT
