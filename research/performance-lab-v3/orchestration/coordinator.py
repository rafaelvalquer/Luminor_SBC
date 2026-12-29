"""Coordenação local do laboratório. Execute como módulo em Linux."""

import argparse
from datetime import datetime, timezone
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import stat
import subprocess
import sys
import time

from . import resources
from .audit_guard import bind_group, populated
from .queue import Queue, owner_alive


HERE = Path(__file__).resolve().parent
ROLES = HERE / "roles.json"
RESEARCH = HERE.parent / "EXECUTION_STATE.json"
LAB_INPUTS = (
    RESEARCH,
    HERE.parent / "NEXT_ACTION.md",
    HERE.parent / "results" / "CONSOLIDACAO-FINAL.md",
    HERE.parent / "results" / "CAMPANHA-LEGADO.md",
)
ACTIVE = {"PREPARING", "RUNNING", "AUDITING"}
WAITING = {"QUEUED", "BLOCKED"}
VALID_VERDICTS = {"PASS", "FAIL", "INVALID"}


def read_json(path):
    with Path(path).open(encoding="utf-8-sig") as source:
        return json.load(source)


def read_private_json(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, encoding="utf-8-sig") as source:
        mode = os.fstat(source.fileno())
        if not stat.S_ISREG(mode.st_mode) or mode.st_uid != os.geteuid() or mode.st_mode & 0o022:
            raise ValueError("configuração ou manifesto local com proprietário ou permissões incompatíveis")
        return json.load(source)


def digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def inside(base, relative):
    fragment = Path(relative)
    if fragment.is_absolute() or ".." in fragment.parts or fragment == Path("."):
        raise ValueError("use um caminho relativo dentro das evidências")
    path = (base / fragment).resolve(strict=True)
    if not path.is_relative_to(base) or not path.is_file():
        raise ValueError("artefato de evidência ausente ou fora do diretório")
    return path


def reported_verdict(job):
    root = evidence_root(job)
    verdict = read_json(inside(root, job["verdict_file"]))
    if verdict.get("job_id") != job["id"] or verdict.get("status") not in VALID_VERDICTS:
        raise ValueError("veredito de outro trabalho ou sem classificação terminal")
    hashes = verdict.get("sha256")
    if not isinstance(hashes, dict) or not hashes:
        raise ValueError("veredito sem hashes de evidência")
    for path, expected in hashes.items():
        if digest(inside(root, path)) != expected:
            raise ValueError(f"hash divergente: {path}")
    return verdict["status"]


def evidence_root(job):
    root = Path(job["evidence_dir"])
    if root.resolve() != root:
        raise ValueError("diretório de evidências substituído por link")
    return root


def limits_for(settings, topology):
    cores = {
        f"{core['package']}:{core['core']}": core["threads"]
        for core in topology["cores"] if core["eligible"]
    }
    storage = settings.get("storage", {})
    disk = {
        volume: min(shutil.disk_usage(path).free for path in paths)
        for volume, paths in storage.items()
    }
    memory = topology["available_memory_bytes"]
    if topology["memory_limit_bytes"] is not None:
        memory = min(memory, topology["memory_limit_bytes"])
    return {
        settings["machine"]: {
            "cores": cores,
            "memory_bytes": memory,
            "cpu_quota": topology.get("cpu_quota"),
            "disk_free_bytes": disk,
            "legacy_busy": bool(settings.get("native_lock") and not bench_lock_available(settings["native_lock"])),
            "isolations": settings.get("isolations", {}) if topology["physical_verified"] else {},
        }
    }


def bench_lock_available(path):
    with Path(path).open("ab") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
    return True


@contextmanager
def audit_lock(path):
    if not path:
        yield ()
        return
    with Path(path).open("ab") as lock:
        deadline = time.monotonic() + 900
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= deadline:
                    raise ValueError("a bancada nativa permaneceu ocupada antes da auditoria")
                time.sleep(2)
        yield (lock.fileno(),)


def preflight(job, settings, topology):
    if not job.get("argv"):
        raise ValueError("trabalho sem comando local")
    if job["agent"] not in {
        role["id"] for role in read_json(ROLES)["agents"] if job["class"] in role["classes"]
    }:
        raise ValueError("agente sem essa classe no registro do laboratório")
    evidence = Path(job["evidence_dir"])
    root = Path(settings["evidence_root"]).resolve(strict=True)
    if evidence != evidence.resolve() or not evidence.is_relative_to(root) or evidence == root:
        raise ValueError("diretório de evidências fora da raiz qualificada")
    if set(job["cpus"]) != set(resources.reserve_cpus(
        topology, job.get("execution_cpus", job["cpus"]), require_physical=job["class"] == "C"
    )):
        raise ValueError("reserva precisa incluir os irmãos SMT")
    protected = {
        core for section in settings.get("official_cores", {}).values() for core in section
    }
    if job["class"] == "B" and protected.intersection(job["cpu_cores"]):
        raise ValueError("pesquisa offline invade os núcleos reservados ao SBC ou ao SIPp")
    resources.validate_memory(topology, job["memory_bytes"])
    delegated = settings.get("cgroup_parent")
    if not delegated or not Path(delegated, "cgroup.subtree_control").is_file():
        raise ValueError("cgroup v2 delegado indisponível")
    controllers = set(Path(delegated, "cgroup.subtree_control").read_text().split())
    if not {"cpuset", "memory"} <= controllers:
        raise ValueError("o cgroup delegado precisa dos controladores cpuset e memory")
    official = job["class"] in {"A", "C"}
    if official and (not settings.get("official_lab_qualified") or not job.get("verdict_file")):
        raise ValueError("execução oficial exige qualificação e veredito vinculado às evidências")
    if official and job.get("phase", "RUNNING") == "RUNNING" and not job.get("audit_argv"):
        raise ValueError("o benchmark oficial exige comando independente de auditoria")
    if job["class"] == "B" and job["storage"]:
        io_limits = settings.get("offline_io_limits", {})
        if "io" not in controllers or any(not io_limits.get(volume) for volume in job["storage"]):
            raise ValueError("pesquisa offline com disco exige limite de I/O para cada volume")
    return True


def config_group(settings, lease):
    job = lease.job
    group = Path(settings["cgroup_parent"]) / f"luminor-lab-{job['lease_id']}"
    group.mkdir()
    try:
        (group / "cpuset.cpus").write_text(",".join(map(str, job.get("execution_cpus", job["cpus"]))))
        (group / "memory.max").write_text(str(job["memory_bytes"]))
        if job["class"] == "B":
            with_limits = settings.get("offline_io_limits", {})
            for volume in job["storage"]:
                for rule in with_limits[volume]:
                    (group / "io.max").write_text(rule)
        applied = resources.parse_cpu_list((group / "cpuset.cpus.effective").read_text().strip())
        if applied != set(job.get("execution_cpus", job["cpus"])):
            raise ValueError("cpuset delegado reduziu a afinidade solicitada")
    except (OSError, ValueError):
        group.rmdir()
        raise
    return group


def invoke(argv, lease, group, logfile, audit_fds=()):
    wanted = set(lease.job.get("execution_cpus", lease.job["cpus"]))
    cwd = lease.job.get("cwd")
    fds = lease.pass_fds + audit_fds
    if audit_fds:
        options = {"group": str(group), "cpus": sorted(wanted), "cwd": cwd, "fds": fds}
        argv = [sys.executable, "-B", str(HERE / "audit_guard.py"), json.dumps(options), *argv]
        cwd = None
        setup = None
    else:
        setup = lambda: bind_group(group, wanted)

    with logfile.open("ab") as output:
        child = subprocess.Popen(
            argv,
            cwd=cwd,
            stdout=output,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            preexec_fn=setup,
            pass_fds=fds,
        )
        try:
            return child.wait()
        except KeyboardInterrupt:
            os.killpg(child.pid, signal.SIGTERM)
            child.wait()
            raise


def dispatch(lease, settings, logs):
    group = None
    job = lease.job
    log = logs / f"{job['id']}-{job['lease_id']}.log"
    native_lock = settings.get("native_lock")
    try:
        group = config_group(settings, lease)
        lease.attach_cgroup(group)
        phase = job.get("phase", "RUNNING")
        if phase == "AUDITING" and job.get("verdict_file"):
            require_fresh_verdict(job)
        lease.transition(phase)
        needs_lock = phase == "AUDITING" or (job["class"] == "B" and job.get("heavy_io"))
        with audit_lock(native_lock if needs_lock else None) as fds:
            status = invoke(job["argv"], lease, group, log, fds)
        if status == 0 and job.get("audit_argv") and phase == "RUNNING":
            if populated(group):
                raise ValueError("o benchmark ainda tem processos no cgroup")
            if job.get("verdict_file"):
                require_fresh_verdict(job)
            lease.transition("AUDITING")
            with audit_lock(native_lock) as fds:
                status = invoke(job["audit_argv"], lease, group, log, fds)
        if populated(group):
            raise ValueError("processos residuais no cgroup; reserva permanece ocupada")
        if status == 125:
            raise ValueError("o auditor saiu antes dos seus descendentes")
        verdict = reported_verdict(job) if job.get("verdict_file") else ("PASS" if status == 0 else "FAIL")
        if status != 0 and verdict == "PASS":
            raise ValueError("saída do comando contradiz veredito PASS")
        lease.transition(verdict, detail=f"saída {status}; log {log.name}")
    except KeyboardInterrupt:
        lease.transition("CANCELLED", detail="interrupção do operador")
        raise
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        lease.transition("INVALID", detail=str(error))
    finally:
        if group is not None and not populated(group):
            group.rmdir()


def require_fresh_verdict(job):
    path = evidence_root(job) / job["verdict_file"]
    if os.path.lexists(path):
        raise ValueError("o veredito já existia antes do auditor")


def live_usage(job, settings):
    if job["state"] not in ACTIVE or not settings.get("cgroup_parent") or not job.get("lease_id"):
        return None
    group = Path(settings["cgroup_parent"]) / f"luminor-lab-{job['lease_id']}"
    try:
        memory = int((group / "memory.current").read_text())
        cpus = (group / "cpuset.cpus.effective").read_text().strip()
        times = dict(line.split() for line in (group / "cpu.stat").read_text().splitlines())
        active = len((group / "cgroup.procs").read_text().splitlines())
        return {"memory_current_bytes": memory, "cpuset_effective": cpus,
                "cpu_usage_us": int(times["usage_usec"]), "processes": active}
    except (OSError, ValueError, KeyError):
        return None


def status(queue, settings, topology):
    jobs = queue.snapshot()
    local = [job for job in jobs if job["machine"] == settings["machine"] and job["state"] in ACTIVE]
    reserved = {cpu for job in local for cpu in job["cpus"]}
    mem = sum(job["memory_bytes"] for job in local)
    roles = read_json(ROLES)
    observed = []
    now = datetime.now(timezone.utc)
    for job in jobs:
        here = job["machine"] == settings["machine"]
        history = job.get("history", [])
        started = next((step["at"] for step in history if step["state"] in {"RUNNING", "AUDITING"}), None)
        ended = now if job["state"] in ACTIVE else datetime.fromisoformat(job["updated_at"])
        observed.append({
            "id": job["id"], "agent": job["agent"], "machine": job["machine"],
            "class": job["class"], "state": job["state"], "cpus": job["cpus"],
            "owner_live": owner_alive(job["owner"]) if here and job.get("owner") else None,
            "resources_observed": live_usage(job, settings) if here else None,
            "queued_at": job.get("queued_at"), "updated_at": job.get("updated_at"),
            "history": history,
            "execution_seconds": round((ended - datetime.fromisoformat(started)).total_seconds(), 3)
            if started else None,
        })
    roles["agents"] = [
        {**agent, "active_jobs": [job["id"] for job in observed if job["agent"] == agent["id"] and job["state"] in ACTIVE],
         "waiting_jobs": [job["id"] for job in observed if job["agent"] == agent["id"] and job["state"] in WAITING]}
        for agent in roles["agents"]
    ]
    research = read_json(RESEARCH)
    return {
        "updated_at": now.isoformat(), "machine": settings["machine"], **roles,
        "topology": topology, "reserved_cpus": sorted(reserved),
        "available_cpus": sorted(set(topology["allowed_cpus"]) - reserved),
        "reserved_memory_bytes": mem, "available_memory_bytes": topology["available_memory_bytes"],
        "native_lock_busy": None if not settings.get("native_lock") else not bench_lock_available(settings["native_lock"]),
        "jobs": observed,
        "research": {
            key: value["classification"] for key, value in research.items()
            if isinstance(value, dict) and "classification" in value
        },
    }


def markdown(report):
    def count(key):
        return ", ".join(map(str, report[key])) or "nenhuma"

    lock = {True: "ocupada", False: "livre", None: "sem observação"}[report["native_lock_busy"]]
    lines = [
        "# Estado do laboratório Luminor SBC", "",
        f"Atualizado em {report['updated_at']} na máquina `{report['machine']}`.",
        f"Topologia `{report['topology']['source']}`. "
        f"CPUs reservadas pela fila {count('reserved_cpus')}.",
        f"CPUs disponíveis para a fila {count('available_cpus')}.",
        f"O host apresenta {report['available_memory_bytes'] / 2**20:.1f} MiB disponíveis. "
        f"A fila reserva {report['reserved_memory_bytes'] / 2**20:.1f} MiB.",
        f"Trava nativa `{lock}`.",
        "", "## Agentes e trabalhos", "",
        "| Agente | Trabalhos ativos | Trabalhos em espera |", "| --- | --- | --- |",
    ]
    for agent in report["agents"]:
        lines.append(
            f"| {agent['title']} | {', '.join(agent['active_jobs']) or '—'} "
            f"| {', '.join(agent['waiting_jobs']) or '—'} |"
        )
    lines.extend(("", "## Fila persistente", ""))
    if report["jobs"]:
        lines.extend(("| Trabalho | Classe | Estado | Duração |", "| --- | --- | --- | --- |"))
        for job in report["jobs"]:
            duration = "—" if job["execution_seconds"] is None else f"{job['execution_seconds']:.1f} s"
            lines.append(f"| {job['id']} | {job['class']} | {job['state']} | {duration} |")
    else:
        lines.append("A fila ainda não contém trabalhos registrados.")
    lines.extend(("", "## Pontos de retomada da pesquisa", "", "| Rodada | Estado registrado |", "| --- | --- |"))
    for key, label in (
        ("rc1_g729_sustained_10min", "G.729 c1640 · 10 min"),
        ("rc1_g729_c2000_v381", "G.729 c2000 · 5 min"),
        ("rc1_g729_c2400_followup", "G.729 c2400 · 5 min"),
        ("ryzen_pcma_c1248_cdr_priority_retest", "PCMA c1248 · CDR nice 5"),
    ):
        if key in report["research"]:
            lines.append(f"| {label} | `{report['research'][key]}` |")
    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--state-dir", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    show = sub.add_parser("status")
    show.add_argument("--format", choices=("json", "markdown"), default="json")
    sub.add_parser("recover")
    run = sub.add_parser("run-next")
    run.add_argument("--wait", action="store_true")
    submit = sub.add_parser("enqueue")
    submit.add_argument("manifest", type=Path)
    args = parser.parse_args()
    settings = read_private_json(args.config)
    delegated = Path(settings["cgroup_parent"]) if settings.get("cgroup_parent") else None
    context = {str(path.relative_to(HERE.parent)): digest(path) for path in LAB_INPUTS}
    queue = Queue(args.state_dir)
    if args.action == "enqueue":
        result = queue.enqueue(read_private_json(args.manifest))
    elif args.action == "recover":
        result = queue.recover()
    elif args.action == "status":
        result = status(queue, settings, resources.discover(delegated_cgroup=delegated))
        result["lab_input_sha256"] = context
        if args.format == "markdown":
            print(markdown(result), end="")
            return
    else:
        logs = queue.root / "logs"
        logs.mkdir(mode=0o700, exist_ok=True)
        if logs.is_symlink() or logs.stat().st_uid != os.geteuid() or logs.stat().st_mode & 0o022:
            raise ValueError("diretório de logs precisa ser privado")
        while True:
            queue.recover()
            topology = resources.discover(delegated_cgroup=delegated)
            lease = queue.claim_next(limits_for(settings, topology), lambda job: preflight(job, settings, topology))
            if lease is not None:
                with lease:
                    dispatch(lease, settings, logs)
                result = lease.job
                break
            if not args.wait:
                result = None
                break
            time.sleep(2)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
