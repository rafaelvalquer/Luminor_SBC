#!/bin/sh
# PostgreSQL do canário P4. Execute sem rede, com /shared em volume descartável.
set -eu
umask 077
migrations=${1:?diretório de migrations}
bootstrap=${2:?binário admin-bootstrap}
test -d /shared
test -z "$(ls -A /shared)"
test "$(ip -o link show | wc -l)" -eq 1
test -z "$(ip route show default)"

data=$(mktemp -d)
chown postgres:postgres "$data"
mkdir /shared/socket
chown postgres:postgres /shared/socket
chmod 0755 /shared/socket
gosu postgres initdb -D "$data" --auth-local=peer --auth-host=reject --no-locale >/dev/null
cat > "$data/pg_hba.conf" <<'HBA'
local all postgres peer
local all luminor_p4_api scram-sha-256
HBA
gosu postgres pg_ctl -D "$data" -o "-h '' -k /shared/socket" -l "$data/postgres.log" -w start >/dev/null
trap 'exit 0' TERM INT
trap 'gosu postgres pg_ctl -D "$data" -m fast -w stop >/dev/null' EXIT

export PGHOST=/shared/socket PGUSER=postgres
LUMINOR_P4_DB_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
export LUMINOR_P4_DB_PASSWORD
gosu postgres psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
\getenv fixture_password LUMINOR_P4_DB_PASSWORD
CREATE ROLE luminor_p4_api LOGIN PASSWORD :'fixture_password';
SQL
for arm in 1x4 2x2 4x1; do
    export PGDATABASE="luminor_p4_$arm"
    gosu postgres createdb "$PGDATABASE"
    for migration in "$migrations"/*.sql; do
        if grep -q '^-- +goose NO TRANSACTION' "$migration"; then
            set --
        else
            set -- --single-transaction
        fi
        awk '/^-- \+goose Down/ {exit} {print}' "$migration" | gosu postgres psql -Xq -v ON_ERROR_STOP=1 "$@" -f -
    done
    gosu postgres psql -Xq -v ON_ERROR_STOP=1 <<'SQL'
GRANT USAGE ON SCHEMA luminor TO luminor_p4_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_p4_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events, luminor.user_totp TO luminor_p4_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_p4_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_p4_api;
SQL
    mkdir "/shared/$arm"
    od -An -N24 -tx1 /dev/urandom | tr -d ' \n' > "/shared/$arm/password"
    gosu postgres "$bootstrap" --username admin < "/shared/$arm/password"
    printf 'host=/shared/socket dbname=%s user=luminor_p4_api password=%s sslmode=disable\n' \
        "$PGDATABASE" "$LUMINOR_P4_DB_PASSWORD" > "/shared/$arm/db-url"
    od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "/shared/$arm/totp-key"
done
unset LUMINOR_P4_DB_PASSWORD
postgres --version
touch /shared/ready
while :; do
    sleep 1 &
    wait "$!"
done
