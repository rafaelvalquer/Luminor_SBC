"""Adapt the existing P2 NAT lab to verify the candidate's two poller masks."""

from hashlib import file_digest
import importlib.util
import json
import os
import subprocess
from pathlib import Path
import sys

from bridge_config import Daemon, bridge_profile, render_sets
from experiment import ng, pin_bridge_media_pollers, poller_snapshot, wait_ping
from system_sampler import process_start_ticks


DUAL = (
    Daemon(50, 22250, 32000, 34499, (16, 18)),
    Daemon(51, 22251, 34500, 36999, (20, 22)),
)


def prepare_dual(repo, directory):
    profile = bridge_profile((
        ("192.168.56.10", "192.168.56.30", "7000"),
        ("192.168.56.11", "192.168.56.31", "7001"),
    ))
    second_ingress, = (trunk for trunk in profile["trunks"] if trunk["id"] == "pbx_1")
    second_ingress["port"] = 5060 if os.environ.get("LUMINOR_NAT_RPORT") == "1" else 5064
    source = directory / "nat-trunks.json"
    source.write_text(json.dumps(profile, indent=2) + "\n")
    cfg = directory / "nat-compiled.cfg"
    subprocess.run([sys.executable, str(repo / "engines/opensips/compile-trunks.py"), str(source), "--out", str(cfg)],
                   check=True)
    (directory / "opensips.cfg").write_text(render_sets(cfg.read_text(), DUAL, {"pbx_0": 50, "pbx_1": 51}))


def verify_inventory(repo, stage, out):
    sys.path.insert(0, str(repo / "lab"))
    from rtpengine_ng import summarize_session

    sessions = []
    for daemon in DUAL:
        port = daemon.ng_port
        evidence_path = Path(f"pollers-{port}-start.json")
        verify(evidence_path, stage)
        observed = ng.list_calls(port=port, limit=8)
        expected = 1 if stage == "active" else 0
        if observed["limit_reached"] or observed["count"] != expected:
            raise ValueError(f"Inventário NG {port} divergiu durante {stage}")
        if expected:
            call_id, = observed["calls"]
            reply = summarize_session(ng.query(call_id, port=port), call_id)
            streams = [row for row in reply["streams"] if row["rtp"] is True]
            if len(streams) != 2 or not all(
                row["forwarding"] == "USERSPACE" and daemon.port_min <= row["local_port"] <= daemon.port_max
                for row in streams
            ):
                raise ValueError(f"Fluxos NAT da NG {port} divergem do set")
            sessions.append({"ng": port, "call_id": call_id, "streams": streams})
    if stage == "active" and len({row["call_id"] for row in sessions}) != 2:
        raise ValueError("Chamadas NAT compartilharam o mesmo Call-ID NG")
    out.write_text(json.dumps(sessions, indent=2) + "\n")


def digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def verify(path, stage):
    evidence = json.loads(path.read_bytes())
    pid = evidence["pid"]
    if process_start_ticks(pid) != evidence["start_ticks"]:
        raise RuntimeError("O processo de mídia mudou durante o canário")
    if digest(Path(f"/proc/{pid}/exe")) != evidence["rtpengine_sha256"]:
        raise RuntimeError("O binário de mídia mudou durante o canário")
    current = poller_snapshot(pid)
    if current["pollers"] != evidence["pollers"] or current["io_uring_fds"]:
        raise RuntimeError("A topologia efetiva mudou durante o canário NAT")
    if any(thread["cpus"] != evidence["cpus"] for thread in current["auxiliary_threads"]):
        raise RuntimeError("Afinidade auxiliar divergente no canário NAT")
    path.with_name(path.name.replace("start.json", f"{stage}.json")).write_text(json.dumps(evidence, indent=2) + "\n")


def launch(repo):
    path = repo / "lab/run-p0-sbc.py"
    # The P0 fixture imports its siblings by name.
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("p0_nat", path)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    dual = os.environ.get("LUMINOR_NAT_DUAL") == "1"
    if dual:
        layout = DUAL
        fixture.rtpengine_ng.NG_PORT = layout[0].ng_port
    else:
        cpus = tuple(map(int, os.environ["LUMINOR_NAT_POLLER_CPUS"].split(",")))
        if cpus not in ((16, 18), (20, 22)):
            raise ValueError("Máscara fora do braço Bridge 2×2")
        layout = (Daemon(0, 2223, 20000, 20199, cpus),)
    runtime = Path(os.environ["LUMINOR_NAT_RUNTIME"])
    wrappers = Path(os.environ["LUMINOR_NAT_WRAPPERS"])
    binary = runtime / "bin/rtpengine"
    checksum = digest(binary)
    if checksum != "702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8":
        raise ValueError("RTPengine divergente do candidato Bridge")
    start_engine, wait_media = fixture.start_engine, fixture.wait_for_media
    processes = []

    def start(stack, command, log, namespace=None):
        if log.name != "rtpengine.log":
            return start_engine(stack, command, log, namespace)
        if namespace is not None or not command[-1].endswith("/rtpengine.conf"):
            raise ValueError("O NAT com afinidade exige a fixture P2 isolada")
        for daemon in layout:
            if dual:
                settings = ["--config-file=none", "--interface=192.168.56.20",
                            f"--listen-ng=127.0.0.1:{daemon.ng_port}", f"--port-min={daemon.port_min}",
                            f"--port-max={daemon.port_max}", "--delete-delay=0"]
            else:
                settings = [f"--config-file={command[-1]}"]
            argv = ["taskset", "-c", ",".join(map(str, daemon.cpus)), str(wrappers / "rtpengine"),
                    *settings, "--foreground", "--log-stderr", "--nftables-chain=", "--table=-1", "--num-threads=2"]
            log_path = log.with_name(f"rtpengine-{daemon.ng_port}.log") if dual else log
            processes.append(start_engine(stack, argv, log_path, namespace))
        return processes[0]

    def ready(first):
        for daemon, proc in zip(layout, processes, strict=True):
            if dual:
                wait_ping(daemon.ng_port, proc)
            else:
                wait_media(first)
            start_ticks = process_start_ticks(proc.pid)
            if start_ticks is None or digest(Path(f"/proc/{proc.pid}/exe")) != checksum:
                raise ValueError("RTPengine efetivo diverge do candidato")
            post = pin_bridge_media_pollers(proc.pid, start_ticks, daemon.cpus, poller_snapshot(proc.pid))
            evidence = {"rtpengine_sha256": checksum, "cpus": daemon.cpus, "pid": proc.pid,
                        "start_ticks": start_ticks, "pollers": post["pollers"]}
            name = f"pollers-{daemon.ng_port}-start.json" if dual else "pollers-start.json"
            Path(name).write_text(json.dumps(evidence, indent=2) + "\n")

    fixture.start_engine = start
    fixture.wait_for_media = ready
    sys.argv = [str(path), *sys.argv[2:]]
    return fixture.main()


if __name__ == "__main__":
    if sys.argv[1] == "--verify":
        verify(Path(sys.argv[2]), sys.argv[3])
    elif sys.argv[1] == "--prepare-dual":
        prepare_dual(Path(sys.argv[2]), Path(sys.argv[3]))
    elif sys.argv[1] == "--inventory":
        verify_inventory(Path(sys.argv[2]), sys.argv[3], Path(sys.argv[4]))
    else:
        sys.exit(launch(Path(sys.argv[1])))
