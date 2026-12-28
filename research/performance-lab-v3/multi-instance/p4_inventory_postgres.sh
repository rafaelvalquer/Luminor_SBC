#!/bin/sh
# PostgreSQL da bancada P4. Execute sem rede, com /shared em volume descartável.
set -eu
umask 077
migrations=${1:?diretório de migrations}
bootstrap=${2:?binário admin-bootstrap}
long_snapshot=${LUMINOR_P4_CDR_LONG_SNAPSHOT:-0}
case "${LUMINOR_DOCKER_SBC_VCPUS:-4}" in
    4) arms='1x4 2x2 4x1' ;;
    8) arms='1x8 2x4 4x2' ;;
    *) printf '%s\n' 'Orçamento de CPU da fixture P4 inválido.' >&2; exit 2 ;;
esac
case "$long_snapshot" in
    0) summary_materialization= ;;
    1) summary_materialization=MATERIALIZED ;;
    *) printf '%s\n' 'Perfil de snapshot CDR inválido.' >&2; exit 2 ;;
esac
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
local luminor_p4_1x4 luminor_p4_cdr_1x4 scram-sha-256
local luminor_p4_2x2 luminor_p4_cdr_2x2 scram-sha-256
local luminor_p4_4x1 luminor_p4_cdr_4x1 scram-sha-256
local luminor_p4_1x8 luminor_p4_cdr_1x8 scram-sha-256
local luminor_p4_2x4 luminor_p4_cdr_2x4 scram-sha-256
local luminor_p4_4x2 luminor_p4_cdr_4x2 scram-sha-256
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
for arm in $arms; do
    export PGDATABASE="luminor_p4_$arm"
    cdr_role="luminor_p4_cdr_$arm"
    LUMINOR_P4_CDR_PASSWORD=$(od -An -N24 -tx1 /dev/urandom | tr -d ' \n')
    export LUMINOR_P4_CDR_PASSWORD
    gosu postgres createdb "$PGDATABASE"
    for migration in "$migrations"/*.sql; do
        if grep -q '^-- +goose NO TRANSACTION' "$migration"; then
            set --
        else
            set -- --single-transaction
        fi
        awk '/^-- \+goose Down/ {exit} {print}' "$migration" | gosu postgres psql -Xq -v ON_ERROR_STOP=1 "$@" -f -
    done
    gosu postgres psql -Xq -v ON_ERROR_STOP=1 -v cdr_role="$cdr_role" <<'SQL'
\getenv cdr_password LUMINOR_P4_CDR_PASSWORD
SET password_encryption = 'scram-sha-256';
CREATE ROLE :"cdr_role" LOGIN PASSWORD :'cdr_password';
REVOKE CONNECT ON DATABASE :"DBNAME" FROM PUBLIC;
GRANT CONNECT ON DATABASE :"DBNAME" TO luminor_p4_api, :"cdr_role";
GRANT USAGE ON SCHEMA luminor TO luminor_p4_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions, luminor.sessions, luminor.user_totp TO luminor_p4_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events, luminor.user_totp TO luminor_p4_api;
GRANT INSERT (username, password_hash, role_name) ON luminor.users TO luminor_p4_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_p4_api;
GRANT USAGE ON SCHEMA luminor TO :"cdr_role";
GRANT SELECT, INSERT ON luminor.cdr_event, luminor.commercial_session, luminor.cdr_milestone TO :"cdr_role";
GRANT UPDATE (observed_us, sip_response, producer_sequence) ON luminor.cdr_milestone TO :"cdr_role";
SQL
    mkdir "/shared/$arm"
    od -An -N24 -tx1 /dev/urandom | tr -d ' \n' > "/shared/$arm/password"
    gosu postgres "$bootstrap" --username admin < "/shared/$arm/password"
    printf 'host=/shared/socket dbname=%s user=luminor_p4_api password=%s sslmode=disable\n' \
        "$PGDATABASE" "$LUMINOR_P4_DB_PASSWORD" > "/shared/$arm/db-url"
    printf 'host=/shared/socket dbname=%s user=%s password=%s sslmode=disable\n' \
        "$PGDATABASE" "$cdr_role" "$LUMINOR_P4_CDR_PASSWORD" > "/shared/$arm/cdr-db-url"
    od -An -N32 -tx1 /dev/urandom | tr -d ' \n' > "/shared/$arm/totp-key"
done
unset LUMINOR_P4_DB_PASSWORD LUMINOR_P4_CDR_PASSWORD
postgres --version
touch /shared/ready

# A fixture é o único cliente do relatório. O pedido só transporta um identificador
# de correlação. O SQL fixo usa o socket local e uma transação somente leitura.
read_cdr_snapshot() {
    directory="/shared/$1"
    mode=$2
    request="$directory/cdr-$mode.request"
    [ ! -L "$request" ] && [ -f "$request" ] || return 0
    token=$(head -c 33 "$request")
    rm -f "$request"
    [ "${#token}" -eq 32 ] || return 0
    case "$token" in *[!0-9a-f]*) return 0 ;; esac
    response=$(mktemp "$directory/cdr-$mode.XXXXXXXX")
    audit=false
    summary=false
    case "$mode" in audit) audit=true ;; summary) summary=true ;; esac
    if PGDATABASE="luminor_p4_$1" PGOPTIONS='-c default_transaction_read_only=on -c statement_timeout=5000' \
        gosu postgres psql -XqAt -v ON_ERROR_STOP=1 -v token="$token" \
        -v audit="$audit" -v summary="$summary" -v long_snapshot="$long_snapshot" \
        -v summary_materialization="$summary_materialization" > "$response" <<'SQL'
\if :audit
SELECT json_build_object(
    'token', :'token',
    'counts', json_build_object(
        'sessions', (SELECT count(*) FROM luminor.commercial_session),
        'events', (SELECT count(*) FROM luminor.cdr_event),
        'milestones', (SELECT count(*) FROM luminor.cdr_milestone)),
    'sessions', (SELECT coalesce(json_agg(s), '[]') FROM
        (SELECT * FROM luminor.commercial_session ORDER BY node, boot, logical_call LIMIT 64) AS s),
    'events', (SELECT coalesce(json_agg(json_build_object('id', e.id, 'event', convert_from(e.payload, 'UTF8')::json)), '[]')
        FROM (SELECT id, payload FROM luminor.cdr_event ORDER BY id LIMIT 128) AS e),
    'milestones', (SELECT coalesce(json_agg(m), '[]') FROM
        (SELECT * FROM luminor.cdr_milestone ORDER BY node, boot, logical_call, producer_sequence LIMIT 128) AS m));
\elif :summary
\if :long_snapshot
SET work_mem = '64MB';
\endif
-- Serialização compatível com p4_cdr.py. Delimite todos os campos, use '-' para SIP ausente
-- e ordene por bytes no locale C. O resultado fica constante em tamanho por braço.
WITH sessions AS (
    SELECT concat_ws('|', node, boot, logical_call) AS line FROM luminor.commercial_session
), milestones AS (
    SELECT concat_ws('|', node, boot, logical_call, leg, attempt, phase, producer_sequence, observed_us,
                     coalesce(sip_response::text, '-')) AS line FROM luminor.cdr_milestone
), events AS :summary_materialization (
    SELECT id, convert_from(payload, 'UTF8')::jsonb AS event FROM luminor.cdr_event
), persisted AS (
    SELECT concat_ws('|', id, event#>>'{Identity,Node}', event#>>'{Identity,Boot}', event#>>'{Identity,Call}',
                     event->>'Leg', event->>'Attempt', event->>'Kind', event#>>'{Identity,Sequence}',
                     (extract(epoch FROM (event#>>'{CDR,observed_at}')::timestamptz) * 1000000)::bigint,
                     coalesce(event#>>'{CDR,sip_response}', '-')) AS line FROM events
), aggregates AS (
    SELECT 'sessions' AS relation, count(*) AS quantity,
           encode(sha256(convert_to(coalesce(string_agg(line, E'\n' ORDER BY line COLLATE "C"), ''), 'UTF8')), 'hex') AS digest
    FROM sessions
    UNION ALL
    SELECT 'events', count(*),
           encode(sha256(convert_to(coalesce(string_agg(line, E'\n' ORDER BY line COLLATE "C"), ''), 'UTF8')), 'hex')
    FROM persisted
    UNION ALL
    SELECT 'milestones', count(*),
           encode(sha256(convert_to(coalesce(string_agg(line, E'\n' ORDER BY line COLLATE "C"), ''), 'UTF8')), 'hex')
    FROM milestones
)
SELECT json_build_object('token', :'token', 'counts', json_object_agg(relation, quantity),
                         'sha256', json_object_agg(relation, digest)) FROM aggregates;
\else
SELECT json_build_object('token', :'token', 'counts', json_build_object(
    'sessions', (SELECT count(*) FROM luminor.commercial_session),
    'events', (SELECT count(*) FROM luminor.cdr_event),
    'milestones', (SELECT count(*) FROM luminor.cdr_milestone)));
\endif
SQL
    then
        mv -f "$response" "$directory/cdr-$mode.json"
    else
        rm -f "$response"
        return 1
    fi
}

while :; do
    for arm in $arms; do
        for mode in audit counts summary; do read_cdr_snapshot "$arm" "$mode"; done
    done
    sleep 0.25 &
    wait "$!"
done
