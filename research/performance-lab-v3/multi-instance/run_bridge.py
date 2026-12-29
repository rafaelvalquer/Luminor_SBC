"""Prova funcional Bridge P4 com uma, duas ou quatro instâncias."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from bridge_capture import matches_control, parse_rows, sip_values, verify_capture_tail, verify_controls, verify_trace
from bridge_config import ARM_NAMES, CDR_MODULES, CDR_NODE, PEERS, REPO, SBC_IP, make_layout, peers_for, prepare, write_json

sys.path.insert(0, str(REPO / "benchmarks" / "capacity-cps10" / "generator"))
import media
import ng
import scenarios


def cpu_list(value: str) -> tuple[int, ...]:
    return tuple(int(cpu) for cpu in value.split(","))


def command(*argv: str) -> str:
    return subprocess.check_output(argv, text=True, timeout=20)


def wait_for(probe, timeout: float, label: str):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        value = probe()
        if value:
            return value
        time.sleep(0.10)
    raise RuntimeError(f"Tempo excedido em {label}")


def namespace_processes() -> dict[int, tuple[int, str]]:
    entries = {}
    for child in Path("/proc").iterdir():
        if not child.name.isdecimal() or int(child.name) == os.getpid():
            continue
        try:
            fields = (child / "stat").read_text().rsplit(")", 1)[1].split()
        except (FileNotFoundError, ProcessLookupError):
            continue
        entries[int(child.name)] = (int(fields[2]), fields[0])
    return entries


def process_cpu_ticks(pid: int) -> int:
    fields = (Path("/proc") / str(pid) / "stat").read_text().rpartition(") ")[2].split()
    return int(fields[11]) + int(fields[12])


def stop(proc: subprocess.Popen, first=signal.SIGTERM) -> None:
    for sig in (first, signal.SIGKILL):
        deadline = time.monotonic() + 3
        if any(group == proc.pid and state != "Z" for group, state in namespace_processes().values()):
            try:
                os.killpg(proc.pid, sig)
            except ProcessLookupError:
                pass
        while time.monotonic() < deadline:
            if proc.poll() is not None and not any(
                    group == proc.pid and state != "Z" for group, state in namespace_processes().values()):
                return
            time.sleep(0.05)
    raise RuntimeError(f"Grupo {proc.pid} ainda ativo depois do teardown.")


def verify_teardown(directory: Path, actions: dict) -> None:
    # Como PID 1, o launcher também adota filhos de engines que saíram.
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            break
        if pid == 0:
            break
    residual = namespace_processes()
    write_json(directory / "teardown.json", {"namespace_pid": os.getpid(),
                                            "owned_groups": [a["pid_namespace_local"] for a in actions.values()],
                                            "residual_processes": residual})
    if residual:
        raise RuntimeError("Ainda há processos no namespace após o teardown.")

def capture_barrier(cap: subprocess.Popen, capture: Path, port: int = 0) -> tuple[int, bytes]:
    # Record a local datagram after a quiet window with both daemons still up.
    # tcpdump -U flushes each packet after libpcap passes it to tcpdump.
    time.sleep(0.35)
    marker = b"luminor-p4-capture-tail:" + secrets.token_hex(16).encode("ascii")
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind(("127.0.0.1", port))
        sock.settimeout(2)
        addr = sock.getsockname()
        sock.sendto(marker, addr)
        if sock.recvfrom(len(marker) + 1) != (marker, addr):
            raise RuntimeError("Marcador UDP local não retornou do loopback.")

    def marker_written():
        if cap.poll() is not None:
            raise RuntimeError("tcpdump encerrou antes de gravar a barreira de captura.")
        with capture.open("rb") as file:
            file.seek(max(0, os.fstat(file.fileno()).st_size - 65536))
            return marker in file.read()

    wait_for(marker_written, 4, "gravação da barreira de captura")
    return addr[1], marker


def setup_network(parent_netns: str, directory: Path, peers=PEERS) -> None:
    if os.getpid() != 1 or os.readlink("/proc/self/ns/net") == parent_netns:
        raise RuntimeError("A prova exige PID 1 e netns recém-criada pelo launcher.")
    links = Path("/proc/net/dev").read_text().splitlines()[2:]
    if {line.partition(":")[0].strip() for line in links} != {"lo"}:
        raise RuntimeError("A prova exige apenas a interface lo.")
    command("ip", "link", "set", "lo", "up")
    addresses = {SBC_IP, ACL_DENIED_IP, *(address for peer in peers for address in peer[:2])}
    for address in sorted(addresses):
        command("ip", "addr", "add", f"{address}/32", "dev", "lo")
    if any(command("ip", family, "route", "show", "default").strip() for family in ("-4", "-6")):
        raise RuntimeError("Rota padrão encontrada na netns de prova.")
    write_json(directory / "network.json", {
        "netns": os.readlink("/proc/self/ns/net"),
        "links": json.loads(command("ip", "-j", "addr", "show")),
        "ipv4_routes": json.loads(command("ip", "-j", "route", "show")),
        "ipv6_routes": json.loads(command("ip", "-j", "-6", "route", "show")),
    })


ACL_DENIED_IP = "192.168.56.199"


@dataclass(frozen=True)
class Control:
    caller: str
    number: str
    call_id: bytes
    status: int


CONTROLS = (Control(PEERS[0][0], "7999", b"p4-denied-destination", 404),
            Control(ACL_DENIED_IP, PEERS[0][2], b"p4-denied-origin", 403))


def reject_call(probe: Control) -> None:
    caller = probe.caller
    uri = f"sip:{probe.number}@{SBC_IP}:5060"
    tag = probe.call_id.decode("ascii")
    sdp = (f"v=0\r\no=p4 1 1 IN IP4 {caller}\r\ns=P4\r\nc=IN IP4 {caller}\r\nt=0 0\r\n"
           "m=audio 23000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\na=ptime:20\r\n")
    headers = (
        f"INVITE {uri} SIP/2.0",
        f"Via: SIP/2.0/UDP {caller}:5060;branch=z9hG4bK-{tag}",
        f"From: <sip:6000@{caller}>;tag={tag}",
        f"To: <{uri}>",
        f"Call-ID: {tag}",
        "CSeq: 1 INVITE",
        f"Contact: <sip:6000@{caller}:5060>",
        "Max-Forwards: 70",
        "Content-Type: application/sdp",
        f"Content-Length: {len(sdp)}",
    )
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.bind((caller, 5060))
        sock.settimeout(3)
        sock.sendto(("\r\n".join(headers) + "\r\n\r\n" + sdp).encode(), (SBC_IP, 5060))
        response, source = sock.recvfrom(32768)
        if source != (SBC_IP, 5060) or not matches_control(response, probe.call_id, probe.status):
            raise RuntimeError(f"Recusa SIP não correlacionada para {tag}.")
        to_values = sip_values(response, rb"To|t")
        if len(to_values) != 1:
            raise RuntimeError(f"Recusa SIP sem To válido para {tag}.")
        ack = list(headers[:-2])
        ack[0] = f"ACK {uri} SIP/2.0"
        ack[3] = f"To: {to_values[0].decode('ascii')}"
        ack[5] = "CSeq: 1 ACK"
        ack.append("Content-Length: 0")
        sock.sendto(("\r\n".join(ack) + "\r\n\r\n").encode(), (SBC_IP, 5060))

def snapshot(ports: tuple[int, ...]) -> dict[int, list[str]]:
    return {port: ng.list_calls(port=port, limit=10)["calls"] for port in ports}


def run(args, cpus: tuple[int, ...], gen_cpus: tuple[int, ...]) -> None:
    if args.lifecycle:
        from bridge_lifecycle import exercise
        from bridge_lifecycle_wire import verify_lifecycle
    if args.daemon_failure:
        from bridge_daemon_failure import exercise_failure, verify_failure
    if args.rfc4733:
        from bridge_dtmf import exercise_dtmf, verify_dtmf

    allowed = os.sched_getaffinity(0)
    if (not gen_cpus or len(set(gen_cpus)) != len(gen_cpus)
            or set(cpus) & set(gen_cpus) or not set(cpus + gen_cpus) <= allowed):
        raise ValueError("CPUs de SBC e SIPp precisam ser disponíveis e disjuntas.")
    layout = make_layout(args.arm, cpus)
    peers = peers_for(layout, args.dialogs)
    ports = tuple(d.ng_port for d in layout)
    opensips, rtpengine = (args.runtime / "bin" / name for name in ("opensips", "rtpengine"))
    interactive = args.lifecycle or args.daemon_failure or args.rfc4733
    binaries = (opensips, rtpengine) if interactive else (opensips, rtpengine, args.sipp)
    if args.inventory_cli is not None:
        binaries += (args.inventory_cli,)
    if args.inventory_agent is not None:
        binaries += (args.inventory_agent,)
    if args.inventory_api is not None:
        binaries += (args.inventory_api,)
    if args.cdr_spool is not None:
        binaries += (args.cdr_spool,)
    if args.console_browser is not None:
        binaries += (args.console_browser,)
        if args.console_cpu not in allowed or args.console_cpu in cpus + gen_cpus:
            raise ValueError("A sonda do Console precisa de uma CPU disponível e separada.")
        if not (args.console_web / "index.html").is_file():
            raise ValueError("O diretório do Console compilado precisa conter index.html.")
    for binary in binaries:
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError(f"Executável ausente: {binary}")
    for tool in ("ip", "taskset", "tcpdump", "tshark"):
        if not shutil.which(tool):
            raise ValueError(f"Executável ausente: {tool}")
    cdr_dir = Path("/tmp") / f"p4-cdr-{secrets.token_hex(8)}" if args.cdr_spool is not None else None
    config = prepare(args.out, args.arm, cpus, args.runtime / "modules", dialogs=args.dialogs,
                     cdr_dir=cdr_dir, cdr_modules=args.cdr_modules)
    if cdr_dir is not None:
        binaries += tuple(args.cdr_modules / f"{name}.so" for name in CDR_MODULES)
    setup_network(args.parent_netns, args.out, peers)
    if not interactive:
        scenarios.write_scenarios(args.out, "bridge", 14, [number for _, _, number in peers])
        fixtures = media.prepare_fixtures(args.out, "PCMA", "PCMA", 20, None)
        write_json(args.out / "fixtures.json", fixtures)

    clean_env = {key: value for key, value in os.environ.items()
                 if key not in ("LD_LIBRARY_PATH", "LD_PRELOAD")}
    runtime = args.runtime
    runtime_env = {**clean_env, "LD_LIBRARY_PATH": f"{runtime / 'lib'}:{runtime / 'modules'}"}
    sipp_env = dict(runtime_env)
    if args.sipp_lib_dir is not None:
        sipp_env["LD_LIBRARY_PATH"] += f":{args.sipp_lib_dir}"
    actions = {}
    with ExitStack() as stack:
        mi_server = None
        module = args.daemon_failure_mi_module or args.drain_mi_module
        if module is not None:
            if (not module.is_file() or module.name != "mi_datagram.so"
                    or not re.fullmatch(r'/[^"\\\x00-\x1f]+', str(module))):
                raise ValueError("Módulo MI inválido para a fixture.")
            mi_directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="p4-mi-", dir="/tmp")))
            mi_server = mi_directory / "server.sock"
            original = config.read_text()
            anchor = 'loadmodule "tm.so"'
            if original.count(anchor) != 1 or "mi_datagram" in original:
                raise ValueError("A configuração P4 não oferece um ponto único para o socket MI.")
            candidate = original.replace(anchor, anchor + f'\nloadmodule "{module}"\n'
                                         f'modparam("mi_datagram", "socket_name", "{mi_server}")\n'
                                         'modparam("mi_datagram", "unix_socket_mode", 0600)', 1)
            if args.rc1_admission_fence:
                from rc1_admission import MARKER, render_boundary_witness
                candidate = render_boundary_witness(MARKER + candidate.encode("utf-8")).decode("utf-8")
            config.write_text(candidate, encoding="utf-8")
            binaries = (*binaries, module)

        def launch(name, argv, affinity=None, env=None, termination=signal.SIGTERM, stdin=None):
            if affinity is not None:
                argv = ["taskset", "-c", ",".join(map(str, affinity)), *argv]
            with (args.out / f"{name}.log").open("wb") as log:
                process = subprocess.Popen(argv, cwd=args.out, env=env or clean_env,
                                           stdin=stdin, stdout=log, stderr=subprocess.STDOUT, start_new_session=True)
            stack.callback(stop, process, termination)
            actions[name] = {"pid_namespace_local": process.pid, "argv": argv}
            write_json(args.out / "commands.json", actions)
            return process

        cdr = None
        cdr_evidence = None
        active_projection = None
        console_evidence = None
        sip_prefix = []
        sip_config = config
        sip_pid = args.out / "opensips.pid"
        if cdr_dir is not None:
            from p4_inventory import validate_management_credentials
            validate_management_credentials(args.inventory_api_credentials, args.arm)
            from p4_cdr import validate_cdr_credentials
            dsn = validate_cdr_credentials(args.inventory_api_credentials, args.arm)
            publisher_id = 65532
            cdr_dir.mkdir(mode=0o755)
            cdr_dir.chmod(0o755)
            stack.callback(shutil.rmtree, cdr_dir)
            for name in ("evi", "admission", "state"):
                (cdr_dir / name).mkdir(mode=0o700)
            for name in ("journal", "sip"):
                directory = cdr_dir / name
                directory.mkdir(mode=0o750)
                os.chown(directory, publisher_id, publisher_id)
                directory.chmod(0o750)
            journal = cdr_dir / "journal" / "cdr.log"
            journal.touch(mode=0o640)
            os.chown(journal, publisher_id, publisher_id)
            journal.chmod(0o640)
            stack.callback(shutil.copyfile, journal, args.out / "cdr.journal")
            events_socket = cdr_dir / "evi" / "events.sock"
            admission_socket = cdr_dir / "admission" / "spool.sock"
            sip_config = cdr_dir / "sip" / "opensips.cfg"
            shutil.copyfile(config, sip_config)
            sip_config.chmod(0o644)
            sip_pid = cdr_dir / "sip" / "opensips.pid"
            sip_prefix = ["setpriv", f"--reuid={publisher_id}", f"--regid={publisher_id}", "--clear-groups", "--"]
            cdr = launch("cdr-spool", [str(args.cdr_spool), "--node", CDR_NODE,
                         "--state-dir", str(cdr_dir / "state"), "--admission-socket", str(admission_socket),
                         "--evi-socket", str(events_socket), "--evi-journal", str(journal),
                         "--evi-uid", str(publisher_id), "--evi-gid", str(publisher_id),
                         "--db-url-file", str(dsn)], affinity=cpus)
            wait_for(lambda: cdr.poll() is None and admission_socket.is_socket() and events_socket.is_socket(),
                     8, "CDR spool")

        with (args.out / "opensips-check.log").open("wb") as log:
            subprocess.run([*sip_prefix, str(opensips), "-C", "-f", str(sip_config)], env=runtime_env,
                           stdout=log, stderr=subprocess.STDOUT, check=True, timeout=20)
        capture = args.out / ("wall.pcap" if args.monotonic_probe else "bridge.pcap")
        capture_cmd = ["tcpdump", "-n", "-i", "lo", "--immediate-mode", "-U", "-B", "8192", "-s", "0", "-w", str(capture),
                       "ip and udp"]
        if args.userns or args.monotonic_probe or args.media_hold_seconds:
            capture_cmd[1:1] = ["-Z", command("id", "-un").strip()]
        if args.monotonic_probe or args.media_hold_seconds:
            capture_cmd[1:1] = ["-Q", "in", "-y", "EN10MB"]
        cap = launch("tcpdump", capture_cmd, gen_cpus, termination=signal.SIGINT)
        wait_for(lambda: cap.poll() is None and "listening on lo" in
                 (args.out / "tcpdump.log").read_text(errors="replace"), 4, "captura local")
        if args.monotonic_probe:
            clock_probe_process = launch("monotonic", [str(args.monotonic_probe)], gen_cpus,
                                         termination=signal.SIGINT)
            wait_for(lambda: clock_probe_process.poll() is None
                     and (args.out / "monotonic.log").read_text().startswith("ready\n"),
                     4, "captura monotônica")
        daemons = []
        affinity = {}
        for daemon in layout:
            flags = ["--config-file=none", "--foreground", "--log-stderr", "--table=-1",
                     f"--interface={SBC_IP}", f"--listen-ng=127.0.0.1:{daemon.ng_port}",
                     f"--port-min={daemon.port_min}", f"--port-max={daemon.port_max}",
                     f"--num-threads={len(daemon.cpus)}", "--delete-delay=0",
                     "--timeout=120", "--silent-timeout=120"]
            proc = launch(f"rtpengine-{daemon.set_id}", [str(rtpengine), *flags], daemon.cpus, runtime_env)
            daemons.append(proc)
            wait_for(lambda: proc.poll() is None and ng.ping(port=daemon.ng_port, timeout=0.20),
                     8, f"ping NG do set {daemon.set_id}")

            def media_workers():
                try:
                    tasks = (Path("/proc") / str(proc.pid) / "task").iterdir()
                    workers = [int(task.name) for task in tasks
                               if (task / "comm").read_text().strip() == "poller"]
                except FileNotFoundError:
                    return None
                return workers if len(workers) == len(daemon.cpus) else None

            workers = wait_for(media_workers, 4, f"workers do set {daemon.set_id}")
            policy = {pid: sorted(os.sched_getaffinity(pid)) for pid in (proc.pid, *workers)}
            if any(mask != sorted(daemon.cpus) for mask in policy.values()):
                raise RuntimeError(f"Afinidade efetiva divergente no set {daemon.set_id}.")
            affinity[daemon.set_id] = policy
        write_json(args.out / "media-affinity.json", affinity)
        before = snapshot(ports)
        if any(before.values()):
            raise RuntimeError("Há sessões NG antes do primeiro diálogo.")
        initial_stats = {port: ng.statistics(port=port) for port in ports}

        sip = launch("opensips", [*sip_prefix, str(opensips), "-m", "64", "-F", "-P", str(sip_pid),
                                  "-f", str(sip_config)], cpus, runtime_env)

        def bound(address):
            ip_hex = socket.inet_aton(address)[::-1].hex().upper()
            local = f"{ip_hex}:13C4"
            return any(line.split()[1] == local for line in Path("/proc/net/udp").read_text().splitlines()[1:])

        wait_for(lambda: sip.poll() is None and bound(SBC_IP), 8, "socket OpenSIPS")
        if mi_server is not None:
            wait_for(lambda: sip.poll() is None and mi_server.is_socket(), 5, "socket MI OpenSIPS")
        controls = CONTROLS
        if len(peers) == 4:
            controls += (Control(peers[0][0], peers[-1][2], b"p4-denied-other-trunk", 404),)
        controls_ng = {}
        fence_proof = None
        if args.rc1_admission_fence:
            from rc1_admission import VARIABLE, change_switch, close_with_pending_invite, read_switch, verify_boundary
            if read_switch(mi_server, VARIABLE) != 0:
                raise RuntimeError("OpenSIPS iniciou com admissão aberta")
            controls += (Control(peers[0][0], peers[0][2], b"p4-rc1-startup-closed", 503),)
            fence_proof = {"closed_on_start": True}
        for probe in controls:
            reject_call(probe)
            sessions = snapshot(ports)
            if any(sessions.values()):
                raise RuntimeError("Um controle SIP recusado alocou sessão NG.")
            controls_ng[probe.call_id.decode()] = sessions
        if fence_proof is not None:
            change_switch(mi_server, 1)

        lanes = None
        failure = None
        dtmf = None
        inventory = None
        hold_measurements = {}
        cleanup_path = args.out / "sip-cleanup.json"
        drain_proof = None
        if args.daemon_failure:
            os.sched_setaffinity(0, gen_cpus)
            try:
                failure = exercise_failure(layout, daemons, lambda: capture_barrier(cap, capture),
                                           mi_server=mi_server,
                                           record_cleanup=lambda report: write_json(cleanup_path, report))
            finally:
                os.sched_setaffinity(0, allowed)
            active_daemons = daemons[1:]
            active_ports = ports[1:]
            codes = {}
            drained = snapshot(active_ports)
            if any(drained.values()):
                raise RuntimeError("set saudável conserva sessões após BYE")
        elif args.rfc4733:
            os.sched_setaffinity(0, gen_cpus)
            try:
                dtmf = exercise_dtmf(layout)
            finally:
                os.sched_setaffinity(0, allowed)
            codes = {}
            drained = snapshot(ports)
            if any(drained.values()):
                raise RuntimeError("o inventário final RFC4733 contém sessões")
        elif args.lifecycle:
            if args.inventory_cli is not None:
                from p4_inventory import InventoryProbe, ManagementProbe, validate_management_credentials
                agent_socket = None
                if args.inventory_agent is not None:
                    agent_dir = stack.enter_context(tempfile.TemporaryDirectory(prefix="p4-agent-", dir="/tmp"))
                    agent_socket = Path(agent_dir) / "control.sock"
                inventory = InventoryProbe(args.inventory_cli, layout, clean_env, agent_socket=agent_socket)
                if agent_socket is not None:
                    agent = launch("inventory-agent", [str(args.inventory_agent), "--socket", str(agent_socket)],
                                   affinity=gen_cpus, env=inventory.configured_env())
                    wait_for(lambda: agent.poll() is None and agent_socket.is_socket(), 5, "socket do Node Agent")
                if args.inventory_api is not None:
                    credentials = args.inventory_api_credentials
                    validate_management_credentials(credentials, args.arm)
                    api_command = [str(args.inventory_api), "--agent-socket", str(agent_socket),
                                 "--db-url-file", str(credentials / "db-url"),
                                 "--totp-key-file", str(credentials / "totp-key")]
                    if args.console_web is not None:
                        api_command += ["--web-root", str(args.console_web)]
                    api = launch("inventory-api", api_command, affinity=gen_cpus)

                    def api_ready():
                        try:
                            with socket.create_connection(("127.0.0.1", 8080), timeout=0.2):
                                return api.poll() is None
                        except OSError:
                            return False

                    wait_for(api_ready, 8, "Management API")
                    inventory.management = ManagementProbe()
                    inventory.management.authenticate(credentials)
                    inventory.evidence["management_controls"] = inventory.management.evidence
                    inventory.ng_packets = lambda: {
                        str(daemon.set_id): ng.statistics(port=daemon.ng_port)["totalstatistics"]["relayedpackets"]
                        for daemon in layout
                    }

            def observe_hold(edge, rounds):
                clocks = {name: process_cpu_ticks(value["pid_namespace_local"]) for name, value in actions.items()}
                clocks["launcher"] = process_cpu_ticks(os.getpid())
                hold_measurements[edge] = {"monotonic": time.monotonic(), "rounds": rounds, "cpu_ticks": clocks}

            if args.drain_mi_module is not None:
                from bridge_daemon_failure import daemon_identity
                from rc1_drain import ActiveDialogs, drain_snapshot, require_drained
                if mi_server is None:
                    raise RuntimeError("A prova de drenagem exige MI privado.")
                def daemon_generations():
                    return {str(port): daemon_identity(proc, port)
                            for proc, port in zip(daemons, ports, strict=True)}

                generations = daemon_generations()
                drain_proof = {"daemon_generations": generations}

                def observe_drain():
                    if daemon_generations() != generations:
                        raise RuntimeError("geração RTPengine mudou antes da leitura de drenagem")
                    observed = drain_snapshot(mi_server, ports)
                    if daemon_generations() != generations:
                        raise RuntimeError("geração RTPengine mudou durante a leitura de drenagem")
                    return observed

            def observe_inventory(phase, expected):
                nonlocal active_projection
                if drain_proof is not None and phase in ("initial", "established"):
                    observed = observe_drain()
                    drain_proof[phase] = observed
                    if phase == "initial":
                        require_drained(observed)
                    else:
                        for port in ports:
                            snapshot = observed["media"][str(port)]
                            count = len(expected[port])
                            if snapshot != {"listed": count, "sessions": count, "truncated": False}:
                                raise RuntimeError("snapshot NG não cobre todas as sessões esperadas")
                        if not observed["sip_after"]["entities"] or not observed["sip_after"]["tuples"]:
                            raise RuntimeError("snapshot MI não detectou os diálogos ativos")
                        try:
                            require_drained(observed)
                        except ActiveDialogs:
                            drain_proof["active_refused"] = True
                        else:
                            raise RuntimeError("o gate de drenagem aceitou chamadas ativas")
                if inventory is None:
                    return
                inventory.check(phase, expected)
                if phase == "established" and cdr is not None:
                    from p4_cdr import verify_active_projection
                    active_projection = verify_active_projection(args.inventory_api_credentials, journal, args.dialogs)

            def observe_console(sample_media):
                nonlocal console_evidence
                credential = args.inventory_api_credentials / "password"
                with credential.open("rb") as password:
                    browser = launch("console-browser", [str(args.console_browser), "--expect-sessions", str(args.dialogs)],
                                     affinity=(args.console_cpu,), stdin=password)
                deadline = time.monotonic() + 48
                rounds = 0
                while browser.poll() is None and time.monotonic() < deadline:
                    sample_media(f"console-live-{rounds}")
                    rounds += 1
                if rounds == 0 or browser.poll() != 0:
                    raise RuntimeError("Console falhou com chamadas ativas. Consulte console-browser.log.")
                evidence = json.loads((args.out / "console-browser.log").read_text())
                if (evidence.get("status") != "PASS" or evidence.get("sessions") != args.dialogs
                        or evidence.get("login") is not True or evidence.get("logout") is not True):
                    raise RuntimeError("Console não confirmou telemetria e autenticação.")
                console_evidence = {**evidence, "bidirectional_rtp_sample_rounds": rounds}

            def close_admission(caller, expected):
                fence_proof["boundary"] = close_with_pending_invite(
                    mi_server, caller, peers[0][0], peers[0][2], wait_for
                )
                if snapshot(ports) != expected:
                    raise RuntimeError("a tentativa recusada modificou as sessões NG ativas")

            os.sched_setaffinity(0, gen_cpus)
            try:
                if inventory is not None:
                    inventory.check_unavailable()
                    if inventory.management is not None and len(daemons) > 1:
                        api_controls = inventory.management.evidence
                        api_controls["before_unavailable"] = inventory.check_management("antes da falha NG", snapshot(ports))
                        paused = daemons[1]
                        paused_status = Path(f"/proc/{paused.pid}/status")
                        paused.send_signal(signal.SIGSTOP)
                        try:
                            wait_for(lambda: re.search(r"(?m)^State:\s+T\b", paused_status.read_text()),
                                     2, "parada do daemon de teste")
                            if not ng.ping(port=ports[0], timeout=0.2):
                                raise RuntimeError("set de controle indisponível durante a falha NG")
                            api_controls["healthy_control_set"] = layout[0].set_id
                            inventory.management.unavailable(layout[1], layout)
                        finally:
                            paused.send_signal(signal.SIGCONT)
                        wait_for(lambda: ng.ping(port=ports[1], timeout=0.2), 4, "recuperação NG")
                        api_controls["after_recovery"] = inventory.check_management(
                            "após a recuperação NG", snapshot(ports), recovering=True)
                lanes = exercise(layout, daemons, dialogs=args.dialogs, hold_seconds=args.media_hold_seconds,
                                 hold_observer=observe_hold,
                                 inventory_observer=observe_inventory
                                 if inventory is not None or drain_proof is not None else None,
                                 live_media_observer=observe_console if args.console_browser is not None else None,
                                 before_bye=close_admission if fence_proof is not None else None)
                if cdr is not None:
                    from p4_cdr import verify_cdr
                    if cdr.poll() is not None:
                        raise RuntimeError("CDR spool encerrou antes da projeção.")
                    cdr_evidence = verify_cdr(args.inventory_api_credentials, lanes, journal)
                    answered = sorted(call["origin_sha256"] for call in cdr_evidence["calls"] if call["final_sip_code"] == 200)
                    if active_projection is None or active_projection["origin_sha256"] != answered:
                        raise RuntimeError("Os CDRs projetados com mídia ativa divergem dos diálogos atendidos.")
                    cdr_evidence["established"] = active_projection
                if inventory is not None and inventory.management is not None:
                    inventory.record_packet_deltas()
                    inventory.management.finish()
            finally:
                os.sched_setaffinity(0, allowed)
            codes = {}
            drained = snapshot(ports)
            if any(drained.values()):
                raise RuntimeError("o inventário final de ciclo SIP contém sessões")
            if drain_proof is not None:
                def final_sample():
                    observed = observe_drain()
                    try:
                        require_drained(observed)
                    except ActiveDialogs:
                        return None
                    return observed

                drain_proof["drained"] = wait_for(final_sample, 45, "drenagem conjunta SIP/NG")
                write_json(args.out / "rc1-drain.json", drain_proof)
        else:
            def sipp_args(role, index, address, base_rtp):
                return ["-sf", str(args.out / f"{role}_{index}.xml"), "-i", address, "-p", "5060",
                        "-mi", address, "-min_rtp_port", str(base_rtp), "-max_rtp_port", str(base_rtp + 99),
                        "-m", "1", "-l", "1", "-timeout", "27s", "-nostdin"]

            uas_processes = []
            uac_processes = []
            for index, (_, uas, _) in enumerate(peers):
                argv = [str(args.sipp), *sipp_args("uas", index, uas, 22000 + 100 * index)]
                proc = launch(f"uas_{index}", argv, gen_cpus, sipp_env)
                wait_for(lambda: proc.poll() is None and bound(uas), 5, f"socket UAS {index}")
                uas_processes.append(proc)
            for index, (uac, _, _) in enumerate(peers):
                argv = [str(args.sipp), f"{SBC_IP}:5060", *sipp_args("uac", index, uac, 21000 + 100 * index),
                        "-r", "1", "-rp", "1000", "-d", ("6000" if index == 0 else "14000")]
                uac_processes.append(launch(f"uac_{index}", argv, gen_cpus, sipp_env))

            def with_count(count):
                sessions = snapshot(ports)
                return sessions if sum(map(len, sessions.values())) == count else None

            overlap = wait_for(lambda: with_count(len(peers)), 5, "chamadas concomitantes")
            first_code = uac_processes[0].wait(timeout=12)
            survivor = wait_for(lambda: with_count(len(peers) - 1), 4, "chamadas após primeiro BYE")
            codes = {"uac_0": first_code}
            for role, processes in (("uac", uac_processes), ("uas", uas_processes)):
                for index, proc in enumerate(processes):
                    codes[f"{role}_{index}"] = proc.wait(timeout=18)
            drained = wait_for(lambda: with_count(0), 4, "drenagem depois do último BYE")
        if not args.daemon_failure:
            active_daemons, active_ports = daemons, ports
        if any(proc.poll() is not None for proc in (sip, *active_daemons)):
            raise RuntimeError("Uma engine encerrou antes da drenagem.")
        final_stats = {port: ng.statistics(port=port) for port in active_ports}

        ng_evidence = {"before": before, "drained": drained, "controls": controls_ng,
                       "initial_stats": initial_stats, "final_stats": final_stats, "sipp_exit_codes": codes}
        if failure is not None:
            ng_evidence["daemon_failure"] = failure
        elif dtmf is not None:
            ng_evidence["rfc4733"] = dtmf
        elif lanes is None:
            ng_evidence.update(overlap=overlap, survivor=survivor)
        else:
            ng_evidence["lifecycle"] = lanes
            if inventory is not None:
                ng_evidence["administrative_inventory"] = inventory.evidence
            if cdr_evidence is not None:
                ng_evidence["cdr"] = cdr_evidence
            if console_evidence is not None:
                ng_evidence["console"] = console_evidence
        write_json(args.out / "ng.json", ng_evidence)
        marker_port, marker_payload = capture_barrier(cap, capture)
        if args.monotonic_probe:
            stop(clock_probe_process, signal.SIGINT)
            if clock_probe_process.returncode != 0:
                raise RuntimeError("O coletor monotônico terminou com erro.")
        stop(cap, signal.SIGINT)
        hold_path = None
        if hold_measurements:
            start, end = hold_measurements["start"], hold_measurements["end"]
            hold_path = args.out / "media-hold.json"
            write_json(hold_path, {"requested_seconds": args.media_hold_seconds,
                                  "wall_seconds": end["monotonic"] - start["monotonic"],
                                  "rounds": end["rounds"], "ticks_per_second": os.sysconf("SC_CLK_TCK"),
                                  "capture_monotonic": args.monotonic_probe is not None,
                                  "cpu_ticks": {name: ticks - start["cpu_ticks"][name]
                                                for name, ticks in end["cpu_ticks"].items()}})
        cap_log = (args.out / "tcpdump.log").read_text()
        if cap.returncode != 0 or re.findall(r"([0-9]+) packets dropped by kernel", cap_log) != ["0"]:
            raise RuntimeError("O tcpdump não comprovou captura sem descartes.")
        if any(code != 0 for code in codes.values()):
            raise RuntimeError(f"SIPp registrou falha de chamada ou mídia: {codes}")
        fields = ("frame.time_epoch", "ip.src", "ip.dst", "udp.srcport", "udp.dstport", "udp.payload")
        rows = command("tshark", "-n", "-r", str(capture), "-Y", "ip && udp", "-T", "fields",
                       "-E", "occurrence=f", *(part for field in fields for part in ("-e", field)))
        packets = parse_rows(rows)
        capture_tail_at = verify_capture_tail(packets, marker_port, marker_payload)
        verify_controls(packets, controls, ports)
        if fence_proof is not None:
            if read_switch(mi_server, VARIABLE) != 0:
                raise RuntimeError("a admissão reabriu antes de finalizar a drenagem")
            fence_proof["wire"] = verify_boundary(packets, ports, peers[0][0], capture_tail_at)
            write_json(args.out / "rc1-admission.json", fence_proof)
        if failure is not None:
            evidence = verify_failure(packets, failure, capture_tail_at)
            scope = "functional_daemon_failure"
        elif dtmf is not None:
            evidence = verify_dtmf(packets, dtmf, capture_tail_at)
            scope = "functional_rfc4733"
        elif lanes is None:
            evidence = verify_trace(packets, layout, overlap, survivor, dialogs=args.dialogs)
            scope = "functional_only"
        else:
            evidence = verify_lifecycle(packets, lanes, capture_tail_at)
            scope = "functional_lifecycle"
        cleanup_failed = (args.daemon_failure_mi_module is not None
                          and evidence["lost"]["sip_cleanup"]["status"] != "PASS")
        result = {"scope": scope,
                  "status": "FAIL" if cleanup_failed else "PASS", "arm": args.arm,
                  "calls": evidence, "sipp_exit_codes": codes, "capture_tail_at": capture_tail_at,
                  "hashes": {str(path): hashlib.sha256(path.read_bytes()).hexdigest()
                             for path in (config, args.out / "profile.json", args.out / "media-affinity.json",
                                          args.out / "ng.json", capture, *binaries)}}
        if args.monotonic_probe:
            auditor = Path(__file__).resolve().parents[1] / "capacity/monotonic/protocol_canary.py"
            port_args = [value for port in ports for value in ("--ng-port", str(port))]
            tie_args = ["--allow-independent-rtp-ties"] if args.allow_independent_rtp_ties else []
            report = json.loads(command(sys.executable, "-B", str(auditor), str(args.out),
                                        "--require-reinvite", *port_args, *tie_args))
            report["requested_hold_seconds"] = args.media_hold_seconds
            report_path = args.out / "protocol-clock-report.json"
            write_json(report_path, report)
            for path in (report_path, args.monotonic_probe):
                result["hashes"][str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        if hold_path is not None:
            result["hashes"][str(hold_path)] = hashlib.sha256(hold_path.read_bytes()).hexdigest()
        if args.daemon_failure_mi_module is not None:
            result["hashes"][str(cleanup_path)] = hashlib.sha256(cleanup_path.read_bytes()).hexdigest()
        if drain_proof is not None:
            path = args.out / "rc1-drain.json"
            result["hashes"][str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
        if fence_proof is not None:
            path = args.out / "rc1-admission.json"
            result["hashes"][str(path)] = hashlib.sha256(path.read_bytes()).hexdigest()
    verify_teardown(args.out, actions)
    result["teardown"] = "namespace_empty"
    temporary = args.out / "result.json.tmp"
    write_json(temporary, result)
    temporary.replace(args.out / "result.json")
    if cleanup_failed:
        raise ValueError("O diálogo SIP afetado não comprovou BYE nas duas pernas e limpeza por MI.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=ARM_NAMES, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--sipp", type=Path)
    parser.add_argument("--sipp-lib-dir", type=Path)
    parser.add_argument("--cpus", type=cpu_list, required=True)
    parser.add_argument("--gen-cpus", type=cpu_list, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--dialogs", type=int, choices=(2, 4))
    probes = parser.add_mutually_exclusive_group()
    probes.add_argument("--lifecycle", action="store_true", help="verifica CANCEL e re-INVITE em quatro trunks")
    probes.add_argument("--daemon-failure", action="store_true", help="prova falha isolada em um set do P4 2×2")
    probes.add_argument("--rfc4733", action="store_true", help="verifica eventos DTMF nas duas direções do P4 2×2")
    parser.add_argument("--inventory-cli", type=Path, help="confere o inventário do luminorctl por set no ciclo SIP")
    parser.add_argument("--inventory-agent", type=Path, help="confere o mesmo inventário na API Unix do Node Agent")
    parser.add_argument("--inventory-api", type=Path, help="confere o inventário via Management API autenticada")
    parser.add_argument("--inventory-api-credentials", type=Path,
                        help="diretório descartável com db-url, totp-key e password do bootstrap")
    parser.add_argument("--cdr-spool", type=Path, help="prova CDR com spool e PostgreSQL descartável")
    parser.add_argument("--cdr-modules", type=Path, help="diretório com os quatro módulos CDR do OpenSIPS")
    parser.add_argument("--console-web", type=Path, help="diretório estático do Console compilado")
    parser.add_argument("--console-browser", type=Path, help="sonda executável do Console com navegador")
    parser.add_argument("--console-cpu", type=int, help="CPU reservada ao navegador")
    parser.add_argument("--daemon-failure-mi-module", type=Path,
                        help="módulo mi_datagram.so para provar a limpeza B2BUA após BYE no set perdido")
    parser.add_argument("--rc1-admission-fence", action="store_true",
                        help="prova privada de concorrência no gate de admissão RC.1")
    parser.add_argument("--drain-mi-module", type=Path,
                        help="observa a drenagem SIP/NG no canário --lifecycle")
    parser.add_argument("--monotonic-probe", type=Path, help="coletor FULL_DATAGRAM para a prova de relógio")
    parser.add_argument("--media-hold-seconds", "--monotonic-hold-seconds", type=int, default=0,
                        help="tempo adicional de mídia ativa antes de CANCEL e re-INVITE")
    parser.add_argument("--allow-independent-rtp-ties", action="store_true",
                        help="registra empates sem ordem entre fluxos RTP independentes")
    parser.add_argument("--userns", action="store_true", help="cria também um namespace de usuário")
    parser.add_argument("--parent-netns", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.inventory_cli is not None and not args.lifecycle:
        parser.error("--inventory-cli exige --lifecycle")
    if args.inventory_agent is not None and (args.inventory_cli is None or not args.lifecycle):
        parser.error("--inventory-agent exige --inventory-cli e --lifecycle")
    if bool(args.inventory_api) != bool(args.inventory_api_credentials) or (
            args.inventory_api is not None and args.inventory_agent is None):
        parser.error("--inventory-api exige --inventory-agent e --inventory-api-credentials")
    if bool(args.cdr_spool) != bool(args.cdr_modules) or (args.cdr_spool is not None and args.inventory_api is None):
        parser.error("--cdr-spool exige --cdr-modules e --inventory-api")
    console_options = (args.console_web, args.console_browser, args.console_cpu)
    if any(value is not None for value in console_options) and (
            any(value is None for value in console_options) or args.inventory_api is None):
        parser.error("A prova do Console exige --console-web, --console-browser, --console-cpu e --inventory-api")
    if args.userns and (args.cdr_spool is not None or args.console_browser is not None):
        parser.error("CDR e Console exigem os UIDs dedicados do contêiner de laboratório")
    if args.rc1_admission_fence and (not args.drain_mi_module or args.arm != "4x1"):
        parser.error("--rc1-admission-fence exige a prova de drenagem no braço 4×1")
    if args.drain_mi_module and (not args.lifecycle or args.cdr_spool is not None):
        parser.error("--drain-mi-module exige --lifecycle com OpenSIPS e MI do mesmo UID")
    if args.daemon_failure_mi_module and not args.daemon_failure:
        parser.error("--daemon-failure-mi-module exige --daemon-failure")
    if args.daemon_failure:
        if args.arm != "2x2" or args.dialogs not in (None, 4):
            parser.error("--daemon-failure exige o braço 2x2 e quatro trunks")
        args.dialogs = 4
    elif args.rfc4733:
        if args.arm != "2x2" or args.dialogs not in (None, 2):
            parser.error("--rfc4733 exige o braço 2x2 e dois trunks")
        args.dialogs = 2
    elif args.lifecycle:
        if args.dialogs not in (None, 4):
            parser.error("--lifecycle exige quatro trunks")
        args.dialogs = 4
    elif args.sipp is None:
        parser.error("--sipp é obrigatório para o ensaio Bridge SIPp")
    if args.monotonic_probe and (not args.lifecycle or args.userns):
        parser.error("--monotonic-probe exige --lifecycle e capacidades de captura da bancada")
    if not 0 <= args.media_hold_seconds <= 100 or (args.media_hold_seconds and not args.lifecycle):
        parser.error("--media-hold-seconds aceita de 0 a 100 com --lifecycle")
    if args.allow_independent_rtp_ties and not args.monotonic_probe:
        parser.error("--allow-independent-rtp-ties exige --monotonic-probe")
    if args.monotonic_probe:
        args.monotonic_probe = args.monotonic_probe.resolve()
    for item in ("runtime", "sipp", "sipp_lib_dir", "out", "daemon_failure_mi_module", "drain_mi_module", "inventory_cli", "inventory_agent",
                 "inventory_api", "inventory_api_credentials", "cdr_spool", "cdr_modules",
                 "console_web", "console_browser"):
        value = getattr(args, item)
        if value is not None:
            setattr(args, item, value.resolve())
    if sys.platform != "linux":
        parser.exit(1, "A prova ativa requer Linux e unshare.\n")
    try:
        if args.parent_netns is None:
            unshare = shutil.which("unshare")
            if not unshare:
                raise ValueError("O util-linux unshare está ausente.")
            user_ns = ["--user", "--map-root-user"] if args.userns else []
            os.execv(unshare, [unshare, *user_ns, "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
                               sys.executable, "-B", str(Path(__file__).resolve()), *sys.argv[1:],
                               "--parent-netns", os.readlink("/proc/self/ns/net")])
        if os.getpid() != 1 or os.readlink("/proc/self/ns/net") == args.parent_netns:
            raise ValueError("A execução precisa ocorrer sob o unshare do launcher.")
        signal.signal(signal.SIGTERM, interrupted)
        run(args, args.cpus, args.gen_cpus)
    except (AssertionError, ValueError, RuntimeError, OSError, subprocess.SubprocessError) as error:
        parser.exit(1, f"FAIL {error}\n")


def interrupted(signum, frame):
    raise RuntimeError("Prova interrompida.")


if __name__ == "__main__":
    main()
