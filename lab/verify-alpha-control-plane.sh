#!/bin/sh
# Run inside a disposable Linux container with --network none and PostgreSQL 17.
set -eu
umask 077
bin=${1:?provide the directory with the three Luminor binaries}
web=${2:?provide the compiled console directory}
migrations=${3:?provide the database migrations directory}
diagnostics=${LUMINOR_LAB_DRAFT_DIAGNOSTICS:-0}
browser=${LUMINOR_LAB_ROUTING_BROWSER:-0}
case $diagnostics in
    0) ;;
    1|2)
        repo_lab=$(cd -- "$(dirname -- "$0")" && pwd)
        profile=/opt/luminor/sbc/lib/opensips/templates/p1-trunks.example.json
        test -r "$profile"
        command -v python3 >/dev/null
        ;;
    *) exit 2 ;;
esac
case $browser in
    0) ;;
    1) [ "$diagnostics" = 2 ] && command -v node >/dev/null || exit 2 ;;
    *) exit 2 ;;
esac
[ "$(ip -o link show | wc -l)" -eq 1 ]
[ -z "$(ip route show default)" ]
work=$(mktemp -d)
agent= api= pg_started=
cleanup() {
    for pid in "$api" "$agent"; do
        if [ -n "$pid" ]; then kill -TERM "$pid" 2>/dev/null || true; wait "$pid" || true; fi
    done
    if [ -n "$pg_started" ]; then gosu postgres pg_ctl -D "$work/db" -m fast -w stop >/dev/null; fi
    rm -rf -- "$work"
}
trap cleanup EXIT
chmod 0711 "$work"
install -d -m 0700 -o postgres -g postgres "$work/db"
gosu postgres initdb -D "$work/db" --auth-host=trust --auth-local=peer > "$work/init.log"
gosu postgres pg_ctl -D "$work/db" -o "-h 127.0.0.1 -k $work/db" -l "$work/db/postgres.log" -w start >/dev/null
pg_started=1
export PGHOST=127.0.0.1 PGUSER=postgres PGDATABASE=luminor_alpha
createdb "$PGDATABASE"
for migration in "$migrations"/*.sql; do
    awk '/^-- \+goose Down/ {exit} {print}' "$migration" | psql -Xq -v ON_ERROR_STOP=1 -f -
done
psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
CREATE ROLE luminor_alpha_api LOGIN;
GRANT USAGE ON SCHEMA luminor TO luminor_alpha_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_alpha_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events, luminor.user_totp TO luminor_alpha_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_alpha_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_alpha_api;
GRANT UPDATE ON luminor.user_totp TO luminor_alpha_api;
GRANT SELECT ON luminor.configuration_revisions TO luminor_alpha_api;
SQL
if [ "$diagnostics" != 0 ]; then
    psql -Xq -v ON_ERROR_STOP=1 -c 'GRANT INSERT ON luminor.configuration_revisions TO luminor_alpha_api'
fi
if [ "$diagnostics" = 2 ]; then
    psql -Xq -v ON_ERROR_STOP=1 -c 'GRANT SELECT ON luminor.configuration_deployments TO luminor_alpha_api'
fi
password=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
printf '%s\n' "$password" | "$bin/luminor-admin-bootstrap" --username admin
printf 'postgresql://luminor_alpha_api@127.0.0.1/luminor_alpha?sslmode=disable\n' > "$work/db-url"
od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "$work/totp-key"
"$bin/luminor-node-agent" --socket "$work/agent.sock" > "$work/agent.log" 2>&1 &
agent=$!
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if [ -S "$work/agent.sock" ]; then break; fi
    kill -0 "$agent"
    sleep .1
done
test -S "$work/agent.sock"
"$bin/luminor-management-api" --agent-socket "$work/agent.sock" --db-url-file "$work/db-url" \
    --totp-key-file "$work/totp-key" --web-root "$web" > "$work/api.log" 2>&1 &
api=$!
base=http://127.0.0.1:8080
for attempt in 1 2 3 4 5 6 7 8 9 10; do
    if wget -qO "$work/index.html" "$base/" 2>/dev/null; then break; fi
    kill -0 "$api"
    sleep .1
done
grep -q 'Luminor SBC' "$work/index.html"
asset=$(sed -n 's|.*src="\(/assets/[^"]*\.js\)".*|\1|p' "$work/index.html")
test -n "$asset"
wget -qO "$work/console.js" "$base$asset"
test -s "$work/console.js"
echo "PASS: index and compiled asset served by the Go API"

get() {
    wget -S -O "$work/body" "$@" 2> "$work/http" || true
    awk '$1 ~ /^HTTP\// {status=$2} END {print status}' "$work/http"
}

post_json() {
    data=$1
    shift
    wget -S -O "$work/body" --header='Content-Type: application/json' --post-data="$data" "$@" \
        2> "$work/http" || true
    awk '$1 ~ /^HTTP\// {status=$2} END {print status}' "$work/http"
}

login() {
    test "$(post_json "$(printf '{"username":"%s","password":"%s"}' "$1" "$password")" \
        "$base/api/v1/auth/login")" = 200
    token=$(sed -n 's/.*"access_token":"\([^"]*\)".*/\1/p' "$work/body")
    test -n "$token"
}

network="$base/api/v1/network/interfaces"
test "$(get "$network")" = 401
login admin
admin="Authorization: Bearer $token"
if [ "$diagnostics" != 0 ]; then
    printf '%s\n' "$token" | python3 -B "$repo_lab/verify-alpha-draft-diagnostics.py" "$profile" "$diagnostics"
fi
if [ "$browser" = 1 ]; then
    printf '%s\n' "$password" | node "$repo_lab/verify-routing-v2-browser.cjs"
    exit 0
fi
test "$(get --header="$admin" "$network")" = 200
grep -q '"name":"lo"' "$work/body"
grep -q '"address":"127.0.0.1","prefix_length":8' "$work/body"
grep -q '"address":"::1","prefix_length":128' "$work/body"
test "$(get --header="$admin" "$base/api/v1/config/versions")" = 200
test "$(get --header="$admin" "$base/api/v1/system/status")" = 200
grep -q '"healthy":false' "$work/body"
test "$(post_json "$(printf '{"username":"viewer","role":"viewer","password":"%s"}' "$password")" \
    --header="$admin" "$base/api/v1/users")" = 201
sleep .3
login viewer
viewer="Authorization: Bearer $token"
test "$(get --header="$viewer" "$network")" = 403
test "$(get --header="$viewer" "$base/api/v1/system/status")" = 200
test "$(post_json '' --header="$admin" "$base/api/v1/auth/logout")" = 204
test "$(get --header="$admin" "$network")" = 401
echo "PASS: authenticated inventory, API status and revisions, viewer denied, logout revoked"
