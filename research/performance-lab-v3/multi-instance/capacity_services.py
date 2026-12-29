"""Serviços opt-in do perfil integrado do laboratório de capacidade P4."""

from __future__ import annotations

import hashlib
import json
import os
import runpy
import secrets
import shutil
import socket
import sys
import tempfile
import time
from pathlib import Path

from bridge_config import CDR_MODULES, CDR_NODE, REPO
from p4_cdr import validate_cdr_credentials
from p4_inventory import ENV, HEALTH_PATH, ManagementConnection, ManagementProbe, verify_health


PUBLISHER_ID = 65532
OPENSIPS_MODULES = Path("/usr/lib/x86_64-linux-gnu/opensips/modules")
CONSOLE_BROWSER = Path("/usr/local/bin/p4-console-browser")
CONSOLE_PROBE = Path("/browser/probe/p4_console_probe.cjs")
CPUSET_EFFECTIVE = Path("/sys/fs/cgroup/cpuset.cpus.effective")


def _available_cpus():
    try:
        ranges = CPUSET_EFFECTIVE.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return os.sched_getaffinity(0)
    cpus = set()
    for item in ranges.split(","):
        first, separator, last = item.partition("-")
        cpus.update(range(int(first), int(last if separator else first) + 1))
    return cpus


def _sha256(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


class CapacityServices:
    """Mantém a fixture privada. O executor é responsável pelos processos registrados."""

    def __init__(self, layout, out, arm, sbc_cpus, browser_cpu, assets_dir=Path("/bin-lab"),
                 credentials_root=Path("/shared"), web=Path("/web"), *, cdr_nice=0):
        self.daemons = tuple(getattr(layout, "daemons", layout))
        self.out = Path(out)
        self.sbc_cpus = list(sbc_cpus)
        self.browser_cpu = browser_cpu
        self.cdr_nice = cdr_nice
        if cdr_nice and (os.getpriority(os.PRIO_PROCESS, 0) != 0 or not os.access("/usr/bin/nice", os.X_OK)):
            raise ValueError("O perfil CDR experimental exige nice inicial zero e /usr/bin/nice.")
        self.credentials = Path(credentials_root) / arm
        self.web = Path(web).resolve()
        self.cdr_dsn = validate_cdr_credentials(self.credentials, arm)
        if not self.daemons or browser_cpu in self.sbc_cpus or browser_cpu not in _available_cpus():
            raise ValueError("O perfil completo exige sets RTPengine e uma CPU separada para o navegador.")
        if not (self.web / "index.html").is_file():
            raise ValueError("O perfil completo exige o Console compilado.")

        assets_dir = Path(assets_dir).resolve()
        self.executables = {"cdr_spool": assets_dir / "cdr-spool", "node_agent": assets_dir / "node-agent",
                            "management_api": assets_dir / "management-api", "console_browser": CONSOLE_BROWSER}
        for binary in self.executables.values():
            if not binary.is_file() or not os.access(binary, os.X_OK):
                raise ValueError(f"Executável do perfil completo indisponível: {binary}")
        self.modules = {name: OPENSIPS_MODULES / f"{name}.so" for name in CDR_MODULES}
        for module in self.modules.values():
            if not module.is_file():
                raise ValueError(f"Módulo CDR ausente: {module}")

        self.sip_prefix = ["setpriv", f"--reuid={PUBLISHER_ID}", f"--regid={PUBLISHER_ID}", "--clear-groups", "--"]
        self.management = ManagementProbe()
        self.processes = {}
        self.console = None
        self.console_expected = None
        binaries = [*self.executables.values(), *self.modules.values(), CONSOLE_PROBE]
        self.evidence = {"management": self.management.evidence,
                         "component_sha256": {str(path): _sha256(path) for path in binaries},
                         "web_sha256": {str(path.relative_to(self.web)): _sha256(path)
                                        for path in sorted(self.web.rglob("*"))
                                        if not path.is_symlink() and path.is_file()}}
        self._directory = None

    def configure(self, cfg_path, *, rc1_mi_module=None):
        """Acrescenta CDR após o render P4 e prepara a cópia legível pelo publisher SIP."""
        if self._directory is not None:
            raise RuntimeError("Perfil completo já configurado.")
        cfg_path = Path(cfg_path)
        self._directory = Path(tempfile.mkdtemp(prefix="p4-services-", dir="/tmp"))
        try:
            self._directory.chmod(0o711)
            for name in ("evi", "admission", "state", "agent", "sip", "journal"):
                directory = self._directory / name
                directory.mkdir(mode=0o700)
                if name in ("sip", "journal"):
                    os.chown(directory, PUBLISHER_ID, PUBLISHER_ID)
                    directory.chmod(0o750)
            self.spool_state = self._directory / "state"
            self.events_socket = self._directory / "evi" / "events.sock"
            self.admission_socket = self._directory / "admission" / "spool.sock"
            self.agent_socket = self._directory / "agent" / "control.sock"
            self.sip_config = self._directory / "sip" / "opensips.cfg"
            self.sip_pid = self._directory / "sip" / "opensips.pid"
            self.rc1_mi_server = None
            if rc1_mi_module is not None:
                self.rc1_mi_server = self.sip_config.parent / "server.sock"
            self.journal = self._directory / "journal" / "cdr.log"
            self.journal.touch(mode=0o640, exist_ok=False)
            os.chown(self.journal, PUBLISHER_ID, PUBLISHER_ID)
            self.journal.chmod(0o640)

            import_paths = sys.path.copy()
            try:
                # O próprio compilador inclui seu diretório antes dos imports de módulos irmãos.
                compiler = runpy.run_path(str(REPO / "engines" / "opensips" / "compile-trunks.py"))
            finally:
                sys.path[:] = import_paths
            config = compiler["enable_cdr_events"](cfg_path.read_text(encoding="utf-8"), str(self.events_socket),
                                                   CDR_NODE, secrets.token_hex(16), journal=str(self.journal))
            for name, library in self.modules.items():
                anchor = f'loadmodule "{name}.so"'
                if config.count(anchor) != 1:
                    raise ValueError(f"Módulo CDR ausente ou repetido na configuração P4: {name}")
                config = config.replace(anchor, f'loadmodule "{library}"', 1)
            if self.rc1_mi_server is not None:
                from rc1_admission import attach_lab_mi

                config = attach_lab_mi(config, rc1_mi_module, self.rc1_mi_server)
            self.sip_config.write_text(config, encoding="utf-8")
            os.chown(self.sip_config, 0, PUBLISHER_ID)
            self.sip_config.chmod(0o640)
            cfg_path.write_text(config, encoding="utf-8")
        except BaseException:
            self.close()
            raise

    def start(self, spawn):
        """Inicia os serviços antes da carga, depois de os sets RTPengine responderem."""
        if self._directory is None or self.processes:
            raise RuntimeError("Configure o perfil completo uma vez antes de iniciá-lo.")

        cdr = ["--node", CDR_NODE, "--state-dir", str(self.spool_state),
               "--admission-socket", str(self.admission_socket), "--evi-socket", str(self.events_socket),
               "--evi-journal", str(self.journal), "--evi-uid", str(PUBLISHER_ID),
               "--evi-gid", str(PUBLISHER_ID), "--db-url-file", str(self.cdr_dsn)]
        self._spawn(spawn, "cdr_spool", cdr)
        self._wait_until(lambda: self.admission_socket.is_socket() and self.events_socket.is_socket(), "CDR spool")
        endpoints = ",".join(f"{daemon.set_id}:{daemon.ng_port}" for daemon in self.daemons)
        self._spawn(spawn, "node_agent", ["--socket", str(self.agent_socket)], extra_env={ENV: endpoints})
        self._wait_until(self.agent_socket.is_socket, "Node Agent")
        self._spawn(spawn, "management_api", ["--agent-socket", str(self.agent_socket),
                    "--db-url-file", str(self.credentials / "db-url"), "--totp-key-file",
                    str(self.credentials / "totp-key"), "--web-root", str(self.web)])
        self._wait_until(self._api_listening, "Management API")
        with ManagementConnection() as connection:
            connection.request("GET", "/")
            with connection.getresponse() as response:
                if response.status != 200 or not response.getheader("Content-Type", "").startswith("text/html"):
                    raise ValueError("Management API não serviu o Console compilado.")
        self.management.authenticate(self.credentials)
        status, health = self.management.request("GET", HEALTH_PATH)
        if status != 200:
            raise ValueError("Management API não confirmou a saúde dos sets P4.")
        verify_health(health, self.daemons)
        self.evidence["health"] = health
        self.check_live()
        self.check_cdr_priority("startup")

    def check_cdr_priority(self, phase):
        if not self.cdr_nice:
            return
        proc = self.processes["cdr_spool"]
        tids = Path(f"/proc/{proc.pid}/task")
        priorities = []
        for tid in tids.iterdir():
            try:
                priorities.append(os.getpriority(os.PRIO_PROCESS, int(tid.name)))
            except ProcessLookupError:
                continue
        if set(priorities) != {self.cdr_nice}:
            raise RuntimeError("Prioridade efetiva das threads CDR diverge do perfil experimental.")
        self.evidence["cdr_nice"] = self.cdr_nice
        self.evidence.setdefault("cdr_nice_checks", {})[phase] = {
            "epoch": time.time(), "threads": len(priorities), "nice": self.cdr_nice,
        }

    def start_console(self, spawn, expect_sessions):
        if self.console is not None or type(expect_sessions) is not int or expect_sessions < 1:
            raise ValueError("A sonda Console requer um limiar positivo e uma execução por rodada.")
        if "health" not in self.evidence:
            raise RuntimeError("O perfil completo precisa passar pelo preflight antes do Console.")
        self.check_live()
        self.check_cdr_priority("sustained")
        argv = ["--expect-sessions", str(expect_sessions), "--minimum-sessions"]
        browser_env = {"NODE_PATH": "/modules", "HOME": "/tmp", "TMPDIR": "/tmp", "XDG_CONFIG_HOME": "/tmp"}
        with (self.credentials / "password").open("rb") as password:
            self.console = self._spawn(spawn, "console_browser", argv, cpus=[self.browser_cpu],
                                       extra_env=browser_env, stdin=password)
        self.console_expected = expect_sessions

    def check_console(self, timeout=50):
        if self.console is None:
            raise RuntimeError("A sonda Console não foi iniciada na janela de carga.")
        if self.console.wait(timeout=timeout) != 0:
            raise RuntimeError("A sonda Console falhou. Consulte console_browser.log.")
        with (self.out / "console_browser.log").open("rb") as log:
            content = log.read(4097)
        if len(content) > 4096:
            raise ValueError("Evidência do Console excede o limite.")
        try:
            result = json.loads(content)
        except ValueError:
            raise ValueError("Evidência do Console inválida.") from None
        if (not isinstance(result, dict) or result.get("status") != "PASS" or result.get("login") is not True
                or result.get("logout") is not True or result.get("telemetry") != "live"
                or type(result.get("sessions")) is not int or result["sessions"] < self.console_expected):
            raise ValueError("O Console não confirmou autenticação, telemetria ativa e revogação da sessão.")
        evidence = {"status": "PASS", "login": True, "logout": True, "telemetry": "live",
                    "sessions": result["sessions"], "minimum_sessions": self.console_expected}
        self.evidence["console"] = evidence
        return evidence

    def check_live(self):
        for name, proc in self.processes.items():
            if name != "console_browser" and proc.poll() is not None:
                raise RuntimeError(f"Serviço do perfil completo encerrou: {name}.")

    def close(self):
        """Remove apenas a área temporária que pertence à rodada, após parar os processos."""
        if self._directory is not None:
            if hasattr(self, "journal") and self.journal.is_file() and self.journal.stat().st_size:
                descriptor = os.open(self.out / "cdr.journal", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                with os.fdopen(descriptor, "wb") as artifact, self.journal.open("rb") as journal:
                    shutil.copyfileobj(journal, artifact)
            shutil.rmtree(self._directory)
            self._directory = None

    def _spawn(self, spawn, name, argv, *, cpus=None, **kwargs):
        cmd = [str(self.executables[name]), *argv]
        if name == "cdr_spool" and self.cdr_nice:
            cmd = ["/usr/bin/nice", "-n", str(self.cdr_nice), *cmd]
        proc = spawn(name, cmd, f"{name}.log",
                     self.sbc_cpus if cpus is None else cpus, clean_libs=True, **kwargs)
        self.processes[name] = proc
        return proc

    def _wait_until(self, ready, label):
        until = time.monotonic() + 8
        while time.monotonic() < until:
            self.check_live()
            if ready():
                return
            time.sleep(0.05)
        raise TimeoutError(f"O serviço do perfil completo não ficou pronto: {label}.")

    @staticmethod
    def _api_listening():
        try:
            with socket.create_connection(("127.0.0.1", 8080), timeout=0.25):
                return True
        except OSError:
            return False
