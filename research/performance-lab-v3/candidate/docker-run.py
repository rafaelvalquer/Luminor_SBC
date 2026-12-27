"""Run the isolated Docker generator and optionally record RTP headers."""

from contextlib import contextmanager, nullcontext
from hashlib import file_digest
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import socket
import subprocess
import sys
import time


WIRE = Path("/wire")
WIRE_CPU = 12
MARKER_PORT = 31998
CAPTURE = "rtp-headers.pcap"
LOG = "rtp-headers.log"
FILTER = (
    "udp and ((((src host 192.168.56.20 and dst net 192.168.56.0/24)"
    " or (dst host 192.168.56.20 and src net 192.168.56.0/24)) and not port 5060)"
    " or (host 127.0.0.1 and dst port 31998))"
)


def marker(kind):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        peer.sendto(f"LUMINOR-P4-WIRE-{kind}".encode(), ("127.0.0.1", MARKER_PORT))


def verify_recorder_resources(calls, window):
    mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    if not any(line.split()[4] == str(WIRE)
               and line.split(" - ", 1)[1].split()[0] == "ext4" for line in mounts):
        raise SystemExit("A captura contínua exige uma montagem Linux ext4 dedicada em /wire.")
    if any(WIRE.iterdir()):
        raise SystemExit("A montagem /wire precisa estar vazia.")
    cpuset = Path("/sys/fs/cgroup/cpuset.cpus.effective").read_text().strip()
    ranges = [part.split("-") for part in cpuset.split(",")]
    if not any(int(bounds[0]) <= WIRE_CPU <= int(bounds[-1]) for bounds in ranges):
        raise SystemExit("A CPU 12 da captura contínua precisa integrar o cpuset do contêiner.")
    def sibling(cpu):
        path = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
        return path.read_text().strip()

    if sibling(WIRE_CPU) in {sibling(cpu) for cpu in (14, 16, 18, 20, 22, 24, 26, 28, 30)}:
        raise SystemExit("A CPU 12 compartilha um núcleo SMT com a bancada.")
    reserve = calls * 200 * (window + 2 * ((calls + 9) // 10) + 60) * 112
    if shutil.disk_usage(WIRE).free < reserve:
        raise SystemExit(f"A montagem /wire precisa de pelo menos {reserve} bytes livres.")


@contextmanager
def record_wire(calls, window):
    verify_recorder_resources(calls, window)
    pcap = WIRE / CAPTURE
    log_path = WIRE / LOG
    argv = ["taskset", "-c", str(WIRE_CPU), "tcpdump", "-ni", "lo", "-Z", "root",
            "-B", "8192", "-s", "96", "-w", str(pcap), FILTER]
    started = ended = cpu_seconds = None
    with log_path.open("xb") as log:
        process = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=log, env=dict(os.environ, LC_ALL="C"))
        try:
            deadline = time.monotonic() + 10
            while b"listening on lo" not in log_path.read_bytes():
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("O gravador de cabeçalhos não iniciou.")
                time.sleep(0.05)
            started = time.time()
            marker("BEGIN")
            yield
        finally:
            if started is not None and process.poll() is None:
                marker("END")
                time.sleep(1.1)
                ended = time.time()
                stat = Path(f"/proc/{process.pid}/stat")
                try:
                    fields = stat.read_text().rpartition(") ")[2].split()
                except FileNotFoundError:
                    fields = []
                if len(fields) > 12:
                    cpu_seconds = (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
            try:
                returncode = process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise RuntimeError("O gravador de cabeçalhos não drenou em 10 segundos.") from None
    if returncode or ended is None or b"0 packets dropped by kernel" not in log_path.read_bytes().splitlines():
        raise RuntimeError("Captura RTP contínua com erro, descartes ou encerramento incompleto.")
    metadata = WIRE / "recorder.json"
    metadata.write_text(json.dumps({
        "schema": 1, "cpu": WIRE_CPU, "snaplen": 96, "filter": FILTER, "argv": argv,
        "started_epoch": started, "ended_epoch": ended,
        "cpu_seconds_before_sigint": cpu_seconds, "pcap_bytes": pcap.stat().st_size,
    }, indent=2) + "\n")
    with (WIRE / "manifest.sha256").open("x") as manifest:
        for path in (pcap, log_path, metadata):
            with path.open("rb") as source:
                manifest.write(f"{file_digest(source, 'sha256').hexdigest()}  {path.name}\n")


def main():
    sys.argv = sys.argv[1:]
    sys.path.insert(0, str(Path(sys.argv[0]).parent))
    recorder = nullcontext()
    wire_enabled = os.environ.get("LUMINOR_DOCKER_WIRE", "0")
    if wire_enabled not in {"0", "1"}:
        raise SystemExit("LUMINOR_DOCKER_WIRE aceita 0 ou 1.")
    if wire_enabled == "1":
        if sys.argv[sys.argv.index("--mode") + 1] != "bridge":
            raise SystemExit("A captura contínua está disponível somente para Bridge.")
        calls = int(sys.argv[sys.argv.index("--calls") + 1])
        window = int(sys.argv[sys.argv.index("--window") + 1])
        recorder = record_wire(calls, window)
    exit_status = None
    try:
        with recorder:
            try:
                runpy.run_path(sys.argv[0], run_name="__main__")
            except SystemExit as exc:
                exit_status = exc.code
    finally:
        scratch = Path("/scratch/bridge")
        if scratch.is_dir():
            shutil.copytree(scratch, "/evidence/bridge")
    raise SystemExit(exit_status)


if __name__ == "__main__":
    main()
