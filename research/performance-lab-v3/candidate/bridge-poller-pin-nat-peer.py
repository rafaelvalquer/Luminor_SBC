"""Adapt the existing P2 NAT lab to verify the candidate's two poller masks."""

from hashlib import file_digest
import importlib.util
import json
import os
from pathlib import Path
import sys

from experiment import pin_bridge_media_pollers, poller_snapshot
from system_sampler import process_start_ticks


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
    path.with_name(f"pollers-{stage}.json").write_text(json.dumps(evidence, indent=2) + "\n")


def launch(repo):
    path = repo / "lab/run-p0-sbc.py"
    # The P0 fixture imports its siblings by name.
    sys.path.insert(0, str(path.parent))
    spec = importlib.util.spec_from_file_location("p0_nat", path)
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    cpus = tuple(map(int, os.environ["LUMINOR_NAT_POLLER_CPUS"].split(",")))
    if cpus not in ((16, 18), (20, 22)):
        raise ValueError("Máscara fora do braço Bridge 2×2")
    runtime = Path(os.environ["LUMINOR_NAT_RUNTIME"])
    wrappers = Path(os.environ["LUMINOR_NAT_WRAPPERS"])
    binary = runtime / "bin/rtpengine"
    checksum = digest(binary)
    if checksum != "702e6f7fd98f1827bcea8fa7256316cd95bd05b7c9be1dbebc9282506a0356f8":
        raise ValueError("RTPengine divergente do candidato Bridge")
    start_engine, wait_media = fixture.start_engine, fixture.wait_for_media
    evidence_path = Path.cwd() / "pollers-start.json"

    def start(stack, command, log, namespace=None):
        if log.name == "rtpengine.log":
            if namespace is not None or not command[-1].endswith("/rtpengine.conf"):
                raise ValueError("O NAT com afinidade exige a fixture P2 isolada")
            command = ["taskset", "-c", ",".join(map(str, cpus)), str(wrappers / "rtpengine"),
                       f"--config-file={command[-1]}", "--foreground", "--log-stderr",
                       "--nftables-chain=", "--table=-1", "--num-threads=2"]
        return start_engine(stack, command, log, namespace)

    def ready(proc):
        wait_media(proc)
        start_ticks = process_start_ticks(proc.pid)
        if start_ticks is None or digest(Path(f"/proc/{proc.pid}/exe")) != checksum:
            raise ValueError("RTPengine efetivo diverge do candidato")
        post = pin_bridge_media_pollers(proc.pid, start_ticks, cpus, poller_snapshot(proc.pid))
        evidence = {"rtpengine_sha256": checksum, "cpus": cpus, "pid": proc.pid,
                    "start_ticks": start_ticks, "pollers": post["pollers"]}
        evidence_path.write_text(json.dumps(evidence, indent=2) + "\n")

    fixture.start_engine = start
    fixture.wait_for_media = ready
    sys.argv = [str(path), *sys.argv[2:]]
    return fixture.main()


if __name__ == "__main__":
    if sys.argv[1] == "--verify":
        verify(Path(sys.argv[2]), sys.argv[3])
    else:
        sys.exit(launch(Path(sys.argv[1])))
