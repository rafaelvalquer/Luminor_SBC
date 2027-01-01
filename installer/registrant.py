"""Validate and provision the local PostgreSQL store used by OpenSIPS REGISTER."""

import argparse
import csv
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile


DATABASE = "luminor_registrant"
OWNER_MARKER = "luminor-sbc registrant-unix-v1"
CLUSTER = Path("/etc/postgresql/17/main")
HBA_RULES = """# Luminor SBC registrant-unix-v1
local luminor_registrant postgres peer
local luminor_registrant luminor_registrant peer map=luminor_sbc_registrant
local luminor_registrant all reject
"""
SIGNALING_USERS = ("luminor-sbc-signaling", "opensips")
MAX_INPUT = 64 * 1024


class ProvisionError(Exception):
    pass


def unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ProvisionError("duplicate JSON key in REGISTER input")
    return result


def read_secret(path):
    descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as source:
        metadata = os.fstat(source.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_nlink != 1
                or stat.S_IMODE(metadata.st_mode) not in (0o400, 0o600)):
            raise ProvisionError("REGISTER input requires a root-owned regular file in mode 0400 or 0600")
        contents = source.read(MAX_INPUT + 1)
    if len(contents) > MAX_INPUT:
        raise ProvisionError("REGISTER input exceeds its size limit")
    return json.loads(contents, object_pairs_hook=unique_object)


def endpoint(address, port):
    ip = ipaddress.IPv4Address(address)
    if (not isinstance(address, str) or ip.is_unspecified or ip.is_loopback
            or ip.is_multicast or ip.is_link_local or ip.is_reserved
            or type(port) is not int or not 1024 <= port <= 65535):
        raise ProvisionError("REGISTER requires a unicast IPv4 endpoint with an unprivileged port")
    return f"{ip}:{port}"


def registration_user(aor, username, password, expiry):
    if not isinstance(aor, str) or len(aor) > 128:
        raise ProvisionError("invalid REGISTER address of record")
    parts = re.fullmatch(r"sip:([A-Za-z0-9_.+~-]{1,64})@([A-Za-z0-9.-]{1,100})", aor)
    if not parts or not all(
        re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
        for label in parts[2].split(".")
    ):
        raise ProvisionError("invalid REGISTER address of record")
    if (not isinstance(username, str) or not re.fullmatch(r"[!-~]{1,64}", username)
            or not isinstance(password, str) or not re.fullmatch(r"[ -~]{1,64}", password)
            or type(expiry) is not int or not 60 <= expiry <= 3600):
        raise ProvisionError("invalid REGISTER credential or expiry")
    return parts[1]


def rows_from_profile(settings, profile):
    if not isinstance(settings, dict) or set(settings) != {"registrations"}:
        raise ProvisionError("REGISTER input requires the registrations list")
    records = settings["registrations"]
    if not isinstance(records, list) or len(records) > 128:
        raise ProvisionError("REGISTER accepts at most 128 registrations")
    trunks = {row["id"]: row for row in profile["trunks"]}
    listeners = profile.get("sip_listeners", {})
    registered = set()
    rows = []
    bindings = {}
    for record in records:
        fields = {"trunk", "aor", "username", "password", "expiry"}
        if (not isinstance(record, dict) or not fields <= record.keys()
                or record.keys() - fields - {"enabled"} or type(record.get("enabled", True)) is not bool):
            raise ProvisionError("invalid fields in REGISTER entry")
        name, aor, username, password, expiry = (
            record[key] for key in ("trunk", "aor", "username", "password", "expiry")
        )
        trunk = trunks.get(name)
        if not trunk or trunk["direction"] != "outbound" or trunk.get("transport", "udp") != "udp":
            raise ProvisionError("REGISTER requires an explicit outbound UDP trunk from the profile")
        user = registration_user(aor, username, password, expiry)
        listener = listeners[trunk["listener"]] if listeners else {
            "bind": profile["listener"], "port": 5060, "transport": "udp"
        }
        if listener["transport"] != "udp":
            raise ProvisionError("REGISTER requires a UDP listener")
        bind = endpoint(listener["bind"], listener["port"])
        advertised = endpoint(listener.get("advertised_ip", profile.get("advertised_ip", listener["bind"])),
                              listener.get("advertised_port", listener["port"]))
        remote = profile.get("resolved_endpoints", {}).get(trunk["address"], trunk["address"])
        registrar = "sip:" + endpoint(remote, trunk["port"])
        binding = f"sip:{user}@{advertised}"
        key = (aor, binding, registrar)
        if key in registered:
            raise ProvisionError("duplicate REGISTER identity")
        registered.add(key)
        bindings[name] = [registrar, advertised, bind]
        rows.append((registrar, aor, username, password, binding, expiry, "udp:" + bind, name,
                     0 if record.get("enabled", True) else 1))
    return rows, bindings


def psql(database, sql, step):
    result = subprocess.run(
        ["/usr/sbin/runuser", "-u", "postgres", "--", "/usr/bin/psql",
         "-XAtqw", "-h", "/var/run/postgresql", "-p", "5432", "-d", database,
         "--set", "ON_ERROR_STOP=1"],
        input=sql, text=True, capture_output=True, timeout=30,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"},
        check=False,
    )
    if result.returncode:
        # COPY and constraint diagnostics can contain trunk credentials.
        raise ProvisionError(f"PostgreSQL failed during {step}")
    return result.stdout.rstrip("\n")


def ensure_database():
    state = psql("postgres", f"""
SELECT coalesce((
    SELECT CASE WHEN NOT rolsuper AND NOT rolinherit AND NOT rolcreaterole AND NOT rolcreatedb
        AND rolcanlogin AND NOT rolreplication AND NOT rolbypassrls AND rolpassword IS NULL
        AND NOT EXISTS (
            SELECT 1 FROM pg_auth_members m WHERE m.member = r.oid OR m.roleid = r.oid
        ) THEN shobj_description(oid, 'pg_authid') ELSE '' END
    FROM pg_authid r WHERE rolname = '{DATABASE}'
), '');
SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{DATABASE}');
SELECT coalesce((
    SELECT CASE WHEN pg_get_userbyid(datdba) = 'postgres'
        THEN shobj_description(oid, 'pg_database') ELSE '' END
    FROM pg_database WHERE datname = '{DATABASE}'
), '');
SELECT EXISTS (SELECT 1 FROM pg_database WHERE datname = '{DATABASE}');
""", "ownership checks").split("\n")
    role_description, role_exists, db_description, db_exists = state
    if ((role_exists == "t" and role_description != OWNER_MARKER)
            or (db_exists == "t" and db_description != OWNER_MARKER)):
        raise ProvisionError("existing REGISTER role or database has incompatible ownership")
    if role_exists == "f":
        psql("postgres", f"""
BEGIN;
CREATE ROLE {DATABASE} LOGIN NOINHERIT;
COMMENT ON ROLE {DATABASE} IS '{OWNER_MARKER}';
COMMIT;
""", "role creation")
    if db_exists == "f":
        psql("postgres", f"""
CREATE DATABASE {DATABASE} WITH OWNER postgres TEMPLATE template0;
COMMENT ON DATABASE {DATABASE} IS '{OWNER_MARKER}';
""", "database creation")
    psql("postgres", f"""
REVOKE ALL ON DATABASE {DATABASE} FROM PUBLIC;
GRANT CONNECT ON DATABASE {DATABASE} TO {DATABASE};
""", "database access grants")


def install_schema(directory):
    present = psql(DATABASE, """
SELECT to_regclass('public.version') IS NOT NULL, to_regclass('public.registrant') IS NOT NULL;
""", "schema inspection")
    if present == "f|f":
        schemas = [(directory / name).read_text(encoding="utf-8")
                   for name in ("standard-create.sql", "registrant-create.sql")]
        psql(DATABASE, "BEGIN;\n" + "\n".join(schemas) + "\nCOMMIT;\n", "schema creation")
    elif present != "t|t":
        raise ProvisionError("existing REGISTER schema is incomplete")
    if psql(DATABASE, """
SELECT count(*) = 1 AND bool_and(table_version = 3)
FROM public.version WHERE table_name = 'registrant';
""", "schema version check") != "t":
        raise ProvisionError("incompatible PostgreSQL REGISTER schema version")
    psql(DATABASE, f"""
CREATE TABLE IF NOT EXISTS public.luminor_registrant_trunk (
    aor varchar(255) NOT NULL,
    binding_uri varchar(255) NOT NULL,
    registrar varchar(255) NOT NULL,
    trunk varchar(32) NOT NULL,
    PRIMARY KEY (aor, binding_uri, registrar),
    FOREIGN KEY (aor, binding_uri, registrar)
        REFERENCES public.registrant (aor, binding_uri, registrar)
);
REVOKE ALL ON SCHEMA public FROM PUBLIC;
GRANT USAGE ON SCHEMA public TO {DATABASE};
REVOKE ALL ON public.luminor_registrant_trunk FROM PUBLIC;
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {DATABASE};
GRANT SELECT ON public.version, public.registrant TO {DATABASE};
""", "schema access grants")


def install_records(rows):
    values = io.StringIO()
    csv.writer(values, lineterminator="\n").writerows(rows)
    sql = """
BEGIN;
SET LOCAL log_error_verbosity = terse;
LOCK TABLE public.registrant IN EXCLUSIVE MODE;
CREATE TEMP TABLE desired ON COMMIT DROP AS
    SELECT registrar, aor, username, password, binding_uri, expiry, forced_socket, state
    FROM public.registrant WITH NO DATA;
ALTER TABLE desired ADD COLUMN trunk varchar(32) NOT NULL;
COPY desired (registrar, aor, username, password, binding_uri, expiry, forced_socket, trunk, state)
    FROM STDIN WITH (FORMAT csv);
""" + values.getvalue() + """\x5c.
DO $guard$
BEGIN
    IF EXISTS (
        SELECT aor, binding_uri, registrar FROM public.registrant
        EXCEPT SELECT aor, binding_uri, registrar FROM desired
    ) THEN
        RAISE EXCEPTION 'REGISTER source cannot omit an existing registration';
    END IF;
END;
$guard$;
INSERT INTO public.registrant (registrar, aor, username, password, binding_uri, expiry, forced_socket, state)
SELECT registrar, aor, username, password, binding_uri, expiry, forced_socket, state FROM desired
ON CONFLICT (aor, binding_uri, registrar) DO UPDATE SET
    username = EXCLUDED.username, password = EXCLUDED.password,
    expiry = EXCLUDED.expiry, forced_socket = EXCLUDED.forced_socket, state = EXCLUDED.state;
INSERT INTO public.luminor_registrant_trunk (aor, binding_uri, registrar, trunk)
SELECT aor, binding_uri, registrar, trunk FROM desired
ON CONFLICT (aor, binding_uri, registrar) DO UPDATE SET trunk = EXCLUDED.trunk;
COMMIT;
"""
    psql(DATABASE, sql, "protected registration update")


def replace_file(path, contents, metadata):
    descriptor, name = tempfile.mkstemp(prefix=".luminor-registrant-", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            os.fchown(output.fileno(), metadata.st_uid, metadata.st_gid)
            os.fchmod(output.fileno(), stat.S_IMODE(metadata.st_mode))
            output.write(contents)
            output.flush()
            os.fsync(output.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def configure_peer(service_user):
    hba = CLUSTER / "pg_hba.conf"
    ident = CLUSTER / "pg_ident.conf"
    rules = {
        hba: HBA_RULES.encode("ascii"),
        ident: f"luminor_sbc_registrant {service_user} luminor_registrant\n".encode("ascii"),
    }
    originals = {}
    changes = []
    for path, rule in rules.items():
        metadata = path.lstat()
        if not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1:
            raise ProvisionError("unexpected PostgreSQL access file type")
        original = path.read_bytes()
        remainder = original.removeprefix(rule)
        if b"luminor_registrant" in remainder or b"luminor_sbc_registrant" in remainder:
            raise ProvisionError("conflicting PostgreSQL rules for REGISTER")
        if remainder == original:
            originals[path] = (original, metadata)
    try:
        for path, (original, metadata) in originals.items():
            replace_file(path, rules[path] + original, metadata)
            changes.append(path)
        if psql("postgres", f"""
SELECT NOT EXISTS (SELECT 1 FROM pg_hba_file_rules WHERE error IS NOT NULL)
   AND NOT EXISTS (SELECT 1 FROM pg_ident_file_mappings WHERE error IS NOT NULL)
   AND (SELECT count(*) = 1 AND bool_and(
          sys_name = '{service_user}' AND pg_username = 'luminor_registrant'
        ) FROM pg_ident_file_mappings WHERE map_name = 'luminor_sbc_registrant');
""", "access-file checks") != "t":
            raise ProvisionError("PostgreSQL access configuration rejected")
        if changes and psql("postgres", "SELECT pg_reload_conf();", "access-file reload") != "t":
            raise ProvisionError("PostgreSQL refused to reload its access rules")
    except (OSError, ProvisionError, subprocess.SubprocessError):
        for path in reversed(changes):
            replace_file(path, *originals[path])
        if changes:
            psql("postgres", "SELECT pg_reload_conf();", "access-file rollback")
        raise


def read_binding_contract(contract):
    descriptor = os.open(contract, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(descriptor, "rb") as source:
        metadata = os.fstat(source.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1 or metadata.st_uid != 0
                or metadata.st_gid != 0 or stat.S_IMODE(metadata.st_mode) not in (0o600, 0o644)):
            raise ProvisionError("invalid local REGISTER endpoint contract")
        content = source.read(32769)
    if len(content) > 32768:
        raise ProvisionError("invalid local REGISTER endpoint contract")
    bindings = json.loads(content, object_pairs_hook=unique_object)
    if not isinstance(bindings, dict) or len(bindings) > 128:
        raise ProvisionError("invalid local REGISTER endpoint contract")
    return bindings


def export_records(destination, contract):
    if contract is None:
        raise ProvisionError("REGISTER export requires the local endpoint contract")
    bindings = read_binding_contract(contract)
    rows = json.loads(psql(DATABASE, """
SELECT coalesce(json_agg(json_build_array(m.trunk, r.aor, r.username, r.password,
    r.expiry, r.registrar, r.binding_uri, r.forced_socket, r.state,
    r.state IN (0, 1) AND r.proxy IS NULL AND r.third_party_registrant IS NULL
        AND r.binding_params IS NULL AND r.cluster_shtag IS NULL)
    ORDER BY m.trunk, r.aor, r.binding_uri, r.registrar), '[]')
FROM public.registrant r LEFT JOIN public.luminor_registrant_trunk m USING (aor, binding_uri, registrar);
""", "protected registration export"))
    if not isinstance(rows, list) or len(rows) > 128:
        raise ProvisionError("invalid number of stored registrations")
    records = []
    used = set()
    for trunk, aor, username, password, expiry, registrar, contact, socket, state, supported in rows:
        if supported is not True:
            raise ProvisionError("stored registration uses options outside the managed REGISTER profile")
        endpoints = bindings.get(trunk)
        if not isinstance(endpoints, list) or len(endpoints) != 3:
            raise ProvisionError("stored REGISTER entry lacks a matching trunk contract")
        peer, advertised, bind = endpoints
        user = registration_user(aor, username, password, expiry)
        if (registrar, contact, socket) != (peer, f"sip:{user}@{advertised}", f"udp:{bind}"):
            raise ProvisionError("stored REGISTER endpoints differ from the installed contract")
        used.add(trunk)
        record = {"trunk": trunk, "aor": aor, "username": username, "password": password, "expiry": expiry}
        if state == 1:
            record["enabled"] = False
        records.append(record)
    if set(bindings) != used:
        raise ProvisionError("local REGISTER contract contains a trunk without a stored registration")
    content = (json.dumps({"registrations": records}, ensure_ascii=True) + "\n").encode("ascii")
    if len(content) > MAX_INPUT:
        raise ProvisionError("protected REGISTER export exceeds its size limit")
    descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as output:
            os.fchown(output.fileno(), 0, 0)
            os.fchmod(output.fileno(), 0o600)
            output.write(content)
            output.flush()
            os.fsync(output.fileno())
    except OSError:
        destination.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("check", "provision", "export"))
    parser.add_argument("source", type=Path)
    parser.add_argument("profile", type=Path, nargs="?")
    parser.add_argument("--bindings", type=Path, help="verified endpoint contract for provisioning")
    parser.add_argument("--service-user", choices=SIGNALING_USERS, default=SIGNALING_USERS[0],
                        help="systemd signaling identity for PostgreSQL peer authentication")
    args = parser.parse_args()
    try:
        if os.geteuid() != 0:
            raise ProvisionError("REGISTER provisioning and export require root")
        if args.mode == "export":
            if args.profile is not None:
                parser.error("REGISTER export requires only the output file")
            export_records(args.source, args.bindings)
            return
        if args.profile is None:
            parser.error("REGISTER input validation and provisioning require the SIP profile")
        settings = read_secret(args.source)
        profile = json.loads(args.profile.read_text(encoding="utf-8"))
        rows, bindings = rows_from_profile(settings, profile)
        if args.bindings is not None and read_binding_contract(args.bindings) != bindings:
            raise ProvisionError("the installation profile differs from the saved REGISTER endpoints")
        if args.mode == "provision":
            if args.bindings is None:
                raise ProvisionError("REGISTER provisioning requires the verified endpoint contract")
            cluster = psql("postgres", "SHOW listen_addresses; SHOW hba_file; SHOW ident_file;", "cluster inspection")
            if cluster.split("\n") != ["", str(CLUSTER / "pg_hba.conf"), str(CLUSTER / "pg_ident.conf")]:
                raise ProvisionError("REGISTER requires the local Unix-only PostgreSQL 17 main cluster")
            ensure_database()
            install_schema(Path(__file__).resolve().parent / "registrant")
            install_records(rows)
            configure_peer(args.service_user)
        else:
            print(json.dumps(bindings, sort_keys=True))
    except ProvisionError as error:
        parser.exit(1, f"FAIL {error}\n")
    except (OSError, ValueError, AttributeError, KeyError, TypeError, subprocess.SubprocessError):
        parser.exit(1, "FAIL could not validate or provision REGISTER input\n")


if __name__ == "__main__":
    main()
