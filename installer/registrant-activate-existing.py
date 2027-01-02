#!/usr/bin/env python3
"""Coordinated REGISTER activation and failure recovery for an installed Alpha."""

import argparse
import base64
import json
import os
from pathlib import Path
import re
import runpy
import secrets
import socket
import stat
import subprocess
import time

HERE = Path(__file__).resolve().parent
PRE = runpy.run_path(HERE / ("preflight-existing.py" if HERE.name == "registrant-admin"
                              else "registrant-preflight-existing.py"))
BASE = PRE["BASE"]
ACTIVE = PRE["ACTIVE"]
ACTIVE_MARKER = BASE / "registrant.enabled"
ACTIVE_BINDINGS = BASE / "registrant-bindings.json"
ACTIVE_PROFILE = BASE / "registrant-profile.json"
ADMIN_WRAPPER = PRE["ADMIN_LAUNCHER"]
JOURNAL = Path("/var/lib/luminor-registrant-transition")
SERVICE = "luminor-sbc-signaling.service"
API = "luminor-sbc-api.service"
POSTGRES = "postgresql@17-main.service"
ALPHA = b"luminor-sbc-alpha.target"
BROKER = "luminor-registrant-admin.service"
GROUP = "luminor-registrant-api"
UNIT_ROOT = Path("/etc/systemd/system")
PG_DROPIN = UNIT_ROOT / (POSTGRES + ".d") / "luminor-alpha.conf"
PG_INDEPENDENT = b"[Unit]\n"
PG_PART_OF_ALPHA = PG_INDEPENDENT + b"PartOf=" + ALPHA + b"\n"
RELEASE_HELPER = Path("/usr/lib/luminor/sbc/registrant.py")
SIGNAL_POSTGRES = UNIT_ROOT / (SERVICE + ".d") / "registrant.conf"
SIGNAL_EDITOR = UNIT_ROOT / (SERVICE + ".d") / "registrant-console.conf"
API_EDITOR = UNIT_ROOT / (API + ".d") / "registrant-console.conf"
BROKER_FILE = UNIT_ROOT / BROKER
BROKER_LINK = UNIT_ROOT / (SERVICE + ".wants") / BROKER
EDITOR_SOCKET = Path("/run/luminor-registrant-admin/control.sock")
FIFO = Path("/run/luminor-sbc-signaling/registrant-mi.fifo")
HBA = Path("/etc/postgresql/17/main/pg_hba.conf")
IDENT = HBA.with_name("pg_ident.conf")
MANAGED_DATABASE = "luminor_registrant"
SCHEMAS = {
    "standard-create.sql": "536a24242d037b9c98fde86ecc1a570f3a22c5f1e8689967abf12c95e330c6d8",
    "registrant-create.sql": "1295df26fdc88f06355613d71d2c1e6d39cf167d197d6ce72230e9b3a8445f4e",
}
NEW_PATHS = (ACTIVE_MARKER, ACTIVE_BINDINGS, ACTIVE_PROFILE, RELEASE_HELPER,
             SIGNAL_POSTGRES, SIGNAL_EDITOR, API_EDITOR, BROKER_FILE, BROKER_LINK, ADMIN_WRAPPER)
POSTGRES_UNIT = b"[Unit]\nWants=postgresql@17-main.service\nAfter=postgresql@17-main.service\n"


TransitionError = PRE["TransitionError"]
digest = PRE["digest"]


def run(*command, timeout=30, check=True, **kwargs):
    result = subprocess.run(command, capture_output=True, timeout=timeout,
                            env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"},
                            check=False, **kwargs)
    if check and result.returncode:
        raise TransitionError(f"Comando local recusado: {Path(command[0]).name}.")
    return result


def systemctl(*args, timeout=40, check=True):
    return run("/usr/bin/systemctl", *args, timeout=timeout, check=check)


def sql(statement, database="luminor_alpha"):
    return run("/usr/sbin/runuser", "-u", "postgres", "--", "/usr/bin/psql", "-XAtqw", "-h",
               "/var/run/postgresql", "-p", "5432", "-d", database, "-v", "ON_ERROR_STOP=1",
               input=statement, text=True, timeout=15).stdout.strip()


def trusted_release_files(release):
    manifest = PRE["read_root_file"](release / "SHA256SUMS", 2 * 1024 * 1024)
    files = {}
    for entry in ("registrant-admin/registrant.py", "registrant-admin/install.sh",
                  "registrant-admin/luminor-registrant-admin.service"):
        content = PRE["read_root_file"](release / entry, 512 * 1024)
        pattern = rb"(?m)^([0-9a-f]{64})  " + re.escape(entry.encode("ascii")) + rb"$"
        if re.findall(pattern, manifest) != [digest(content).encode("ascii")]:
            raise TransitionError("Arquivo da ativação diverge do manifesto Alpha.")
        files[entry.rsplit("/", 1)[1]] = content
    return files


def sync_dir(directory):
    fd = os.open(directory, os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private_write(path, content):
    with path.open("xb") as out:
        out.write(content)
        out.flush()
        os.fsync(out.fileno())
    sync_dir(path.parent)


def install_file(path, content, mode, *, owner=(0, 0)):
    # Deployments hold the local signaling lock when replacing any active file.
    import tempfile
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".luminor-registrant-", delete=False) as staged:
        name = Path(staged.name)
        try:
            staged.write(content)
            os.fchmod(staged.fileno(), mode)
            os.fchown(staged.fileno(), *owner)
            staged.flush()
            os.fsync(staged.fileno())
            os.replace(name, path)
            sync_dir(path.parent)
        finally:
            name.unlink(missing_ok=True)


def capture_access_file(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_nlink != 1
                or not 0 < metadata.st_size <= 256 * 1024 or metadata.st_mode & 0o022):
            raise TransitionError("Arquivo de acesso do PostgreSQL inválido.")
        data = stream.read(metadata.st_size + 1)
        if len(data) != metadata.st_size:
            raise TransitionError("Arquivo de acesso mudou durante a leitura.")
    return data, [metadata.st_uid, metadata.st_gid, stat.S_IMODE(metadata.st_mode)]


def drained():
    result = run("/usr/bin/curl", "-fsS", "--max-time", "4", "--unix-socket",
                 "/run/luminor-sbc-agent/control.sock", "http://localhost/v1/sip/sessions?limit=1",
                 timeout=6)
    if json.loads(result.stdout).get("legs") != []:
        raise TransitionError("A sinalização ainda tem pernas SIP ativas.")


def sip_ready():
    # The configured readiness socket is local to OpenSIPS.
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        client.bind(("127.0.0.1", 0))
        client.settimeout(0.6)
        port = client.getsockname()[1]
        token = secrets.token_hex(12)
        request = (
            "OPTIONS sip:127.0.0.1:15060 SIP/2.0\r\n"
            f"Via: SIP/2.0/UDP 127.0.0.1:{port};branch=z9hG4bK-{token}\r\n"
            f"From: <sip:readiness@127.0.0.1>;tag={token}\r\n"
            "To: <sip:127.0.0.1>\r\n"
            f"Call-ID: {token}\r\nCSeq: 1 OPTIONS\r\n"
            "Max-Forwards: 4\r\nContent-Length: 0\r\n\r\n"
        ).encode("ascii")
        for _ in range(25):
            client.sendto(request, ("127.0.0.1", 15060))
            try:
                data, address = client.recvfrom(8192)
            except TimeoutError:
                continue
            if (address == ("127.0.0.1", 15060) and data.startswith(b"SIP/2.0 200 ")
                    and f"\r\ncall-id: {token}\r\n".encode("ascii") in data.lower()):
                return
        raise TransitionError("A sinalização não confirmou prontidão pelo socket SIP local.")


def broker_ready():
    deadline = time.monotonic() + 24
    while time.monotonic() < deadline:
        try:
            if stat.S_ISFIFO(FIFO.lstat().st_mode) and stat.S_ISSOCK(EDITOR_SOCKET.lstat().st_mode):
                response = run("/usr/bin/curl", "-fsS", "--max-time", "14", "--max-filesize", "1024",
                               "--unix-socket", str(EDITOR_SOCKET),
                               "http://localhost/v1/ready", timeout=15)
                if json.loads(response.stdout).get("ready") is True:
                    return
        except (OSError, ValueError, subprocess.SubprocessError, TransitionError):
            pass
        time.sleep(0.2)
    raise TransitionError("Os canais privados de REGISTER não confirmaram prontidão.")


def operation_label(token):
    if not re.fullmatch(r"[a-f0-9]{32}", token):
        raise TransitionError("Identificador inválido no diário local.")
    return f"Ativação local de REGISTER {token}"


def reserve(state, candidate):
    artifact = base64.b64encode(candidate).decode("ascii")
    source_revision = state["source_revision"]
    source_deployment = state["source_deployment"]
    candidate_sha = state["candidate_sha"]
    profile_sha = state["profile_sha"]
    source_sha = state["source_sha"]
    description = operation_label(state["token"])
    outcome = sql(f"""
BEGIN;
SET LOCAL lock_timeout = '5s';
SELECT pg_advisory_xact_lock(1279872329, 4);
WITH revision AS (
    INSERT INTO luminor.configuration_revisions (description, profile, profile_sha256, opensips_config, opensips_sha256)
    SELECT '{description}', r.profile, r.profile_sha256, convert_from(decode('{artifact}', 'base64'), 'UTF8'),
           '{candidate_sha}'
    FROM luminor.configuration_revisions r JOIN luminor.configuration_deployments d ON d.revision_id = r.id
    WHERE r.id = {source_revision} AND d.id = {source_deployment} AND d.status = 'applied'
      AND r.profile_sha256 = '{profile_sha}' AND r.opensips_sha256 = '{source_sha}'
      AND d.id = (SELECT max(id) FROM luminor.configuration_deployments WHERE status = 'applied')
      AND NOT EXISTS (SELECT 1 FROM luminor.configuration_deployments
          WHERE status IN ('pending', 'applying', 'recovery_required'))
    RETURNING id
), validated AS (
    INSERT INTO luminor.configuration_validations (revision_id, result)
    SELECT id, 'approved' FROM revision RETURNING id, revision_id
), deployment AS (
    INSERT INTO luminor.configuration_deployments
        (revision_id, previous_revision_id, validation_id, operation, status, restart_authorized)
    SELECT revision_id, {source_revision}, id, 'publish', 'applying', true FROM validated
    RETURNING id, revision_id
), audited AS (
    INSERT INTO luminor.audit_events (event_type, configuration_revision_id)
    SELECT 'config.registrant.activation.started', revision_id FROM deployment
)
SELECT id FROM deployment;
COMMIT;""")
    if not outcome.isdecimal() or int(outcome) < 1:
        raise TransitionError("A revisão SIP ativa mudou durante a reserva da ativação.")
    return int(outcome)


def operation(state):
    description = operation_label(state["token"])
    result = sql(f"""
SELECT json_build_array(d.id, d.status, r.id, r.profile_sha256, r.opensips_sha256)
FROM luminor.configuration_deployments d JOIN luminor.configuration_revisions r ON r.id = d.revision_id
WHERE r.description = '{description}' AND d.previous_revision_id = {state["source_revision"]}
  AND d.operation = 'publish';""")
    if not result:
        return None
    pending = json.loads(result)
    if pending[3:] != [state["profile_sha"], state["candidate_sha"]]:
        raise TransitionError("Histórico de ativação incompatível com o diário local.")
    return pending


def finish(operation_id, status):
    event = {"applied": "applied", "failed": "restored_locally"}[status]
    outcome = sql(f"""
BEGIN;
SET LOCAL lock_timeout = '5s';
SELECT pg_advisory_xact_lock(1279872329, 4);
WITH finished AS (
    UPDATE luminor.configuration_deployments
    SET status = '{status}', finished_at = CURRENT_TIMESTAMP
    WHERE id = {operation_id} AND status IN ('applying', 'recovery_required')
    RETURNING revision_id
), audited AS (
    INSERT INTO luminor.audit_events (event_type, configuration_revision_id)
    SELECT 'config.registrant.activation.{event}', revision_id FROM finished
)
SELECT count(*) FROM finished;
COMMIT;""")
    if outcome != "1":
        raise TransitionError("O resultado da ativação não pôde ser conciliado no histórico.")


def database_objects():
    return tuple(sql("""
SELECT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'luminor_registrant'),
       EXISTS (SELECT 1 FROM pg_database WHERE datname = 'luminor_registrant');""",
                     database="postgres").split("|"))


def check_database_capacity():
    tasks = systemctl("show", "-P", "TasksCurrent", SERVICE).stdout.strip()
    if not re.fullmatch(rb"[1-9][0-9]*", tasks):
        raise TransitionError("O systemd não informou os processos ativos da sinalização.")

    # OpenSIPS 3.6.11 opens a REGISTER connection in each module child.
    # Count all current tasks and leave two additional slots for startup.
    required = int(tasks) + 2
    available = sql("""
SELECT current_setting('max_connections')::integer
       - current_setting('reserved_connections')::integer
       - current_setting('superuser_reserved_connections')::integer
       - count(*)
FROM pg_stat_activity
WHERE backend_type IN ('client backend', 'walsender') AND pid <> pg_backend_pid();""",
                    database="postgres")
    if not re.fullmatch(r"-?[0-9]+", available):
        raise TransitionError("O PostgreSQL não informou a capacidade de conexões.")
    slots = int(available)
    if slots < required:
        raise TransitionError(
            f"Capacidade PostgreSQL insuficiente para ativar o REGISTER: "
            f"{max(0, slots)} conexões disponíveis, estimativa de {required} necessárias. "
            "Revise a capacidade do cluster antes de tentar novamente.")


def prereqs():
    if any(os.path.lexists(path) for path in NEW_PATHS):
        raise TransitionError("A seleção ou os serviços do REGISTER já existem ou precisam de recuperação.")
    if database_objects() != ("f", "f"):
        raise TransitionError("Já existe uma base ou conta PostgreSQL do registrante.")
    for unit in (SERVICE, API, POSTGRES):
        systemctl("is-active", "--quiet", unit)
    if (systemctl("show", "-P", "User", SERVICE).stdout.strip() != b"opensips"
            or systemctl("show", "-P", "DynamicUser", SERVICE).stdout.strip() != b"no"):
        raise TransitionError("A unidade SIP precisa usar a identidade estática opensips.")
    versions = run("/usr/bin/dpkg-query", "-W", "-f=${Version}\n", "opensips", "opensips-postgres-module")
    if versions.stdout.splitlines() != [b"3.6.11-1", b"3.6.11-1"]:
        raise TransitionError("As versões instaladas de OpenSIPS e do módulo PostgreSQL precisam ser 3.6.11-1.")


def postgres_part_of_alpha():
    targets = systemctl("show", "-P", "PartOf", POSTGRES).stdout.split()
    if any(unit.encode("ascii") in targets for unit in (
            SERVICE, API, BROKER, "luminor-sbc-agent.service")):
        raise TransitionError("O PostgreSQL está vinculado diretamente a um serviço do REGISTER.")
    return ALPHA in targets


def postgres_dropin():
    if not os.path.lexists(PG_DROPIN):
        return None
    contents = PRE["read_root_file"](PG_DROPIN, 4096)
    info = PG_DROPIN.lstat()
    metadata = (info.st_uid, info.st_gid, stat.S_IMODE(info.st_mode), info.st_nlink)
    if metadata != (0, 0, 0o644, 1) or contents not in (PG_PART_OF_ALPHA, PG_INDEPENDENT):
        raise TransitionError("Vínculo do PostgreSQL ao Alpha diverge da configuração do instalador.")
    return contents


def set_postgres_dropin(contents):
    previous = postgres_dropin()
    if previous is None:
        raise TransitionError("O vínculo do PostgreSQL ao Alpha desapareceu durante a operação.")
    if previous != contents:
        install_file(PG_DROPIN, contents, 0o644)
    systemctl("daemon-reload")
    if postgres_part_of_alpha() != (contents == PG_PART_OF_ALPHA):
        raise TransitionError("O systemd não confirmou o vínculo esperado do PostgreSQL ao Alpha.")


def postgres_pid():
    before = systemctl("show", "-P", "MainPID", POSTGRES).stdout.strip()
    if not re.fullmatch(rb"[1-9][0-9]*", before):
        raise TransitionError("O PostgreSQL não tem um processo principal ativo.")
    return before


def verify_postgres_pid(expected):
    if postgres_pid() != expected:
        raise TransitionError("O PostgreSQL reiniciou durante a transição do REGISTER.")


def restart_api_with_postgres_running(expected):
    if postgres_part_of_alpha():
        raise TransitionError("O PostgreSQL ainda depende do Alpha e a API não pode ser reiniciada.")
    verify_postgres_pid(expected)
    systemctl("restart", API)
    systemctl("is-active", "--quiet", API)
    verify_postgres_pid(expected)


def schema_files(directory):
    if directory.resolve(strict=True) != directory:
        raise TransitionError("Informe o diretório absoluto de schemas verificados do bundle.")
    files = {}
    for name, expected in SCHEMAS.items():
        data = PRE["read_root_file"](directory / name, 256 * 1024)
        if digest(data) != expected:
            raise TransitionError("Schema do REGISTER diverge da edição 3.6.11 homologada.")
        files[name] = data
    return files


def state_load():
    directory = JOURNAL.lstat()
    if (not stat.S_ISDIR(directory.st_mode) or directory.st_uid != 0 or directory.st_mode & 0o077
            or JOURNAL.resolve(strict=True) != JOURNAL):
        raise TransitionError("Diário de recuperação inválido.")
    state = json.loads(PRE["read_root_file"](JOURNAL / "state.json", 8192))
    for field in ("source_sha", "profile_sha", "candidate_sha"):
        if not re.fullmatch(r"[a-f0-9]{64}", state[field]):
            raise TransitionError("Hash inválido no diário de recuperação.")
    for field in ("source_deployment", "source_revision"):
        if type(state[field]) is not int or state[field] < 1:
            raise TransitionError("Revisão inválida no diário de recuperação.")
    if "postgres_part_of_alpha" in state and type(state["postgres_part_of_alpha"]) is not bool:
        raise TransitionError("Vínculo do PostgreSQL inválido no diário de recuperação.")
    operation_label(state["token"])
    return state


def create_journal(source, artifact, candidate, launcher, schemas, detach_postgres):
    import tempfile
    source_deployment, source_revision, profile_sha, source_sha, profile = source
    temporary = Path(tempfile.mkdtemp(prefix=".luminor-registrant-transition-", dir=JOURNAL.parent))
    trusted = trusted_release_files(launcher.parents[1])
    active_info = ACTIVE.stat()
    state = {
        "token": secrets.token_hex(16),
        "source_deployment": source_deployment,
        "source_revision": source_revision,
        "profile_sha": profile_sha,
        "source_sha": source_sha,
        "candidate_sha": digest(candidate),
        "active_mode": stat.S_IMODE(active_info.st_mode),
        "active_gid": active_info.st_gid,
        "release": str(launcher.parents[1]),
        "group_existed": run("/usr/bin/getent", "group", GROUP, check=False).returncode == 0,
        "pg_access": {},
        "postgres_part_of_alpha": detach_postgres,
    }
    private_write(temporary / "old.cfg", artifact)
    private_write(temporary / "candidate.cfg", candidate)
    private_write(temporary / "profile.json", profile)
    private_write(temporary / "registrant.py", trusted["registrant.py"])
    private_write(temporary / "empty.json", b'{"registrations": []}\n')
    private_write(temporary / "bindings.json", b"{}\n")
    private_write(temporary / "broker.service", trusted["luminor-registrant-admin.service"])
    private_write(temporary / "admin-wrapper.sh", PRE["admin_launcher_contents"](launcher))
    schema_dir = temporary / "registrant"
    schema_dir.mkdir(mode=0o700)
    for name, content in schemas.items():
        private_write(schema_dir / name, content)
    helper = runpy.run_path(temporary / "registrant.py")
    for path, prefix in ((HBA, helper["HBA_RULES"].encode("ascii")),
                         (IDENT, b"luminor_sbc_registrant opensips luminor_registrant\n")):
        data, mode = capture_access_file(path)
        if b"luminor_registrant" in data or b"luminor_sbc_registrant" in data:
            raise TransitionError("O PostgreSQL já possui regras de acesso do REGISTER.")
        private_write(temporary / (path.name + ".before"), data)
        private_write(temporary / (path.name + ".after"), prefix + data)
        state["pg_access"][path.name] = mode
    private_write(temporary / "state.json", json.dumps(state, sort_keys=True).encode("ascii"))
    os.rename(temporary, JOURNAL)
    sync_dir(JOURNAL.parent)
    return state


def new_file_contents():
    return {
        ACTIVE_MARKER: b"registrant-unix-v1\n",
        ACTIVE_BINDINGS: b"{}\n",
        ACTIVE_PROFILE: PRE["read_root_file"](JOURNAL / "profile.json", PRE["MAX_PROFILE"]),
        RELEASE_HELPER: PRE["read_root_file"](JOURNAL / "registrant.py", 512 * 1024),
        SIGNAL_POSTGRES: POSTGRES_UNIT,
        SIGNAL_EDITOR: (
            b"[Service]\nEnvironment=LUMINOR_REGISTRANT_ADMIN=1\n"
            b"BindReadOnlyPaths=/etc/luminor/sbc/opensips-registrant-runtime.sh:"
            b"/usr/lib/luminor/sbc/opensips-runtime.sh\n"
        ),
        API_EDITOR: b"[Service]\nSupplementaryGroups=luminor-registrant-api\n",
        BROKER_FILE: PRE["read_root_file"](JOURNAL / "broker.service", 65536),
        ADMIN_WRAPPER: PRE["read_root_file"](JOURNAL / "admin-wrapper.sh", PRE["MAX_ARTIFACT"]),
    }


def prepared_files():
    return (
        PRE["read_root_file"](JOURNAL / "old.cfg", PRE["MAX_ARTIFACT"]),
        PRE["read_root_file"](JOURNAL / "candidate.cfg", PRE["MAX_ARTIFACT"]),
    )


def install_selected_runtime(state, candidate):
    pg_pid = postgres_pid()
    files = new_file_contents()
    run("/usr/bin/python3", "-IB", str(JOURNAL / "registrant.py"), "--service-user", "opensips",
        "--bindings", str(JOURNAL / "bindings.json"), "provision", "--",
        str(JOURNAL / "empty.json"), str(JOURNAL / "profile.json"), timeout=120)
    if sql("SELECT count(*) FROM public.registrant;", database=MANAGED_DATABASE) != "0":
        raise TransitionError("A base inicial de REGISTER não está vazia.")
    if PRE["ALPHA_CURRENT"].resolve(strict=True) != Path(state["release"]):
        raise TransitionError("A versão Alpha mudou durante o provisionamento.")
    drained()
    for path, mode in ((RELEASE_HELPER, 0o600), (SIGNAL_POSTGRES, 0o644), (ACTIVE_BINDINGS, 0o644),
                       (ACTIVE_PROFILE, 0o600), (ACTIVE_MARKER, 0o644)):
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
        install_file(path, files[path], mode)
    install_file(ACTIVE, candidate, state["active_mode"], owner=(0, state["active_gid"]))
    run("/usr/bin/bash", str(Path(state["release"]) / "registrant-admin/install.sh"), timeout=55)
    drained()
    check_database_capacity()
    if state["postgres_part_of_alpha"]:
        set_postgres_dropin(PG_INDEPENDENT)
    systemctl("restart", SERVICE)
    sip_ready()
    broker_ready()
    restart_api_with_postgres_running(pg_pid)


def restore_postgres(state):
    for path in (HBA, IDENT):
        current, current_metadata = capture_access_file(path)
        before = PRE["read_root_file"](JOURNAL / (path.name + ".before"), 256 * 1024)
        after = PRE["read_root_file"](JOURNAL / (path.name + ".after"), 256 * 1024)
        uid, gid, mode = state["pg_access"][path.name]
        if [uid, gid, mode] != current_metadata or current not in (before, after):
            raise TransitionError("Configuração PostgreSQL divergente do diário de recuperação.")
        if current != before:
            install_file(path, before, mode, owner=(uid, gid))
    # The previous attempt may have restored files just before it was interrupted.
    if sql("SELECT pg_reload_conf();", database="postgres") != "t":
        raise TransitionError("O PostgreSQL não confirmou a recarga de retorno.")
    role, database = database_objects()
    if database == "t":
        if sql("""
SELECT pg_get_userbyid(datdba) = 'postgres'
       AND shobj_description(oid, 'pg_database') = 'luminor-sbc registrant-unix-v1'
FROM pg_database WHERE datname = 'luminor_registrant';""", database="postgres") != "t":
            raise TransitionError("A base de REGISTER não está identificada como criada pelo provisionador.")
        table = sql("SELECT to_regclass('public.registrant') IS NOT NULL;", database=MANAGED_DATABASE)
        if table == "t" and sql("SELECT count(*) FROM public.registrant;", database=MANAGED_DATABASE) != "0":
            raise TransitionError("A base de REGISTER contém contas e precisa de recuperação especializada.")
        sql("DROP DATABASE luminor_registrant;", database="postgres")
    if role == "t":
        if sql("""
SELECT shobj_description(oid, 'pg_authid') = 'luminor-sbc registrant-unix-v1'
FROM pg_authid WHERE rolname = 'luminor_registrant';""", database="postgres") != "t":
            raise TransitionError("A conta de REGISTER não está identificada como criada pelo provisionador.")
        sql("DROP ROLE luminor_registrant;", database="postgres")


def restore(state):
    current_operation = operation(state)
    if current_operation is None or current_operation[1] == "failed":
        return
    if current_operation[1] not in {"applying", "recovery_required"}:
        raise TransitionError("A operação não está em estado recuperável.")
    detach_postgres = state.get("postgres_part_of_alpha")
    if detach_postgres is None:
        # Older journals predate any changes to the cluster drop-in.
        detach_postgres = postgres_dropin() == PG_PART_OF_ALPHA
        state["postgres_part_of_alpha"] = detach_postgres
        install_file(JOURNAL / "state.json", json.dumps(state, sort_keys=True).encode("ascii"), 0o600)
    old, candidate = prepared_files()
    active = PRE["read_root_file"](ACTIVE, PRE["MAX_ARTIFACT"])
    if (digest(old) != state["source_sha"] or digest(candidate) != state["candidate_sha"]
            or active not in (old, candidate)):
        raise TransitionError("Artefato divergente do diário de recuperação.")
    files = new_file_contents()
    present = {path for path in files if os.path.lexists(path)}
    for path in present:
        if PRE["read_root_file"](path, PRE["MAX_ARTIFACT"]) != files[path]:
            raise TransitionError("Um arquivo do REGISTER foi alterado fora da operação.")
    if os.path.lexists(BROKER_LINK) and BROKER_LINK.resolve(strict=True) != BROKER_FILE:
        raise TransitionError("O vínculo de inicialização do REGISTER está inconsistente.")
    if detach_postgres:
        set_postgres_dropin(PG_INDEPENDENT)
    elif postgres_part_of_alpha():
        raise TransitionError("O PostgreSQL passou a depender do Alpha durante a transição.")
    pg_pid = postgres_pid()
    signaling_touched = active != old or bool(present & {ACTIVE_MARKER, SIGNAL_EDITOR, SIGNAL_POSTGRES})
    if signaling_touched:
        systemctl("stop", SERVICE)
    if BROKER_FILE in present:
        systemctl("disable", "--now", BROKER)
    for path in present:
        path.unlink()
        sync_dir(path.parent)
    if active != old:
        install_file(ACTIVE, old, state["active_mode"], owner=(0, state["active_gid"]))
    # Always reconcile systemd. On retry all files can already match the old
    # composition while the engine is stopped or a cached drop-in is still active.
    systemctl("daemon-reload")
    for unit in (SERVICE, API):
        if systemctl("is-failed", "--quiet", unit, check=False).returncode == 0:
            systemctl("reset-failed", unit)
    systemctl("start", SERVICE)
    sip_ready()
    restart_api_with_postgres_running(pg_pid)
    if not state["group_existed"] and run("/usr/bin/getent", "group", GROUP, check=False).returncode == 0:
        run("/usr/sbin/groupdel", GROUP)
    restore_postgres(state)
    if detach_postgres:
        set_postgres_dropin(PG_PART_OF_ALPHA)
    verify_postgres_pid(pg_pid)
    finish(current_operation[0], "failed")


def begin(schema_directory, expected_deployment):
    if os.path.lexists(JOURNAL):
        earlier = state_load()
        finished = operation(earlier)
        if finished is not None and finished[1] != "failed":
            raise TransitionError("Já existe uma ativação registrada. Confira o diário ou execute recover.")
        os.rename(JOURNAL, JOURNAL.with_name(f"{JOURNAL.name}-{earlier['token']}"))
        sync_dir(JOURNAL.parent)
    prereqs()
    launcher = PRE["installed_launcher"]()
    artifact = PRE["read_root_file"](ACTIVE, PRE["MAX_ARTIFACT"])
    source = PRE["verify_source"](PRE["query_database"](PRE["SOURCE_QUERY"]), artifact)
    if source[0] != expected_deployment:
        raise TransitionError("A publicação ativa mudou. Confira o ID antes de autorizar nova tentativa.")
    PRE["verify_agent_compiler"](source[-1], artifact)
    candidate = PRE["stage_candidate"](artifact)
    schemas = schema_files(schema_directory)
    drained()
    sip_ready()
    check_database_capacity()
    detach_postgres = postgres_dropin() == PG_PART_OF_ALPHA
    if postgres_part_of_alpha() != detach_postgres:
        raise TransitionError("O vínculo ativo do PostgreSQL ao Alpha diverge do arquivo do instalador.")
    state = create_journal(source, artifact, candidate, launcher, schemas, detach_postgres)
    PRE["check_artifact"](launcher, "--check", ACTIVE)
    PRE["check_artifact"](launcher, "--check-registrant-artifact", JOURNAL / "candidate.cfg")
    if PRE["read_root_file"](ACTIVE, PRE["MAX_ARTIFACT"]) != artifact:
        raise TransitionError("O artefato ativo mudou durante a preparação.")
    operation_id = reserve(state, candidate)
    try:
        install_selected_runtime(state, candidate)
        finish(operation_id, "applied")
    except (Exception, KeyboardInterrupt):
        restore(state)
        raise
    return operation_id


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    activate = actions.add_parser("apply")
    activate.add_argument("--schemas", type=Path, required=True)
    activate.add_argument("--expected-active-deployment", type=int, required=True)
    activate.add_argument("--restart-signaling", action="store_true", required=True)
    actions.add_parser("recover")
    args = parser.parse_args()
    try:
        if os.geteuid() != 0 or HERE.name != "registrant-admin":
            raise TransitionError("Execute como root no pacote Alpha instalado.")
        os.umask(0o077)
        with PRE["lock_local_operation"]():
            if args.action == "recover":
                restore(state_load())
                print("REGISTER_TRANSITION_RECOVERY_CHECKED")
            else:
                result = begin(args.schemas, args.expected_active_deployment)
                print(f"REGISTER_TRANSITION_APPLIED operation={result}")
    except TransitionError as error:
        raise SystemExit(str(error)) from None
    except (OSError, subprocess.SubprocessError, TypeError, ValueError, KeyboardInterrupt):
        raise SystemExit("A ativação não foi concluída. Confira o diário local antes de tentar novamente.") from None


if __name__ == "__main__":
    main()
