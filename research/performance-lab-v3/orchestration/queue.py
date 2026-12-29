"""Fila local persistente do laboratório. Não executa comandos nem libera a trava nativa."""

from contextlib import contextmanager
from datetime import datetime, timezone
import fcntl
from hashlib import sha256
import json
from math import isfinite
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from uuid import uuid4


ACTIVE = {"PREPARING", "RUNNING", "AUDITING"}
TERMINAL = {"PASS", "FAIL", "INVALID", "BLOCKED", "CANCELLED"}
TRANSITIONS = {
    "PREPARING": {"RUNNING", "AUDITING", "INVALID", "BLOCKED", "CANCELLED"},
    "RUNNING": {"AUDITING", *TERMINAL},
    "AUDITING": TERMINAL,
}
ID_PATTERN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}")
SPEC_FIELDS = {
    "id", "agent", "machine", "class", "priority", "cpu_cores", "cpus", "memory_bytes",
    "evidence_dir", "network", "storage", "disk_bytes", "heavy_io", "isolation_group",
    "depends_on", "argv", "audit_argv", "verdict_file", "cwd", "phase", "execution_cpus",
}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _identifier(value):
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError(f"identificador inválido: {value!r}")
    return value


def _unique(items, check):
    if not isinstance(items, list):
        raise ValueError("a declaração de recursos deve ser uma lista")
    values = [check(item) for item in items]
    if len(set(values)) != len(values):
        raise ValueError("recurso duplicado na declaração")
    return values


def _nonnegative(value):
    if type(value) is not int or value < 0:
        raise ValueError("o valor deve ser inteiro não negativo")
    return value


def _absolute(value):
    if not isinstance(value, str) or "\0" in value or not Path(value).is_absolute():
        raise ValueError("use caminho absoluto local")
    path = Path(value)
    if path != path.resolve():
        raise ValueError("o caminho deve ser canônico e sem symlinks")
    return str(path)


def _command(argv):
    if (not isinstance(argv, list) or not argv or not argv[0]
            or any(not isinstance(arg, str) or "\0" in arg for arg in argv)):
        raise ValueError("argv deve ser uma lista de argumentos sem NUL")
    if not Path(argv[0]).is_absolute() and ("/" in argv[0] or "\\" in argv[0]):
        raise ValueError("informe executável via PATH ou caminho absoluto")


def _normalize(spec):
    if spec.keys() - SPEC_FIELDS:
        raise ValueError("campos desconhecidos no manifesto")
    job = dict(spec)
    for key in ("id", "agent", "machine"):
        job[key] = _identifier(job[key])
    if job["class"] not in {"A", "B", "C"}:
        raise ValueError("classe de execução inválida")
    phase = job.setdefault("phase", "RUNNING")
    if phase not in {"RUNNING", "AUDITING"}:
        raise ValueError("fase inicial de execução inválida")
    if type(job["priority"]) is not int:
        raise ValueError("a prioridade deve ser inteira")
    for key in ("cpu_cores", "network", "storage"):
        job[key] = _unique(job[key], _identifier)
    job["depends_on"] = _unique(job.get("depends_on", []), _identifier)
    if job["id"] in job["depends_on"]:
        raise ValueError("o job depende de si mesmo")
    job["cpus"] = _unique(job["cpus"], _nonnegative)
    job["execution_cpus"] = _unique(job.get("execution_cpus", job["cpus"]), _nonnegative)
    if not job["execution_cpus"] or not set(job["execution_cpus"]) <= set(job["cpus"]):
        raise ValueError("as CPUs de execução devem pertencer à reserva SMT")
    for key in ("memory_bytes", "disk_bytes"):
        job[key] = _nonnegative(job[key])
    if not job["cpu_cores"] or not job["cpus"] or not job["memory_bytes"]:
        raise ValueError("reserve CPUs físicas, irmãos SMT e memória")
    if type(job["heavy_io"]) is not bool:
        raise ValueError("heavy_io deve ser booleano")
    job["heavy_io"] |= phase == "AUDITING"
    if (job["heavy_io"] or job["disk_bytes"]) and not job["storage"]:
        raise ValueError("informe o volume da reserva de I/O")
    if job["class"] in {"A", "C"} and not (job["network"] and job["storage"] and job["disk_bytes"]):
        raise ValueError("a carga oficial ou independente exige rede, volume e bytes de disco reservados")
    if job["class"] == "C":
        job["isolation_group"] = _identifier(job.get("isolation_group"))
    elif job.get("isolation_group") is not None:
        raise ValueError("o grupo de isolamento é reservado à classe C")
    job["evidence_dir"] = _absolute(job["evidence_dir"])
    if "cwd" in job:
        job["cwd"] = _absolute(job["cwd"])
        if not Path(job["cwd"]).is_dir():
            raise ValueError("diretório de trabalho indisponível")
    for key in ("argv", "audit_argv"):
        if key in job:
            _command(job[key])
    if "verdict_file" in job:
        value = job["verdict_file"]
        if not isinstance(value, str) or not value or "\0" in value or "\\" in value:
            raise ValueError("verdict_file deve ser caminho relativo seguro")
        verdict = Path(value)
        if verdict.is_absolute() or ".." in verdict.parts or not verdict.parts:
            raise ValueError("verdict_file deve estar dentro do diretório de evidências")
        job["verdict_file"] = str(verdict)
    return job


def _boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()


def _process_identity(pid):
    # A coluna comm pode conter espaços e parênteses. As demais vêm depois do último ')'.
    stat = Path(f"/proc/{pid}/stat").read_bytes()
    columns = stat.rsplit(b")", 1)[1].split()
    return columns[0].decode("ascii"), int(columns[19])


def _owner():
    pid = os.getpid()
    return {"pid": pid, "starttime": _process_identity(pid)[1], "boot_id": _boot_id()}


def owner_alive(owner):
    if not owner or owner["boot_id"] != _boot_id():
        return False
    try:
        state, starttime = _process_identity(owner["pid"])
    except (FileNotFoundError, ProcessLookupError):
        return False
    except OSError:
        return True  # Sem prova da saída, preserve a reserva.
    return state not in {"Z", "X"} and starttime == owner["starttime"]


def _cgroup_state(path, expected=None):
    """Lê o estado recursivo do cgroup sem seguir symlinks."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return None
    try:
        info = os.fstat(fd)
        identity = (info.st_dev, info.st_ino)
        if expected is not None and identity != expected:
            raise ValueError("diretório de cgroup substituído")
        try:
            events = os.open("cgroup.events", os.O_RDONLY | os.O_NOFOLLOW, dir_fd=fd)
        except FileNotFoundError:
            # A remoção normal pode acontecer entre a abertura do diretório e a do evento.
            try:
                path.stat(follow_symlinks=False)
            except FileNotFoundError:
                return None
            raise
        with os.fdopen(events, encoding="ascii") as stream:
            lines = [line.split() for line in stream]
        values = [line[1:] for line in lines if line and line[0] == "populated"]
        if values not in ([["0"]], [["1"]]):
            raise ValueError("campo populated ausente ou inválido no cgroup")
        return identity, values == [["1"]]
    finally:
        os.close(fd)


def _occupied(job):
    cgroup = job.get("cgroup")
    if cgroup is None:  # Manifestos anteriores à persistência do cgroup.
        return False
    try:
        if cgroup["boot_id"] != _boot_id():
            return False  # Não atribua um caminho reutilizado a uma execução do boot anterior.
        path = Path(_absolute(cgroup["path"]))
        state = _cgroup_state(path, (cgroup["device"], cgroup["inode"]))
        return state is not None and state[1]
    except (OSError, TypeError, ValueError, KeyError, RuntimeError):
        return True  # Sem evidência de drenagem, preserve a reserva.

def _exclusive_disk(job):
    return job["heavy_io"] or job["class"] in {"A", "C"}


def _resources(job):
    yield ("job", job["id"])
    yield ("evidence", job["evidence_dir"])
    for core in job["cpu_cores"]:
        yield ("core", job["machine"], core)
    for network in job["network"]:
        yield ("network", network)
    if job["class"] == "A":
        yield ("official", job["machine"])
    if _exclusive_disk(job):
        for volume in job["storage"]:
            yield ("storage", volume)


def _conflicts(job, active):
    if set(job["network"]) & set(active["network"]):
        return True
    if (set(job["storage"]) & set(active["storage"])
            and _exclusive_disk(job) and _exclusive_disk(active)):
        return True
    if job["machine"] != active["machine"]:
        return False
    if (set(job["cpu_cores"]) & set(active["cpu_cores"]) or set(job["cpus"]) & set(active["cpus"])):
        return True
    if job["class"] in {"A", "C"} and active["class"] in {"A", "C"}:
        return (job["class"] == "A" or active["class"] == "A"
                or job["isolation_group"] == active["isolation_group"])
    return False


def _unfit(job, inventory, active):
    if inventory is None:
        return "máquina sem inventário qualificado"
    if _exclusive_disk(job) and inventory.get("legacy_busy", False) is not False:
        return "bancada nativa ocupada"
    quota = inventory.get("cpu_quota")
    if quota is not None:
        used = sum(len(other.get("execution_cpus", other["cpus"]))
                   for other in active if other["machine"] == job["machine"])
        if (type(quota) not in (int, float) or not isfinite(quota) or quota <= 0
                or used + len(job.get("execution_cpus", job["cpus"])) > quota):
            return "quota agregada de CPU insuficiente para a reserva"
    cores = inventory["cores"]
    selected = set(job["cpu_cores"])
    if not selected <= cores.keys():
        return "núcleo solicitado fora do inventário habilitado"
    if set(job["cpus"]) != {cpu for core in selected for cpu in cores[core]}:
        return "reserva lógica não corresponde exatamente aos irmãos SMT dos núcleos solicitados"
    if job["class"] == "C":
        partition = inventory.get("isolations", {}).get(job["isolation_group"], {})
        if (partition.get("qualified") is not True
                or not selected <= set(partition.get("cpu_cores", ()))
                or not set(job["network"]) <= set(partition.get("network", ()))
                or not set(job["storage"]) <= set(partition.get("storage", ()))):
            return "partição independente sem qualificação de CPU, rede e disco"
    if job["memory_bytes"] + sum(
        other["memory_bytes"] for other in active if other["machine"] == job["machine"]
    ) > inventory["memory_bytes"]:
        return "memória insuficiente para a reserva"
    if job["disk_bytes"]:
        for volume in job["storage"]:
            reserved = sum(other["disk_bytes"] for other in active if volume in other["storage"])
            if job["disk_bytes"] + reserved > inventory["disk_free_bytes"].get(volume, 0):
                return "espaço insuficiente no volume declarado"
    return None


class Lease:
    """Reserva mantida pelo coordenador. Passe pass_fds ao processo real."""

    def __init__(self, queue, job, fds):
        self.queue = queue
        self.job = job
        self.pass_fds = tuple(fds)

    def fileno(self):
        # A primeira trava corresponde ao job e basta para impedir adoção prematura.
        return self.pass_fds[0]

    def attach_cgroup(self, path):
        if not self.pass_fds or self.job["owner"] != _owner():
            raise RuntimeError("somente o dono da reserva pode associar o cgroup")
        self.job = self.queue._attach_cgroup(self.job, Path(_absolute(os.fspath(path))))

    def transition(self, state, detail=None):
        if not self.pass_fds or self.job["owner"] != _owner():
            raise RuntimeError("somente o dono da reserva pode publicar uma transição")
        self.job = self.queue._transition(self.job, state, detail)
        return self.job

    def close(self):
        for fd in reversed(self.pass_fds):
            os.close(fd)
        self.pass_fds = ()

    def __enter__(self):
        return self

    def __exit__(self, _exc_type, _exc, _trace):
        # Um filho pode continuar com a lease. A recuperação determina se ainda há execução.
        self.close()


def _check_owned(info, path, *, directory=False):
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o022:
        raise ValueError(f"caminho da fila sem propriedade ou permissões privadas: {path}")


def _open_private(path, flags):
    fd = os.open(path, flags | os.O_NOFOLLOW | os.O_CLOEXEC | os.O_NONBLOCK, 0o600)
    try:
        _check_owned(os.fstat(fd), path)
    except BaseException:
        os.close(fd)
        raise
    return fd


def _read_manifest(path):
    with os.fdopen(_open_private(path, os.O_RDONLY), encoding="utf-8") as source:
        return json.load(source)


class Queue:
    """Um diretório privado por coordenador Linux e conjunto de máquinas observadas."""

    def __init__(self, root):
        self.root = Path(root).absolute()
        if self.root.resolve() != self.root:
            raise ValueError("o diretório da fila deve ser canônico e sem symlinks")
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        _check_owned(self.root.lstat(), self.root, directory=True)
        self.manifests = self.root / "manifests"
        self.locks = self.root / "locks"
        for path in (self.manifests, self.locks):
            path.mkdir(mode=0o700, exist_ok=True)
            _check_owned(path.lstat(), path, directory=True)

    @contextmanager
    def _state_lock(self, shared=False):
        for path in (self.root, self.manifests, self.locks):
            _check_owned(path.lstat(), path, directory=True)
        fd = _open_private(self.root / "state.lock", os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_SH if shared else fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def _all(self):
        return [_read_manifest(path) for path in sorted(self.manifests.glob("*.json"))]

    def _write(self, job):
        path = self.manifests / f"{job['id']}.json"
        staged = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.manifests, delete=False) as out:
                staged = Path(out.name)
                json.dump(job, out, sort_keys=True, indent=2, ensure_ascii=False)
                out.write("\n")
                out.flush()
                os.fsync(out.fileno())
            os.replace(staged, path)
            directory = os.open(self.manifests, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if staged is not None:
                staged.unlink(missing_ok=True)

    def _update(self, job, state, detail=None, **updates):
        job.update(state=state, updated_at=_now(), **updates)
        item = {"at": job["updated_at"], "state": state}
        if detail is not None:
            item["detail"] = detail
        job.setdefault("history", []).append(item)
        self._write(job)
        return job

    def _lock_resource(self, resource):
        name = sha256(json.dumps(resource, separators=(",", ":")).encode()).hexdigest()
        fd = _open_private(self.locks / f"{name}.lock", os.O_RDWR | os.O_CREAT)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        except BaseException:
            os.close(fd)
            raise
        return fd

    def _hold(self, job):
        fds = []
        success = False
        try:
            for resource in _resources(job):
                fd = self._lock_resource(resource)
                if fd is None:
                    return None
                fds.append(fd)
            success = True
            return fds
        finally:
            if not success:
                for fd in reversed(fds):
                    os.close(fd)

    def enqueue(self, spec):
        job = _normalize(spec)
        evidence = Path(job["evidence_dir"])
        with self._state_lock():
            jobs = self._all()
            if job["id"] in {other["id"] for other in jobs}:
                raise ValueError("identificador de execução já usado")
            if not set(job["depends_on"]) <= {other["id"] for other in jobs}:
                raise ValueError("dependência deve corresponder a uma execução já registrada")
            for other in jobs:
                reserved = Path(other["evidence_dir"])
                if evidence == reserved or evidence in reserved.parents or reserved in evidence.parents:
                    raise ValueError("diretório de evidências já reservado ou ancestral de evidência existente")
            if evidence.exists() or not evidence.parent.is_dir():
                raise ValueError("o diretório de evidências deve ser novo e ter um ancestral existente")
            job.update(queued_at=_now(), queue_sequence=len(jobs) + 1, owner=None, lease_id=None, preflight="PENDING")
            return self._update(job, "QUEUED")

    def snapshot(self):
        with self._state_lock(shared=True):
            return self._all()

    def recover(self):
        recovered = []
        with self._state_lock():
            for job in self._all():
                if job["state"] not in ACTIVE or owner_alive(job["owner"]) or _occupied(job):
                    continue
                fd = self._lock_resource(("job", job["id"]))
                if fd is None:
                    continue  # Um filho ainda mantém a reserva herdada.
                try:
                    recovered.append(self._update(job, "INVALID", "dono encerrado; revisão de evidências necessária"))
                finally:
                    os.close(fd)
        return recovered

    def claim_next(self, limits, preflight):
        if not callable(preflight):
            raise ValueError("preflight obrigatório")
        with self._state_lock():
            jobs = self._all()
            states = {job["id"]: job["state"] for job in jobs}
            active = [job for job in jobs if job["state"] in ACTIVE]
            for job in jobs:
                if job["state"] in TERMINAL and job["lease_id"]:
                    if _occupied(job):
                        active.append(job)
                        continue
                    fd = self._lock_resource(("job", job["id"]))
                    if fd is None:
                        active.append(job)  # Um filho ainda mantém recursos.
                    else:
                        os.close(fd)
            candidates = sorted((job for job in jobs if job["state"] == "QUEUED"),
                                key=lambda job: (-job["priority"], job["queue_sequence"]))
            lease = None
            for job in candidates:
                dependencies = [states[dep] for dep in job["depends_on"]]
                if any(state != "PASS" and state in TERMINAL for state in dependencies):
                    self._update(job, "BLOCKED", "dependência terminal sem aprovação", preflight="FAIL")
                    continue
                if (any(state != "PASS" for state in dependencies)
                        or set(job["depends_on"]) & {other["id"] for other in active}
                        or any(_conflicts(job, other) for other in active)):
                    continue
                if _unfit(job, limits.get(job["machine"]), active) is not None:
                    continue
                fds = self._hold(job)
                if fds is None:
                    continue
                try:
                    job = self._update(job, "PREPARING", owner=_owner(), lease_id=uuid4().hex)
                except BaseException:
                    for fd in reversed(fds):
                        os.close(fd)
                    raise
                lease = Lease(self, job, fds)
                break
        if lease is None:
            return None
        try:
            evidence = Path(lease.job["evidence_dir"])
            # Não entregar ao executor um diretório criado depois do enqueue.
            if evidence.resolve() != evidence or evidence.exists() or not evidence.parent.is_dir():
                lease.job = self._transition(lease.job, "BLOCKED", "diretório de evidências indisponível", preflight="FAIL")
                lease.close()
                return None
            try:
                approved = preflight(json.loads(json.dumps(lease.job))) is True
            except Exception as error:
                lease.job = self._transition(
                    lease.job, "BLOCKED", f"preflight falhou ({type(error).__name__})", preflight="FAIL"
                )
                raise
            if not approved:
                lease.job = self._transition(lease.job, "BLOCKED", "preflight recusado", preflight="FAIL")
                lease.close()
                return None
            lease.job = self._transition(lease.job, "PREPARING", "preflight aprovado", preflight="PASS")
            return lease
        except BaseException:
            lease.close()
            raise

    def _leased_job(self, previous):
        path = self.manifests / f"{previous['id']}.json"
        current = _read_manifest(path)
        if (not current["lease_id"] or current["lease_id"] != previous["lease_id"]
                or current["state"] != previous["state"] or current["owner"] != _owner()):
            raise RuntimeError("a reserva não corresponde ao manifesto persistido")
        return current

    def _attach_cgroup(self, previous, path):
        with self._state_lock():
            current = self._leased_job(previous)
            if current["state"] != "PREPARING" or current["preflight"] != "PASS" or current.get("cgroup"):
                raise ValueError("associe o cgroup uma vez, após o preflight e antes da execução")
            state = _cgroup_state(path)
            if state is None or state[1]:
                raise ValueError("o cgroup precisa existir e estar vazio antes da execução")
            device, inode = state[0]
            identity = {"path": str(path), "boot_id": current["owner"]["boot_id"],
                        "device": device, "inode": inode}
            return self._update(current, "PREPARING", "cgroup associado à reserva", cgroup=identity)

    def _transition(self, previous, state, detail=None, *, preflight=None):
        with self._state_lock():
            current = self._leased_job(previous)
            if state == "PREPARING" and current["state"] == "PREPARING" and preflight == "PASS":
                return self._update(current, state, detail, preflight=preflight)
            if state not in TRANSITIONS.get(current["state"], ()):
                raise ValueError(f"transição de estado inválida: {current['state']} → {state}")
            if state == "PASS" and current["class"] in {"A", "C"} and current["state"] != "AUDITING":
                raise ValueError("a execução oficial exige auditoria antes da aprovação")
            if state in {"RUNNING", "AUDITING"} and current["preflight"] != "PASS":
                raise ValueError("a execução exige preflight aprovado")
            if current["state"] == "PREPARING" and state in {"RUNNING", "AUDITING"} and state != current["phase"]:
                raise ValueError("a primeira fase deve corresponder ao manifesto")
            return self._update(current, state, detail, **({"preflight": preflight} if preflight else {}))
