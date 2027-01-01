#!/usr/bin/env python3
"""Prepare a verified REGISTER transition from the currently applied Alpha revision."""

from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import sys


BASE = Path("/etc/luminor/sbc")
ACTIVE = BASE / "opensips.cfg"
ALPHA_RELEASES = Path("/opt/luminor/sbc/alpha/releases")
ALPHA_CURRENT = ALPHA_RELEASES.parent / "current"
RUNTIME_LAUNCHER = Path("/usr/lib/luminor/sbc/opensips-runtime.sh")
ADMIN_LAUNCHER = BASE / "opensips-registrant-runtime.sh"
MARKER = b"# luminor-requires: registrant-unix-v1\n"
MODULE_ANCHOR = b'loadmodule "b2b_entities.so"\n'
MODULES = b'loadmodule "db_postgres.so"\nloadmodule "uac_auth.so"\nloadmodule "uac_registrant.so"\n'
PARAMETER_ANCHOR = b'modparam("b2b_entities", "db_mode", 0)\n'
PARAMETERS = (
    b'modparam("uac_registrant", "db_url", "postgres://luminor_registrant@%2Fvar%2Frun%2Fpostgresql/luminor_registrant")\n'
    b'modparam("uac_registrant", "timer_interval", 10)\n'
)
MAX_ARTIFACT = 512 * 1024
MAX_PROFILE = 128 * 1024
SOURCE_QUERY = """
SELECT json_build_array(d.id, r.id, r.profile_sha256, r.opensips_sha256, encode(r.profile, 'hex'))
FROM luminor.configuration_deployments d
JOIN luminor.configuration_revisions r ON d.revision_id = r.id
WHERE d.status = 'applied'
  AND NOT EXISTS (
      SELECT 1 FROM luminor.configuration_deployments
      WHERE status IN ('pending', 'applying', 'recovery_required')
  )
ORDER BY d.id DESC
LIMIT 1;
"""


class TransitionError(Exception):
    pass


def digest(data):
    return hashlib.sha256(data).hexdigest()


def read_root_file(path, limit):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as source:
        metadata = os.fstat(source.fileno())
        if (not stat.S_ISREG(metadata.st_mode) or metadata.st_uid != 0 or metadata.st_nlink != 1
                or metadata.st_mode & 0o022 or not 0 < metadata.st_size <= limit):
            raise TransitionError("Arquivo local inválido para o preflight.")
        content = source.read(limit + 1)
    if len(content) != metadata.st_size:
        raise TransitionError("Arquivo local mudou durante a leitura.")
    return content


def stage_candidate(artifact):
    if len(artifact) > MAX_ARTIFACT or any(
        artifact.count(anchor) != 1 for anchor in (MODULE_ANCHOR, PARAMETER_ANCHOR)
    ):
        raise TransitionError("Artefato sem os pontos esperados de inserção do compilador.")
    for line in artifact.splitlines():
        directive = line.strip()
        if (re.match(rb"#[ \t]*luminor-requires:[ \t]*registrant", directive) or
                (re.match(rb"(loadmodule|modparam)\b", directive) and
                 re.search(rb"\b(db_postgres|uac_auth|uac_registrant)\b", directive))):
            raise TransitionError("O artefato ativo já contém uma configuração de REGISTER.")
    if not any(line.startswith(b"socket=udp:") and line != b"socket=udp:127.0.0.1:15060"
               for line in artifact.splitlines()):
        raise TransitionError("O artefato ativo precisa ter um listener SIP UDP.")
    candidate = MARKER + artifact.replace(MODULE_ANCHOR, MODULES + MODULE_ANCHOR).replace(
        PARAMETER_ANCHOR, PARAMETERS + PARAMETER_ANCHOR
    )
    if len(candidate) > MAX_ARTIFACT:
        raise TransitionError("O candidato excede o limite de artefato do executor.")
    return candidate


def verify_source(result, artifact):
    if not result.strip():
        raise TransitionError("Revisão SIP aplicada ausente ou publicação SIP em andamento.")
    deployment, revision, profile_sha, artifact_sha, profile_hex = json.loads(result)
    profile = bytes.fromhex(profile_hex)
    if (type(deployment) is not int or deployment < 1 or type(revision) is not int or revision < 1
            or len(profile) > MAX_PROFILE or digest(profile) != profile_sha
            or digest(artifact) != artifact_sha):
        raise TransitionError("Perfil ou artefato ativo diverge dos hashes da revisão aplicada.")
    document = json.loads(profile)
    if not isinstance(document, dict) or not any(
        isinstance(trunk, dict) and trunk.get("direction") == "outbound" and trunk.get("transport", "udp") == "udp"
        for trunk in document.get("trunks", [])
    ):
        raise TransitionError("A revisão ativa precisa conter um trunk UDP de saída.")
    return deployment, revision, profile_sha, artifact_sha, profile


def installed_launcher():
    release = ALPHA_CURRENT.resolve(strict=True)
    if release.parent != ALPHA_RELEASES or not re.fullmatch(r"[0-9a-f]{40}", release.name):
        raise TransitionError("Identidade da versão Alpha instalada inválida.")
    launcher = release / "opensips/opensips-runtime.sh"
    manifest = read_root_file(release / "SHA256SUMS", 2 * 1024 * 1024)
    expected = re.findall(rb"(?m)^([0-9a-f]{64})  opensips/opensips-runtime\.sh$", manifest)
    if expected != [digest(read_root_file(launcher, 512 * 1024)).encode("ascii")]:
        raise TransitionError("Hash do launcher diverge do manifesto da versão instalada.")
    return launcher


@contextmanager
def lock_local_operation():
    fd = os.open(f"{ACTIVE}.deployment-lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    with os.fdopen(fd, "rb") as lock:
        meta = os.fstat(lock.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_uid != 0 or meta.st_nlink != 1 or meta.st_mode & 0o077:
            raise TransitionError("Arquivo de bloqueio local inválido.")
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise TransitionError("Já existe uma alteração local em curso.") from None
        yield


def query_database(statement):
    result = subprocess.run(
        ["/usr/sbin/runuser", "-u", "postgres", "--", "/usr/bin/psql", "-XAtqw", "-h",
         "/var/run/postgresql", "-p", "5432", "-d", "luminor_alpha", "-v", "ON_ERROR_STOP=1"],
        input=statement, text=True, capture_output=True, timeout=7,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=False,
    )
    if result.returncode:
        raise TransitionError("Não foi possível conferir a revisão SIP no PostgreSQL local.")
    return result.stdout


def verify_agent_compiler(profile, artifact):
    compiled = subprocess.run(
        ["/usr/bin/curl", "--fail", "--silent", "--max-time", "10",
         "--unix-socket", "/run/luminor-sbc-agent/control.sock", "--data-binary", "@-",
         "http://localhost/v1/config/compile"],
        input=profile, capture_output=True, timeout=12,
        env={"PATH": "/usr/bin:/bin", "LC_ALL": "C"}, check=False,
    )
    if compiled.returncode or compiled.stdout != artifact:
        raise TransitionError("O compilador instalado não reproduziu a revisão SIP ativa byte a byte.")


SIGNALING_SETTINGS = {
    b"LUMINOR_B2B_NG_CONTEXT_IDENTITY", b"LUMINOR_CDR_JOURNAL", b"LUMINOR_MEDIA_OBSERVATION",
    b"LUMINOR_MODULES_MANIFEST", b"LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL",
    b"LUMINOR_OBSERVABILITY_STORAGE", b"LUMINOR_OBSERVABILITY_WRITER_LOCK",
    b"LUMINOR_PATCHED_MODULE_DIR", b"LUMINOR_ROUTING_ADMISSION", b"LUMINOR_ROUTING_ATTEMPT",
    b"LUMINOR_RTCP_W2_DEFERRED", b"LUMINOR_RTCP_WINDOW", b"LUMINOR_SBC_SIP_METRICS",
    b"LUMINOR_SBC_SIP_METRICS_INTAKE", b"LUMINOR_SIP_INVENTORY",
    b"LUMINOR_SIP_LADDER_BIND_CONTEXT", b"LUMINOR_W2_STANDARD_AFFINITY",
}


def runtime_environment_flags(environ):
    flags = []
    for entry in environ.split(b"\0"):
        name, _, value = entry.partition(b"=")
        if name not in SIGNALING_SETTINGS:
            continue
        if not re.fullmatch(rb"[a-zA-Z0-9_./:+-]*", value):
            raise TransitionError("Valor inválido no ambiente operacional da sinalização.")
        flags.append("--setenv=" + entry.decode("ascii"))
    return flags


def signaling_environment_flags():
    pid = subprocess.check_output(
        ["/usr/bin/systemctl", "show", "-P", "MainPID", "luminor-sbc-signaling.service"],
        timeout=5,
    ).strip()
    if not re.fullmatch(rb"[1-9][0-9]*", pid):
        raise TransitionError("A sinalização precisa estar ativa para conferir seu ambiente.")
    return runtime_environment_flags(Path(f"/proc/{pid.decode('ascii')}/environ").read_bytes())


def installed_native_launcher():
    manifest = subprocess.check_output(
        ["/usr/bin/dpkg-query", "--control-show", "luminor-sbc-config", "md5sums"], timeout=5
    )
    path = re.escape(str(RUNTIME_LAUNCHER).removeprefix("/").encode("ascii"))
    expected = re.findall(rb"(?m)^([a-f0-9]{32})  " + path + rb"$", manifest)
    native = read_root_file(RUNTIME_LAUNCHER, MAX_ARTIFACT)
    if expected != [hashlib.md5(native, usedforsecurity=False).hexdigest().encode("ascii")]:
        raise TransitionError("O launcher de sinalização diverge do pacote Debian instalado.")
    return native


def render_admin_launcher(native, template):
    guard_anchor = b"ladder_collector_can_receive_context() {\n"
    output_anchor = b"    write_artifact | render_ladder_bind_context\n"
    guard = re.search(rb"(?ms)^registrant_force_log=0\n.+?(?=^ladder_collector_can_receive_context\()", template)
    fifo = re.search(rb"(?ms)^    if \(\(registrant_force_log\)\);.+?(?=^    if \(\(sip_inventory\)\);)", template)
    if (not guard or not fifo
            or any(native.count(anchor) != 1 for anchor in (guard_anchor, output_anchor))
            or fifo.group().count(output_anchor) != 1
            or b'--check-registrant-artifact)' not in native):
        raise TransitionError("O launcher Debian não tem o contrato esperado para o controle privado.")
    marker = b"LUMINOR_REGISTRANT_ADMIN"
    if marker in native:
        guard_block, fifo_block = guard.group(), fifo.group()
        if (native.count(guard_block + guard_anchor) == 1 and native.count(fifo_block) == 1
                and native.count(marker) == guard_block.count(marker) + fifo_block.count(marker)):
            return native
        raise TransitionError("O launcher Debian tem uma integração REGISTER divergente.")
    return native.replace(guard_anchor, guard.group() + guard_anchor).replace(output_anchor, fifo.group())


def admin_launcher_contents(launcher):
    return render_admin_launcher(installed_native_launcher(), read_root_file(launcher, MAX_ARTIFACT))


def check_artifact(launcher, mode, artifact, *, admin=False):
    flags = signaling_environment_flags()
    if admin:
        if read_root_file(ADMIN_LAUNCHER, MAX_ARTIFACT) != admin_launcher_contents(launcher):
            raise TransitionError("O wrapper REGISTER diverge do launcher Debian atual.")
        flags.extend(("--setenv=LUMINOR_REGISTRANT_ADMIN=1",
                      f"--property=BindReadOnlyPaths={ADMIN_LAUNCHER}:{RUNTIME_LAUNCHER}"))
    else:
        installed_native_launcher()
    check = subprocess.run(
        ["/usr/bin/systemd-run", "--quiet", "--wait", "--pipe", "--collect",
         "--property=EnvironmentFile=-/etc/luminor/sbc/signaling.env",
         "--property=RuntimeMaxSec=35s", *flags,
         "/usr/bin/bash", str(RUNTIME_LAUNCHER), mode, str(artifact)],
        capture_output=True,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LC_ALL": "C"}, timeout=40, check=False,
    )
    if check.returncode:
        raise TransitionError("O launcher da versão instalada recusou o artefato SIP.")


def prepare():
    if os.geteuid() != 0:
        raise TransitionError("O preflight precisa da conta root local.")
    os.umask(0o077)
    with lock_local_operation():
        for name in ("registrant.enabled", "registrant-bindings.json", "registrant-profile.json"):
            if os.path.lexists(BASE / name):
                raise TransitionError("A seleção de REGISTER já existe ou precisa de recuperação.")
        launcher = installed_launcher()
        artifact = read_root_file(ACTIVE, MAX_ARTIFACT)
        deployment, revision, profile_sha, artifact_sha, profile = verify_source(
            query_database(SOURCE_QUERY), artifact
        )
        verify_agent_compiler(profile, artifact)
        candidate = stage_candidate(artifact)
        with tempfile.TemporaryDirectory(prefix="luminor-registrant-preflight-", dir="/run") as private:
            staged = Path(private) / "opensips.cfg"
            staged.write_bytes(candidate)
            check_artifact(launcher, "--check", ACTIVE)
            check_artifact(launcher, "--check-registrant-artifact", staged)
            if verify_source(query_database(SOURCE_QUERY), read_root_file(ACTIVE, MAX_ARTIFACT)) != (
                deployment, revision, profile_sha, artifact_sha, profile
            ):
                raise TransitionError("O estado ativo mudou durante o preflight.")
    return {
        "active_deployment": deployment,
        "active_revision": revision,
        "profile_sha256": profile_sha,
        "active_artifact_sha256": artifact_sha,
        "candidate_artifact_sha256": digest(candidate),
        "version": launcher.parent.parent.name,
    }


def main():
    try:
        if sys.argv[1:] == ["--check-admin-artifact"] and os.geteuid() == 0:
            check_artifact(installed_launcher(), "--check", ACTIVE, admin=True)
        elif sys.argv[1:] == ["--stage-admin-launcher"] and os.geteuid() == 0:
            sys.stdout.buffer.write(admin_launcher_contents(installed_launcher()))
        elif len(sys.argv) == 1:
            print(json.dumps(prepare(), sort_keys=True))
        else:
            raise TransitionError("Uso inválido de registrant-admin/preflight-existing.py.")
    except TransitionError as error:
        raise SystemExit(str(error)) from None
    except (OSError, subprocess.SubprocessError, TypeError, ValueError):
        raise SystemExit("Não foi possível concluir o preflight do REGISTER.") from None


if __name__ == "__main__":
    main()
