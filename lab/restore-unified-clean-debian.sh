#!/usr/bin/env bash
# Restore the lab backup after a fresh installation, using the bundle telemetry helper.
set -euo pipefail
umask 077
export LC_ALL=C

verify_backup() (
    cd -- "$1" || return 1
    local expected
    expected=$(printf '%s\n' backup.dump counts.txt initial-admin-password opensips.cfg \
        profile.json revision.txt rtpengine.conf totp-key)

    # A valid checksum for a subset is insufficient before the database swap.
    [[ -z $(find . -mindepth 1 -maxdepth 1 ! \( -type f -links 1 \) -printf x -quit) ]] || return 1
    cmp -s <(printf '%s\n' "$expected" SHA256SUMS | tr '\n' '\0' | sort -z) \
        <(find . -mindepth 1 -maxdepth 1 -printf '%f\0' | sort -z) || return 1
    cmp -s <(printf '%s\n' "$expected") <(
        awk 'length($1) == 64 && $1 ~ /^[0-9a-f]+$/ && substr($0, 65, 2) == "  " {
            print substr($0, 67)
            next
        }
        { print "invalid checksum entry" }
        ' SHA256SUMS | sort
    ) || return 1
    sha256sum --check --strict --quiet SHA256SUMS || return 1
    ! grep -Fqx '# luminor-requires: registrant-unix-v1' opensips.cfg
)

pg() {
    runuser -u postgres -- env -i PATH=/usr/bin:/bin \
        psql -XAtq -v ON_ERROR_STOP=1 --host=/var/run/postgresql --port=5432 \
        --username=postgres --dbname=luminor_alpha "$@"
}

counts_sql='SELECT (SELECT count(*) FROM luminor.commercial_session),(SELECT count(*) FROM luminor.cdr_milestone),(SELECT count(*) FROM luminor.sip_trace_message)'

prepare_postgres_restore() {
    # Decode the whole archive before stopping services. psql gets a complete
    # script even if pg_restore encounters a corrupt data block.
    pg_restore --clean --if-exists --no-owner --no-privileges --file=- <"$1" >"$2"
}

# Restore only the destination's local schema grants. The snapshot never
# supplies ACLs, and PostgreSQL recreates its objects during the restore.
capture_restore_acl=$(cat <<'SQL'
SET LOCAL search_path = pg_catalog, pg_temp;

CREATE TEMP VIEW luminor_restore_grant_commands AS
WITH acl_commands AS (
    SELECT e.grantor, e.grantee, e.is_grantable, e.privilege_type AS privilege,
           format('SCHEMA %I', n.nspname) AS object
    FROM pg_namespace n
    CROSS JOIN LATERAL aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) e
    WHERE n.nspname = 'luminor'
    UNION ALL
    SELECT e.grantor, e.grantee, e.is_grantable, e.privilege_type,
           format('%s %I.%I', CASE WHEN c.relkind = 'S' THEN 'SEQUENCE' ELSE 'TABLE' END, n.nspname, c.relname)
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
    CROSS JOIN LATERAL aclexplode(coalesce(c.relacl,
        acldefault(CASE WHEN c.relkind = 'S' THEN 's' ELSE 'r' END::"char", c.relowner))) e
    WHERE n.nspname = 'luminor' AND c.relkind IN ('r','p','v','m','f','S')
    UNION ALL
    SELECT e.grantor, e.grantee, e.is_grantable, format('%s (%I)', e.privilege_type, a.attname),
           format('TABLE %I.%I', n.nspname, c.relname)
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid
                        JOIN pg_namespace n ON n.oid = c.relnamespace
    CROSS JOIN LATERAL aclexplode(a.attacl) e
    WHERE n.nspname = 'luminor' AND a.attnum > 0 AND NOT a.attisdropped
    UNION ALL
    SELECT e.grantor, e.grantee, e.is_grantable, e.privilege_type,
           format('%s %I.%I(%s)', CASE WHEN p.prokind = 'p' THEN 'PROCEDURE' ELSE 'FUNCTION' END,
                  n.nspname, p.proname, pg_get_function_identity_arguments(p.oid))
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
    CROSS JOIN LATERAL aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) e
    WHERE n.nspname = 'luminor'
    UNION ALL
    SELECT e.grantor, e.grantee, e.is_grantable, e.privilege_type, format('TYPE %I.%I', n.nspname, t.typname)
    FROM pg_type t JOIN pg_namespace n ON n.oid = t.typnamespace
    CROSS JOIN LATERAL aclexplode(coalesce(t.typacl, acldefault('T', t.typowner))) e
    WHERE n.nspname = 'luminor' AND t.typisdefined
      AND (t.typrelid = 0 OR EXISTS (SELECT FROM pg_class c WHERE c.oid = t.typrelid AND c.relkind = 'c'))
      AND NOT EXISTS (SELECT FROM pg_type base WHERE base.typarray = t.oid)
), normalized AS (
    SELECT *, CASE WHEN grantee = 0 THEN 'PUBLIC' ELSE quote_ident(pg_get_userbyid(grantee)) END AS role
    FROM acl_commands
)
SELECT grantor,
       format('GRANT %s ON %s TO %s%s', privilege, object, role,
              CASE WHEN is_grantable THEN ' WITH GRANT OPTION' ELSE '' END) AS command,
       format('REVOKE %s ON %s FROM %s', privilege, object, role) AS revoke
FROM normalized;

CREATE TEMP TABLE luminor_restore_local_grants AS
    SELECT grantor, command FROM pg_temp.luminor_restore_grant_commands;

DO $$
BEGIN
    IF EXISTS (
        SELECT FROM pg_temp.luminor_restore_local_grants
        WHERE grantor <> (SELECT oid FROM pg_roles WHERE rolname = current_user)
    ) THEN
        RAISE EXCEPTION 'destination ACL has an unsupported grantor';
    END IF;
END $$;
SQL
)
apply_restore_acl=$(cat <<'SQL'
DO $$
DECLARE
    grant_statement text;
BEGIN
    FOR grant_statement IN
        SELECT DISTINCT current_acl.revoke FROM pg_temp.luminor_restore_grant_commands current_acl
        WHERE NOT EXISTS (
            SELECT FROM pg_temp.luminor_restore_local_grants saved
            WHERE saved.grantor = current_acl.grantor AND saved.command = current_acl.command
        )
    LOOP
        EXECUTE grant_statement;
    END LOOP;
    FOR grant_statement IN SELECT command FROM pg_temp.luminor_restore_local_grants LOOP
        EXECUTE grant_statement;
    END LOOP;
    IF EXISTS (
        (SELECT grantor, command FROM pg_temp.luminor_restore_grant_commands
         EXCEPT SELECT * FROM pg_temp.luminor_restore_local_grants)
        UNION ALL
        (SELECT * FROM pg_temp.luminor_restore_local_grants
         EXCEPT SELECT grantor, command FROM pg_temp.luminor_restore_grant_commands)
    ) THEN
        RAISE EXCEPTION 'restored PostgreSQL ACL differs from the destination';
    END IF;
END $$;
SQL
)

# pg_restore --clean only drops functions named by the archive. Save the
# destination's capture-gap state before dropping a function absent from v20.
prepare_restore_capture_gap=$(cat <<'SQL'
CREATE TEMP TABLE luminor_restore_capture_gap AS
    SELECT EXISTS (
        SELECT FROM pg_attribute WHERE attrelid = to_regclass('luminor.sip_trace')
          AND attname = 'capture_gap' AND NOT attisdropped
    ) AS enabled, NULL::bigint AS destination_version;

DO $$
BEGIN
    IF to_regclass('public.goose_db_version') IS NOT NULL THEN
        UPDATE pg_temp.luminor_restore_capture_gap
        SET destination_version = (
            SELECT max(version_id) FROM (
                SELECT DISTINCT ON (version_id) version_id, is_applied
                FROM public.goose_db_version ORDER BY version_id, id DESC
            ) AS latest WHERE is_applied
        );
        IF (SELECT destination_version > 25 FROM pg_temp.luminor_restore_capture_gap) THEN
            RAISE EXCEPTION 'destination PostgreSQL schema is newer than this restore';
        END IF;
        IF (SELECT destination_version >= 24 FROM pg_temp.luminor_restore_capture_gap) THEN
            DROP FUNCTION IF EXISTS luminor.complete_initial_password(bytea, text, bytea);
        END IF;
    END IF;
    IF (SELECT enabled FROM pg_temp.luminor_restore_capture_gap) THEN
        DROP TRIGGER IF EXISTS sip_trace_preserve_capture_gap ON luminor.sip_trace;
        DROP FUNCTION IF EXISTS luminor.preserve_sip_trace_capture_gap();
    END IF;
END
$$;
SQL
)

restore_migration_up() {
    if [[ -f $1 ]]; then
        awk '
            { sub(/\r$/, "") }
            /^-- \+goose Up$/ {
                if (phase) { bad = 1; exit }
                phase = 1
                next
            }
            /^-- \+goose Down$/ {
                if (phase != 1) { bad = 1; exit }
                phase = 2
                next
            }
            phase == 1 {
                if ($0 !~ /^[[:space:]]*(--|$)/) statement = 1
                print
            }
            END { if (bad || phase != 2 || !statement) exit 1 }
        ' "$1"
    fi
}

restore_capture_gap_sql() {
    local capture_gap tls_diagnostic packet_capture initial_password cdr_numbers
    capture_gap=$(restore_migration_up "${1:-/usr/share/luminor/sbc/migrations/00021_sip_trace_capture_gap.sql}") || return
    tls_diagnostic=$(restore_migration_up "${2:-/usr/share/luminor/sbc/migrations/00022_sip_trace_tls_diagnostic.sql}") || return
    packet_capture=$(restore_migration_up "${3:-/opt/luminor/sbc/alpha/current/migrations/00023_packet_capture_permissions.sql}") || return
    initial_password=$(restore_migration_up "${4:-/opt/luminor/sbc/alpha/current/migrations/00024_initial_password.sql}") || return
    cdr_numbers=$(restore_migration_up "${5:-/opt/luminor/sbc/alpha/current/migrations/00025_cdr_numbers.sql}") || return
    cat <<SQL
DO \$upgrade\$
DECLARE
    migration constant text := \$capture_gap\$
$capture_gap
\$capture_gap\$;
    tls_migration constant text := \$tls_diagnostic\$
$tls_diagnostic
\$tls_diagnostic\$;
    pcap_migration constant text := \$packet_capture\$
$packet_capture
\$packet_capture\$;
    activation_migration constant text := \$activation_migration\$
$initial_password
\$activation_migration\$;
    cdr_numbers_migration constant text := \$cdr_numbers_migration\$
$cdr_numbers
\$cdr_numbers_migration\$;
    restored_version bigint;
    destination_version constant bigint := (SELECT c.destination_version FROM pg_temp.luminor_restore_capture_gap c);
BEGIN
    IF destination_version IS NOT NULL THEN
        IF to_regclass('public.goose_db_version') IS NULL THEN
            RAISE EXCEPTION 'restored PostgreSQL migration history is missing';
        END IF;
        SELECT max(version_id) INTO restored_version FROM (
            SELECT DISTINCT ON (version_id) version_id, is_applied
            FROM public.goose_db_version ORDER BY version_id, id DESC
        ) AS latest WHERE is_applied;
        IF restored_version > destination_version THEN
            RAISE EXCEPTION 'destination cannot restore a newer PostgreSQL schema';
        END IF;
    END IF;

    IF (SELECT enabled FROM pg_temp.luminor_restore_capture_gap) AND NOT EXISTS (
        SELECT FROM pg_attribute WHERE attrelid = to_regclass('luminor.sip_trace')
          AND attname = 'capture_gap' AND NOT attisdropped
    ) THEN
        IF restored_version IS DISTINCT FROM 20 OR
           destination_version IS NULL OR destination_version NOT BETWEEN 21 AND 25 OR
           migration !~ '[^[:space:]]' THEN
            RAISE EXCEPTION 'SIP capture gap restore requires schema 20, destination 21 to 25 and the installed migration 21';
        END IF;
        EXECUTE migration;
        IF NOT EXISTS (
            SELECT FROM pg_attribute WHERE attrelid = to_regclass('luminor.sip_trace')
              AND attname = 'capture_gap' AND NOT attisdropped
        ) OR NOT EXISTS (
            SELECT FROM pg_trigger WHERE tgrelid = to_regclass('luminor.sip_trace')
              AND tgname = 'sip_trace_preserve_capture_gap' AND tgenabled IN ('O', 'A') AND NOT tgisinternal
        ) THEN
            RAISE EXCEPTION 'SIP capture gap migration did not install its column and trigger';
        END IF;
        INSERT INTO public.goose_db_version (version_id, is_applied) VALUES (21, true);
        restored_version := 21;
    END IF;

    IF destination_version BETWEEN 22 AND 25 THEN
        IF restored_version = 21 THEN
            IF tls_migration !~ '[^[:space:]]' THEN
                RAISE EXCEPTION 'SIP TLS diagnostic restore requires the installed migration 22';
            END IF;
            EXECUTE tls_migration;
            INSERT INTO public.goose_db_version (version_id, is_applied) VALUES (22, true);
            restored_version := 22;
        ELSIF restored_version IS NULL OR restored_version NOT BETWEEN 22 AND destination_version THEN
            RAISE EXCEPTION 'SIP TLS diagnostic restore requires source schema 20 through the destination version';
        END IF;
        IF NOT EXISTS (
            SELECT FROM pg_constraint WHERE conrelid = to_regclass('luminor.sip_trace_message')
              AND conname = 'sip_trace_message_tls_diagnostic_pair' AND convalidated
        ) THEN
            RAISE EXCEPTION 'SIP TLS diagnostic constraint missing after PostgreSQL restore';
        END IF;
    END IF;

    IF destination_version BETWEEN 23 AND 25 THEN
        IF restored_version = 22 THEN
            IF pcap_migration !~ '[^[:space:]]' THEN
                RAISE EXCEPTION 'Packet Capture restore requires the installed migration 23';
            END IF;
            EXECUTE pcap_migration;
            INSERT INTO public.goose_db_version (version_id, is_applied) VALUES (23, true);
            restored_version := 23;
        ELSIF restored_version IS NULL OR restored_version NOT BETWEEN 23 AND destination_version THEN
            RAISE EXCEPTION 'Packet Capture restore requires a reconciled source schema';
        END IF;
        IF NOT EXISTS (
            SELECT FROM pg_constraint c
            JOIN pg_attribute a ON a.attrelid = c.conrelid AND c.conkey = ARRAY[a.attnum]
            WHERE c.conrelid = to_regclass('luminor.audit_events') AND c.contype = 'c'
              AND c.conname = 'audit_events_packet_capture_id_check' AND c.convalidated
              AND a.attname = 'packet_capture_id' AND a.atttypid = 'text'::regtype
              AND pg_get_expr(c.conbin, c.conrelid) = '(packet_capture_id ~ ''^[a-f0-9]{32}$''::text)'
        ) THEN
            RAISE EXCEPTION 'Packet Capture audit constraint missing after PostgreSQL restore';
        END IF;
    END IF;

    IF destination_version >= 24 THEN
        IF restored_version = 23 THEN
            IF activation_migration !~ '[^[:space:]]' THEN
                RAISE EXCEPTION 'initial password restore requires the installed migration 24';
            END IF;
            EXECUTE activation_migration;
            INSERT INTO public.goose_db_version (version_id, is_applied) VALUES (24, true);
            restored_version := 24;
        ELSIF restored_version IS NULL OR restored_version NOT BETWEEN 24 AND destination_version THEN
            RAISE EXCEPTION 'initial password restore requires a reconciled source schema';
        END IF;
        IF NOT EXISTS (
            SELECT FROM pg_constraint c WHERE c.conrelid = to_regclass('luminor.users')
              AND c.conname = 'initial_password_admin_only' AND c.convalidated
        ) OR NOT EXISTS (
            SELECT FROM pg_proc p WHERE p.oid = to_regprocedure('luminor.complete_initial_password(bytea,text,bytea)')
              AND p.prosecdef AND p.proconfig = ARRAY['search_path=pg_catalog']
        ) THEN
            RAISE EXCEPTION 'initial password controls missing after PostgreSQL restore';
        END IF;
        IF EXISTS (SELECT FROM luminor.users WHERE password_change_required) THEN
            RAISE EXCEPTION 'backup contains an administrator whose initial activation was not completed';
        END IF;
        REVOKE ALL ON FUNCTION luminor.complete_initial_password(bytea, text, bytea) FROM PUBLIC;
        IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'luminor_alpha_api') THEN
            GRANT EXECUTE ON FUNCTION luminor.complete_initial_password(bytea, text, bytea) TO luminor_alpha_api;
        END IF;
    END IF;
    IF destination_version = 25 THEN
        IF restored_version = 24 THEN
            IF cdr_numbers_migration !~ '[^[:space:]]' THEN
                RAISE EXCEPTION 'CDR number restore requires the installed migration 25';
            END IF;
            EXECUTE cdr_numbers_migration;
            INSERT INTO public.goose_db_version (version_id, is_applied) VALUES (25, true);
        ELSIF restored_version IS DISTINCT FROM 25 THEN
            RAISE EXCEPTION 'CDR number restore requires a reconciled source schema';
        END IF;
        IF (SELECT count(*) FROM pg_attribute WHERE attrelid = to_regclass('luminor.cdr_milestone')
            AND attname IN ('origin_number','destination_number') AND NOT attisdropped
            AND atttypid = 'text'::regtype AND NOT attnotnull) <> 2 THEN
            RAISE EXCEPTION 'CDR number projection is missing after PostgreSQL restore';
        END IF;
    END IF;
END
\$upgrade\$;
SQL
}

restore_postgres() {
    local expected=$2 check capture_gap counters="$counts_sql" fields="sessions, milestones, messages"
    local -a witness=() receipt=() capture_acl=() apply_acl=()
    if [[ ! $expected =~ ^[0-9]+(\|[0-9]+){2}$ ]]; then
        [[ $expected =~ ^[0-9]+(\|[0-9]+){3}$ || $expected =~ ^[0-9]+(\|[0-9]+){6}$ ]] || return 1
        counters+=',(SELECT count(*) FROM luminor.call_routing_attempt)'
        fields+=', attempts'
        witness=(--command="SELECT 'LUMINOR_RESTORE_XID=' || pg_current_xact_id()")
        if [[ $expected =~ ^[0-9]+(\|[0-9]+){6}$ ]]; then
            counters+=',(SELECT count(*) FROM luminor.call_media_rtcp_window)'
            counters+=',(SELECT count(*) FROM luminor.call_media_rtcp_window_conflict)'
            counters+=',(SELECT count(*) FROM luminor.call_media_rtcp_observation)'
            fields+=', windows, conflicts, observations'
            capture_acl=(--command="$capture_restore_acl")
            apply_acl=(--command="$apply_restore_acl")
        fi
    fi
    check=$(cat <<SQL
DO \$\$
BEGIN
    IF (SELECT concat_ws('|', $fields)
        FROM ($counters) AS restored($fields)) <> '$expected' THEN
        RAISE EXCEPTION 'restored PostgreSQL counts differ from the backup';
    END IF;
END \$\$;
SQL
)
    if [[ ${3:-} ]]; then
        [[ $3 =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || return 1
        receipt=(--command="SET LOCAL synchronous_commit = on;
            CREATE SCHEMA IF NOT EXISTS luminor_lab_recovery;
            CREATE TABLE IF NOT EXISTS luminor_lab_recovery.observability_commit (token uuid PRIMARY KEY);
            INSERT INTO luminor_lab_recovery.observability_commit VALUES ('$3');")
    fi
    capture_gap=$(restore_capture_gap_sql "${4:-}" "${5:-}" "${6:-}" "${7:-}" "${8:-}") || return
    pg --single-transaction "${witness[@]}" "${capture_acl[@]}" --command="$prepare_restore_capture_gap" \
        --file=- --command="$capture_gap" --command="$check" "${apply_acl[@]}" "${receipt[@]}" <"$1"
}

if [[ ${BASH_SOURCE[0]} != "$0" ]]; then
    return
fi

if [[ ${1:-} == --verify-backup ]]; then
    [[ $# == 2 ]]
    verify_backup "$2"
    exit
fi

input=${1:?input directory}
evidence=${2:?evidence directory}
backup=${3:?read-only backup directory}
[[ $EUID == 0 && $(cat /proc/1/comm) == systemd ]]
[[ ${LUMINOR_CLEAN_VM:-0} == 1 && $(systemd-detect-virt --vm) == qemu ]]
[[ $backup == /opt/lab-backup && $(findmnt -n -o OPTIONS -T "$backup") =~ (^|,)ro(,|$) ]]
[[ $(ip -o link show | wc -l) == 1 && -z $(ip -4 route show default) && -z $(ip -6 route show default) ]]
verify_backup "$backup"
release=$(cat "$backup/revision.txt")
app=/opt/luminor/sbc/alpha/current
config=/etc/luminor/sbc
[[ ! -e $config/registrant.enabled && ! -L $config/registrant.enabled ]] ||
    { printf 'A restauração integrada ainda não recupera a base protegida do REGISTER.\n' >&2; exit 1; }
[[ $(cat "$app/COMMIT") == "$release" ]]
[[ $(cat "$config/cdr-spool.env") == LUMINOR_CDR_NODE=unified-node ]]
mapfile -t trace_env <"$config/sip-trace.env"
[[ ${#trace_env[@]} == 2 && ${trace_env[0]} == LUMINOR_SIP_TRACE_NODE=unified-node ]]
[[ ${trace_env[1]} == LUMINOR_SIP_TRACE_LISTENERS=192.168.56.20:5060,127.0.0.1:15060 ]]
listeners=${trace_env[1]#*=}
# Derive identity from the installed package pair before touching configuration or DB.
ng_modules=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-opensips-modules)
ng_config=$(dpkg-query -W -f='${X-Luminor-B2B-NG-Identity}' luminor-sbc-config)
ng_manifest=/usr/lib/luminor/sbc/b2b-ng-context-identity-v1.sha256
ng_env=/etc/luminor/sbc/ng-context-identity.env
ng_launcher=/usr/lib/luminor/sbc/opensips-runtime.sh
ng_flags=()
if [[ $ng_modules == v1 && $ng_config == v1 ]]; then
    [[ -f $ng_manifest && ! -L $ng_manifest && -f $ng_env && ! -L $ng_env &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_manifest") == 0:0:644:1 &&
       $(stat -c '%u:%g:%a:%h' -- "$ng_env") == 0:0:600:1 ]] &&
        printf '%s\n' 'LUMINOR_B2B_NG_CONTEXT_IDENTITY=1' | cmp -s -- "$ng_env" - ||
        { echo 'Invalid persistent B2B NG identity selection' >&2; exit 69; }
    export LUMINOR_B2B_NG_CONTEXT_IDENTITY=1
    ng_flags+=(--ng-context-identity)
elif [[ $ng_modules || $ng_config || -e $ng_manifest || -L $ng_manifest ||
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
check_ng_fixture "$backup/opensips.cfg"
if grep -Eq '^# luminor-requires: media-observation-m3|^[[:space:]]*modparam[[:space:]]*\([[:space:]]*[^,]+,[[:space:]]*"media_audio_codec"' "$backup/opensips.cfg"; then
    [[ $("$ng_launcher" --check-media-m3-offline-artifact "$backup/opensips.cfg") == m3 ]] || exit 69
fi
if grep -Eq '^# luminor-requires: media-offer-refusal-mf1|^[[:space:]]*modparam[[:space:]]*\([[:space:]]*[^,]+,[[:space:]]*"media_offer_refusal"' "$backup/opensips.cfg"; then
    echo 'Media offer refusal history requires durable observability storage; use restore-unified-observability.py' >&2
    exit 69
fi
expected_counts=$(cat "$backup/counts.txt")
[[ $expected_counts =~ ^[0-9]+\|[0-9]+\|[0-9]+$ ]]
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
bundle=$work/alpha
mkdir "$bundle"
prepare_postgres_restore "$backup/backup.dump" "$work/restore.sql"
tar -xzf "$input/alpha.tar.gz" -C "$bundle"
[[ $(cat "$bundle/COMMIT") == "$release" ]]
(cd "$bundle" && sha256sum --strict --check --quiet SHA256SUMS)
if ((${#ng_flags[@]})); then
    python3 -B "$bundle/opensips/compile-trunks.py" "$backup/profile.json" "${ng_flags[@]}" --out "$work/identity-check.cfg"
    check_ng_fixture "$work/identity-check.cfg"
fi
systemctl stop luminor-sbc-signaling.service luminor-sbc-cdr-spool.service luminor-sbc-sip-trace.service \
    luminor-sbc-alpha.target luminor-sbc-api.service luminor-sbc-agent.service postgresql@17-main.service
systemctl start postgresql@17-main.service
[[ $(pg -c "$counts_sql") == '0|0|0' ]]
restore_postgres "$work/restore.sql" "$expected_counts"
install -m 0600 "$backup/totp-key" "$backup/initial-admin-password" "$config/alpha/"
bash "$input/lab/install-alpha-console.sh" "$release" "$bundle" >"$evidence/alpha-restored.log" 2>&1
bash "$input/installer/install-telemetry.sh" unified-node "$listeners" 1
install -m 0644 "$backup/opensips.cfg" "$backup/rtpengine.conf" "$config/"
systemctl restart luminor-sbc-media.service luminor-sbc-signaling.service
pg -c "$counts_sql" >"$evidence/restored-counts.txt"
(cd "$backup" && sha256sum backup.dump opensips.cfg rtpengine.conf profile.json) >"$evidence/restored.sha256"
