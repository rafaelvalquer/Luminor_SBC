"""Systemd backend for the disposable RC.1 G.729 VM."""
import argparse
from dataclasses import asdict
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import time
import uuid

REPO = Path(__file__).resolve().parents[3]
NATIVE_LAB = False
sys.path.insert(0, str(REPO / "benchmarks/capacity-cps10/generator"))

from capacity_config import capacity_layout, socket_inode
import ng
from rc1_admission import CFGUTILS, VARIABLE, change_switch, read_switch
from rc1_drain import ActiveDialogs, drain_snapshot, require_drained
from rc1_revision import verify_effective_config
from rc1_transition import REVISION, Transition, sync_directory
from system_sampler import process_start_ticks


STATE = Path("/var/lib/luminor-rc1-lab")
MANAGED = STATE / "managed-by-postgres"
WORKER_LOCK = STATE / "config-deploy.lock"
WORKER_FD = 3
RUNTIME = Path("/opt/luminor-rc1/runtime")
SIP_UNIT = "luminor-rc1-lab-sip.service"
MEDIA_UNITS = {n: f"luminor-rc1-lab-media@{n}.service" for n in range(50, 54)}
MI = Path("/run/luminor-rc1-lab-sip/server.sock")
MI_MODULE = RUNTIME / "mi_datagram.so"
SIP_UID = 65532
EPHEMERAL_PORTS = Path("/proc/sys/net/ipv4/ip_local_port_range")
LEGACY_POOL_END = 31503
EXPAND_G729 = Path("/opt/luminor-rc1/rc1-c1640")
CDR_SPOOL = Path("/opt/luminor-rc1/bin/cdr-spool")
CDR_UNIT = "luminor-rc1-lab-cdr.service"
CDR_EVI = Path("/run/luminor-rc1-cdr-evi/events.sock")
CDR_JOURNAL = Path("/proof/cdr/calls.log")
CDR_NODE = "rc1-systemd-lab"
CDR_ARGS = [str(CDR_SPOOL), "--node", CDR_NODE, "--state-dir", "/var/lib/luminor-rc1-lab-cdr",
            "--admission-socket", "/run/luminor-rc1-cdr-admission/spool.sock",
            "--evi-socket", str(CDR_EVI), "--evi-journal", str(CDR_JOURNAL),
            "--evi-uid", str(SIP_UID), "--evi-gid", str(SIP_UID)]


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def command(*args, timeout=30):
    return subprocess.check_output(args, text=True, timeout=timeout).strip()


def systemctl(*args):
    return command("systemctl", *args)


def wait_runtime(probe, timeout=12):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return probe()
        except (OSError, RuntimeError, subprocess.CalledProcessError):
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.15)


def require_worker_lock():
    held = os.fstat(WORKER_FD)
    expected = WORKER_LOCK.stat()
    if (held.st_dev, held.st_ino) != (expected.st_dev, expected.st_ino) or expected.st_uid != 0:
        raise RuntimeError("o controlador RC.1 exige a trava do executor PostgreSQL")
    fcntl.flock(WORKER_FD, fcntl.LOCK_EX | fcntl.LOCK_NB)


def guest_guard():
    if NATIVE_LAB:
        from rc1_native_admission import validate_execution
        validate_execution(inspect_init=os.geteuid() == 0)
        return
    if ("luminor.rc1_fixture=1" not in Path("/proc/cmdline").read_text().split()
            or Path("/proc/1/comm").read_text().strip() != "systemd"):
        raise RuntimeError("operação permitida somente no Debian descartável da RC.1")
    interfaces = json.loads(command("ip", "-j", "link", "show"))
    if [link["ifname"] for link in interfaces] != ["lo"]:
        raise RuntimeError("a VM RC.1 deve usar somente loopback")


def fixture_cpus():
    if NATIVE_LAB:
        from rc1_native_admission import read_context
        _, cpus = read_context()
        if len(cpus) != 4:
            raise ValueError("o perfil nativo RC.1 exige quatro CPUs do SBC")
        return sorted(cpus)
    return [0, 1, 2, 3]


def unit_status(unit):
    properties = "ActiveState,MainPID,InvocationID,Job"
    values = dict(line.split("=", 1) for line in systemctl("show", f"--property={properties}", unit).splitlines())
    job = values.get("Job", "")
    return values["ActiveState"], int(values["MainPID"]), values["InvocationID"], "" if job == "0" else job


def process_identity(unit, argv, *, port=None, cpus=None):
    state, pid, invocation, job = unit_status(unit)
    if state != "active" or not pid or not invocation or job:
        raise RuntimeError(f"unidade {unit} sem invocação ativa estável")
    start = process_start_ticks(pid)
    process = Path("/proc") / str(pid)
    actual = process.joinpath("cmdline").read_bytes().rstrip(b"\0").decode().split("\0")
    # O symlink do procfs pode exibir a raiz externa de outro mount namespace.
    # Compare o arquivo aberto pelo kernel, não a grafia dos caminhos.
    if (start is None or not process.joinpath("exe").samefile(argv[0])
            or actual != argv or cpus is not None and os.sched_getaffinity(pid) != set(cpus)):
        raise RuntimeError(f"executável, argumentos ou afinidade divergentes em {unit}")
    proof = {"pid": pid, "invocation": invocation, "start_ticks": start}
    if port is not None:
        proof["socket_inode"] = socket_inode(pid, port)
    return proof


def sip_argv(base, rows):
    shm_mib = "2048" if expanded_profile(rows) else "128"
    return [str(RUNTIME / "bin/opensips"), "-m", shm_mib, "-F", "-P", str(MI.with_name("opensips.pid")),
            "-f", str(base / "opensips.cfg")]


def media_argv(row, rows):
    args = [str(RUNTIME / "bin/rtpengine"), "--config-file=none", "--foreground", "--log-stderr",
            "--delete-delay=0", "--table=-1", "--interface=192.168.56.20",
            f'--listen-ng=127.0.0.1:{row["ng_port"]}', f'--num-threads={len(row["cpus"])}',
            f'--port-min={row["port_min"]}', f'--port-max={row["port_max"]}']
    if expanded_profile(rows):
        # Match the native c1640/600 s call lifetime and drain window.
        args.extend(["--offer-timeout=60", "--silent-timeout=1113", "--timeout=1173"])
    return args


def ephemeral_ports():
    return [int(value) for value in EPHEMERAL_PORTS.read_text().split()]


def media_port_overlap(rows, port_range):
    if (not isinstance(port_range, list) or len(port_range) != 2
            or any(type(port) is not int for port in port_range)
            or not 1 <= port_range[0] <= port_range[1] <= 65535):
        raise ValueError("faixa efêmera IPv4 inválida")
    low, high = port_range
    return [[row["port_min"], row["port_max"]] for row in rows
            if low <= row["port_max"] and high >= row["port_min"]]


def assert_start_ports(rows):
    if media_port_overlap(rows, ephemeral_ports()):
        raise RuntimeError("pools RTP da geração colidem com a faixa efêmera IPv4")


def evi_listener_inode(pid):
    process = Path("/proc") / str(pid)
    inodes = {fields[6] for line in (process / "net/unix").read_text().splitlines()[1:]
              if len(fields := line.split(maxsplit=7)) == 8 and fields[4] == "0002" and fields[7] == str(CDR_EVI)}
    if len(inodes) != 1:
        raise RuntimeError("socket EVI não tem um listener datagrama exclusivo")
    inode, = inodes
    for fd in (process / "fd").iterdir():
        try:
            if fd.readlink() == Path(f"socket:[{inode}]"):
                return inode
        except FileNotFoundError:
            continue
    raise RuntimeError("socket EVI não pertence ao processo do spool")


def cdr_spool_priority():
    cpus = fixture_cpus()
    identity = process_identity(CDR_UNIT, CDR_ARGS, cpus=cpus)
    proc = Path("/proc") / str(identity["pid"])
    evi = CDR_EVI.stat()
    if (not stat.S_ISSOCK(evi.st_mode) or (evi.st_uid, evi.st_gid) != (65530, SIP_UID)
            or stat.S_IMODE(evi.st_mode) != 0o660):
        raise RuntimeError("socket EVI fora dos limites da fixture RC.1")
    listener = evi_listener_inode(identity["pid"])
    priorities = []
    for task in (proc / "task").iterdir():
        try:
            priorities.append(os.getpriority(os.PRIO_PROCESS, int(task.name)))
        except ProcessLookupError:
            continue
    binary_sha = digest(proc / "exe")
    if (set(priorities) != {5} or process_identity(CDR_UNIT, CDR_ARGS, cpus=cpus) != identity
            or CDR_EVI.stat().st_ino != evi.st_ino or evi_listener_inode(identity["pid"]) != listener):
        raise RuntimeError("prioridade ou geração do spool CDR mudou")
    return {"identity": {**identity, "evi_inode": evi.st_ino, "listener_inode": listener, "sha256": binary_sha},
            "nice": 5, "threads": len(priorities)}


def validate_media_rows(media):
    rows = media["daemons"]
    if "capacity_calls" in media:
        if (type(media["capacity_calls"]) is not int or media["capacity_calls"] != 1640
                or type(media["cdr_nice"]) is not int or media["cdr_nice"] != 5):
            raise ValueError("perfil RC.1 expandido exige c1640 e spool em nice 5")
        plan = capacity_layout(fixture_cpus(), 4, 1640, shards=4, rc1_ports=True)
        expected = [asdict(row) for row in plan.daemons]
        if (json.dumps(rows, sort_keys=True) != json.dumps(expected, sort_keys=True)
                or json.dumps(media["trunk_sets"], sort_keys=True) != json.dumps(plan.trunk_sets, sort_keys=True)):
            raise ValueError("o plano RC.1 expandido diverge dos quatro pools selados")
        return rows
    if len(rows) not in (1, 4) or [row["set_id"] for row in rows] != list(range(50, 50 + len(rows))):
        raise ValueError("conjunto RTPengine inválido")
    cpus = [cpu for row in rows for cpu in row["cpus"]]
    if sorted(cpus) != fixture_cpus() or any(len(row["cpus"]) != 4 // len(rows) for row in rows):
        raise ValueError("orçamento de CPU inválido para a VM RC.1")
    last = 23999
    for row in rows:
        first, end = row["port_min"], row["port_max"]
        if (row["ng_port"] != row["set_id"] + 22200
                or not 24000 <= first < end <= LEGACY_POOL_END or first <= last
                or first % 2 != 0 or end % 2 != 1):
            raise ValueError("pool ou socket NG inválido")
        last = end
    return rows


def expanded_profile(rows):
    # Only the exact, opt-in c1640 layout can pass validate() above the legacy ceiling.
    return any(row["port_max"] > LEGACY_POOL_END for row in rows)


def startup_spool(base, rows):
    if not expanded_profile(rows):
        return None
    receipt = json.loads((base / "generation.json").read_bytes())
    identity = cdr_spool_priority()["identity"]
    if identity["sha256"] != receipt["cdr-spool"]:
        raise RuntimeError("spool CDR executado difere do binário selado")
    return identity


class SystemdLab:
    def __init__(self, sealed_hashes=None, worker_fd=None):
        self.quiescent = None
        self.sealed_hashes = sealed_hashes
        self.worker_fd = worker_fd
        self.closed_spool = None

    def selected(self):
        target = (STATE / "current").readlink()
        if target.parent != Path("generations") or not REVISION.fullmatch(target.name):
            raise ValueError("ponteiro RC.1 inválido")
        return target.name

    def validate(self, revision):
        if not REVISION.fullmatch(revision):
            raise ValueError("geração RC.1 inválida")
        directory = STATE / "generations" / revision
        receipt = directory / "generation.json"
        if digest(receipt) != revision:
            raise ValueError("descritor da geração RC.1 não confere com seu identificador")
        inputs = json.loads(receipt.read_bytes())
        paths = {name: directory / name for name in ("opensips.cfg", "opensips.rc1.cfg", "rc1-revision.json")}
        if any(digest(p) != inputs.get(k) for k, p in paths.items()):
            raise ValueError("arquivos da geração RC.1 não conferem com seu descritor")
        spec = json.loads(paths["rc1-revision.json"].read_bytes())
        expected_inputs = {*paths, "mi_datagram.so"}
        if "capacity_calls" in spec["media"]:
            if not EXPAND_G729.is_file() or EXPAND_G729.is_symlink():
                raise ValueError("perfil RC.1 expandido exige o opt-in da fixture")
            expected_inputs.add("cdr-spool")
            spool_sha256 = inputs.get("cdr-spool")
            if not isinstance(spool_sha256, str) or not REVISION.fullmatch(spool_sha256):
                raise ValueError("hash do spool CDR ausente no descritor expandido")
        if set(inputs) != expected_inputs:
            raise ValueError("arquivos da geração RC.1 não conferem com seu descritor")
        if self.sealed_hashes is not None and self.sealed_hashes.get(revision) != inputs["opensips.rc1.cfg"]:
            raise ValueError("selo OpenSIPS da geração diverge da autorização PostgreSQL")
        if (spec["opensips_sha256"] != inputs["opensips.rc1.cfg"] or spec["media"]["codec"] != "G729"
                or spec["admission"]["initial_state"] != "closed"
                or spec["admission"]["cfgutils_sha256"] != digest(Path(CFGUTILS))
                or spec["media"]["ng_address"] != "127.0.0.1" or spec["media"]["kernel_table"] != -1
                or digest(MI_MODULE) != inputs["mi_datagram.so"]):
            raise ValueError("configuração ou módulos não correspondem à geração RC.1")
        for name in ("opensips", "rtpengine"):
            if digest(RUNTIME / "bin" / name) != spec["inputs_sha256"][name]:
                raise ValueError(f"executável {name} não corresponde à geração")
        effective = paths["opensips.cfg"].read_bytes()
        verify_effective_config(paths["opensips.rc1.cfg"].read_bytes(), effective)
        mi_config = (f'loadmodule "{MI_MODULE}"\n'
                     f'modparam("mi_datagram", "socket_name", "{MI}")\n'
                     'modparam("mi_datagram", "unix_socket_mode", 0600)\n').encode()
        if effective.count(mi_config) != 1:
            raise ValueError("MI privado ausente na configuração efetiva")
        if "cdr-spool" in inputs:
            cdr_lines = (f'subscribe_event("E_LUMINOR_P7_CDR", "unix:{CDR_EVI}");',
                         f'subscribe_event("E_LUMINOR_CDR_JOURNAL", "flatstore:{CDR_JOURNAL}");',
                         f'$avp(cdr_value) = "{CDR_NODE}";')
            notifications = (b'subscribe_event("E_LUMINOR_P7_CDR",', b'subscribe_event("E_LUMINOR_CDR_JOURNAL",')
            if (any(effective.count(line.encode()) != 1 for line in cdr_lines)
                    or any(effective.count(token) != 1 for token in notifications)):
                raise ValueError("publicação CDR do perfil expandido difere do spool selado")
        return directory, validate_media_rows(spec["media"])

    def select(self, revision):
        self.validate(revision)
        self.assert_stopped()
        staged = STATE / f".current-{uuid.uuid4().hex}"
        staged.symlink_to(Path("generations") / revision)
        try:
            staged.replace(STATE / "current")
            sync_directory(STATE)
        finally:
            staged.unlink(missing_ok=True)
        return {"selected": self.selected()}

    @staticmethod
    def assert_unit_stopped(unit, port):
        state, pid, _, job = unit_status(unit)
        if state not in ("inactive", "failed") or pid or job or command("ss", "-H", "-lun", f"sport = :{port}"):
            raise RuntimeError(f"unidade {unit} ainda possui processo, job ou socket")

    def assert_stopped(self):
        self.assert_unit_stopped(SIP_UNIT, 5060)
        for number, unit in MEDIA_UNITS.items():
            self.assert_unit_stopped(unit, number + 22200)

    def assert_other_media_stopped(self, rows):
        for number in MEDIA_UNITS.keys() - {row["set_id"] for row in rows}:
            self.assert_unit_stopped(MEDIA_UNITS[number], number + 22200)

    def media_ready(self, rows):
        self.assert_other_media_stopped(rows)
        identity = {}
        for row in rows:
            port = row["ng_port"]
            identity[str(port)] = process_identity(MEDIA_UNITS[row["set_id"]], media_argv(row, rows),
                                                   port=port, cpus=row["cpus"])
            if not ng.ping(port=port, timeout=0.4):
                raise RuntimeError(f"NG {port} não respondeu")
        return identity

    def ready(self, base, rows):
        return {"sip": process_identity(SIP_UNIT, sip_argv(base, rows)), "media": self.media_ready(rows)}

    def startup_ready(self, base, rows):
        identity = self.ready(base, rows)
        spool = startup_spool(base, rows)
        if spool is not None:
            identity["cdr_spool"] = spool
        return identity

    def mi(self, action, ports=()):
        inherited = (self.worker_fd,) if self.worker_fd is not None else ()
        result = subprocess.check_output(
            ["setpriv", f"--reuid={SIP_UID}", f"--regid={SIP_UID}", "--clear-groups", "--",
             sys.executable, "-B", str(Path(__file__).resolve()), "mi", action, *map(str, ports)],
            timeout=8, text=True, pass_fds=inherited
        )
        return json.loads(result)

    def open_identity(self, revision, base, rows):
        identity = self.ready(base, rows)
        if self.selected() != revision or self.mi("read") != 1 or self.ready(base, rows) != identity:
            raise RuntimeError("geração anterior ou admissão mudou durante a checagem")
        return identity

    def preflight(self, previous, target):
        _, target_rows = self.validate(target)
        port_range = ephemeral_ports()
        conflicts = media_port_overlap(target_rows, port_range)
        if not conflicts:
            return None
        previous_base, previous_rows = self.validate(previous)
        identity = self.open_identity(previous, previous_base, previous_rows)
        return {"reason": "rtp_ephemeral_overlap", "ephemeral_ports": port_range,
                "conflicts": conflicts, "identity": identity}

    def start_closed(self, revision):
        base, rows = self.validate(revision)
        assert_start_ports(rows)
        self.closed_spool = startup_spool(base, rows)
        systemctl("start", *(MEDIA_UNITS[row["set_id"]] for row in rows))
        media = wait_runtime(lambda: self.media_ready(rows))
        systemctl("start", SIP_UNIT)
        deadline = time.monotonic() + 10
        while not MI.is_socket():
            if time.monotonic() >= deadline:
                raise RuntimeError("OpenSIPS não disponibilizou o MI")
            time.sleep(0.1)
        identity = self.startup_ready(base, rows)
        if (identity["media"] != media or identity.get("cdr_spool") != self.closed_spool
                or self.mi("read") != 0 or self.startup_ready(base, rows) != identity):
            raise RuntimeError("a geração RC.1 não iniciou fechada com o spool esperado")
        return identity

    def open(self, revision):
        base, rows = self.validate(revision)
        identity = self.startup_ready(base, rows)
        if self.selected() != revision or self.mi("read") != 0 or identity.get("cdr_spool") != self.closed_spool:
            raise RuntimeError("abertura exige a geração selecionada, fechada e com o spool esperado")
        assert_start_ports(rows)
        if self.mi("open") != 1 or self.startup_ready(base, rows) != identity:
            raise RuntimeError("não foi possível comprovar abertura na mesma geração")
        return {"admission": "open", "identity": identity}

    def stopped_sip_proof(self, rows):
        self.assert_unit_stopped(SIP_UNIT, 5060)
        self.assert_other_media_stopped(rows)
        identity = {}
        for row in rows:
            port = row["ng_port"]
            unit = MEDIA_UNITS[row["set_id"]]
            state, _, _, job = unit_status(unit)
            if state == "active" and not job:
                identity[str(port)] = process_identity(unit, media_argv(row, rows), port=port, cpus=row["cpus"])
                counters = ng.statistics(port=port).get("currentstatistics", {})
                if counters.get("sessionstotal") != 0 or ng.list_calls(port=port, limit=1)["count"]:
                    raise RuntimeError(f"NG {port} contém sessão sem sinalização")
            else:
                self.assert_unit_stopped(unit, port)
        return {"sip_stopped": True, "media": identity}

    def quiesce(self, revision):
        base, rows = self.validate(revision)
        state, pid, _, job = unit_status(SIP_UNIT)
        if state in ("inactive", "failed") and not pid and not job:
            self.quiescent = wait_runtime(lambda: self.stopped_sip_proof(rows))
            return self.quiescent
        identity = self.ready(base, rows)
        if self.mi("close") != 0:
            raise RuntimeError("o MI não confirmou fechamento")
        deadline = time.monotonic() + 45
        first_busy = None
        while True:
            snapshot = self.mi("drain", (row["ng_port"] for row in rows))
            try:
                require_drained(snapshot)
                break
            except ActiveDialogs:
                if first_busy is None:
                    first_busy = snapshot
                    print("RC.1 aguarda drenagem de sessões ou transações", file=sys.stderr, flush=True)
                if time.monotonic() >= deadline:
                    raise
                time.sleep(0.25)
        if self.mi("read") != 0 or self.ready(base, rows) != identity:
            raise RuntimeError("a geração mudou enquanto drenava")
        self.quiescent = identity
        proof = {"identity": identity, "drain": snapshot}
        if first_busy is not None:
            proof["first_busy"] = first_busy
        return proof

    def stop(self, revision):
        base, rows = self.validate(revision)
        if self.quiescent is None:
            raise RuntimeError("nenhuma prova de drenagem para autorizar a parada")
        if self.quiescent.get("sip_stopped"):
            if self.stopped_sip_proof(rows) != self.quiescent:
                raise RuntimeError("invocação de mídia mudou durante a compensação")
        else:
            require_drained(self.mi("drain", (row["ng_port"] for row in rows)))
            if self.ready(base, rows) != self.quiescent or self.mi("read") != 0:
                raise RuntimeError("invocação mudou depois da drenagem")
        self.stop_live((SIP_UNIT,))
        self.stop_live(MEDIA_UNITS.values())
        self.assert_stopped()
        return {"listeners_released": True}

    @staticmethod
    def stop_live(units):
        live = []
        for unit in units:
            state, pid, _, job = unit_status(unit)
            if state not in ("inactive", "failed") or pid or job:
                live.append(unit)
        if live:
            systemctl("stop", *live)

    def verify_terminal(self, journal, previous, target):
        if (journal["previous"], journal["target"]) != (previous, target):
            raise RuntimeError("o recibo local diverge das gerações autorizadas")
        old_base, old_rows = self.validate(previous)
        new_base, new_rows = self.validate(target)
        if journal["status"] == "rejected":
            preflight = journal.get("preflight", {})
            conflicts = media_port_overlap(new_rows, preflight.get("ephemeral_ports"))
            if (journal["events"] or preflight.get("reason") != "rtp_ephemeral_overlap"
                    or not conflicts or conflicts != preflight.get("conflicts")
                    or self.open_identity(previous, old_base, old_rows) != preflight.get("identity")):
                raise RuntimeError("recibo de recusa RC.1 não confirma a geração anterior intacta")
            return
        if journal["status"] == "applied":
            generation, base, rows = target, new_base, new_rows
        elif journal["status"] == "restored":
            generation, base, rows = previous, old_base, old_rows
        else:
            raise RuntimeError("o recibo local não é terminal")
        last = journal["events"][-1]
        proof = last.get("proof", {})
        if (last["effect"] != "open" or not last["confirmed"] or last["generation"] != generation
                or proof.get("admission") != "open" or self.selected() != generation):
            raise RuntimeError("a geração efetiva diverge do recibo terminal")
        identity = self.ready(base, rows)
        open_identity = proof.get("identity", {}).copy()
        historical_spool = open_identity.pop("cdr_spool", None)
        live_spool = startup_spool(base, rows)
        if live_spool is not None:
            started = next((event for event in reversed(journal["events"][:-1])
                            if event["effect"] == "start_closed" and event["generation"] == generation), {})
            if (not started.get("confirmed") or not historical_spool
                    or started["proof"].get("cdr_spool") != historical_spool
                    or historical_spool["sha256"] != live_spool["sha256"]):
                raise RuntimeError("o recibo não vincula o spool selado à partida e à abertura")
        elif historical_spool is not None:
            raise RuntimeError("o recibo incluiu spool fora do perfil expandido")
        if identity != open_identity or self.mi("read") != 1 or self.ready(base, rows) != identity:
            raise RuntimeError("as invocações ativas ou a admissão divergem do recibo")


def launch(backend, role, set_id):
    base, rows = backend.validate(backend.selected())
    if role == "sip":
        args = sip_argv(base, rows)
    else:
        row, = (r for r in rows if r["set_id"] == set_id)
        assert_start_ports(rows)
        os.sched_setaffinity(0, row["cpus"])
        args = media_argv(row, rows)
    os.execv(args[0], args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    recover = sub.add_parser("recover")
    recover.add_argument("--deployment-id", type=int)
    receipt = sub.add_parser("receipt")
    receipt.add_argument("deployment_id", type=int)
    switch = sub.add_parser("switch")
    switch.add_argument("revision")
    switch.add_argument("--deployment-id", type=int)
    switch.add_argument("--expected-generation")
    authorized = ("authorize-transition", "recover-authorized", "verify-receipt")
    for name in authorized:
        bound = sub.add_parser(name)
        bound.add_argument("deployment_id", type=int)
        bound.add_argument("previous")
        bound.add_argument("target")
        bound.add_argument("previous_sealed")
        bound.add_argument("target_sealed")
    launcher = sub.add_parser("launch")
    launcher.add_argument("role", choices=("sip", "media"))
    launcher.add_argument("set_id", nargs="?", type=int, choices=MEDIA_UNITS)
    mi = sub.add_parser("mi")
    mi.add_argument("action", choices=("open", "close", "read", "drain"))
    mi.add_argument("ports", nargs="*", type=int)
    args = parser.parse_args()
    guest_guard()
    if args.command == "mi":
        if args.action == "drain":
            print(json.dumps(drain_snapshot(MI, args.ports)))
        else:
            if args.action != "read":
                if MANAGED.exists():
                    require_worker_lock()
                change_switch(MI, int(args.action == "open"))
            print(read_switch(MI, VARIABLE))
        return
    sealed_hashes = None
    worker_fd = None
    if MANAGED.exists() and args.command in ("switch", "recover"):
        raise RuntimeError("a VM RC.1 está sob controle exclusivo da fila PostgreSQL")
    if args.command in authorized:
        if not MANAGED.exists():
            raise RuntimeError("a VM não está no modo de execução PostgreSQL")
        require_worker_lock()
        worker_fd = WORKER_FD
        if (args.previous == args.target or not all(REVISION.fullmatch(value) for value in
                (args.previous, args.target, args.previous_sealed, args.target_sealed))):
            raise ValueError("gerações ou hashes PostgreSQL inválidos")
        sealed_hashes = {args.previous: args.previous_sealed, args.target: args.target_sealed}
    backend = SystemdLab(sealed_hashes, worker_fd)
    if args.command == "launch":
        launch(backend, args.role, args.set_id)
        return
    if os.geteuid() != 0:
        raise RuntimeError("troca RC.1 exige o controlador da VM")
    transaction = Transition(STATE, backend)
    if args.command == "switch":
        report = transaction.switch(args.revision, deployment_id=args.deployment_id,
                                    expected_generation=args.expected_generation)
    elif args.command == "recover":
        report = transaction.recover(deployment_id=args.deployment_id)
    elif args.command == "authorize-transition":
        report = transaction.switch(args.target, deployment_id=args.deployment_id, expected_generation=args.previous)
    elif args.command == "recover-authorized":
        report = transaction.recover(deployment_id=args.deployment_id, expected_pair=(args.previous, args.target))
    elif args.command == "verify-receipt":
        report = transaction.receipt(
            args.deployment_id, verify=lambda journal: backend.verify_terminal(journal, args.previous, args.target)
        )
    else:
        report = transaction.receipt(args.deployment_id)
    print(json.dumps(report))


if __name__ == "__main__":
    main()
