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
ZIP_CPU = 10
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


def verify_cpu_topology(groups, destination):
    cpuset = Path("/sys/fs/cgroup/cpuset.cpus.effective").read_text().strip()
    ranges = [part.split("-") for part in cpuset.split(",")]
    topology = {}
    for role, cpus in groups.items():
        for cpu in cpus:
            if cpu in topology or not any(int(part[0]) <= cpu <= int(part[-1]) for part in ranges):
                raise SystemExit(f"CPU {cpu} duplicada na bancada ou fora do cpuset {cpuset}.")
            root = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology")
            topology[cpu] = {"role": role, "smt": (root / "thread_siblings_list").read_text().strip(),
                             "core": int((root / "core_id").read_text()),
                             "package": int((root / "physical_package_id").read_text())}
    if len({entry["smt"] for entry in topology.values()}) != len(topology):
        raise SystemExit("As CPUs do SBC, do gerador e da captura devem estar em grupos SMT distintos.")
    with destination.open("x") as output:
        json.dump({"cpuset": cpuset, "cpus": topology}, output, indent=2)
        output.write("\n")


def verify_recorder_resources(calls, window, directory, compressed):
    mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    mountpoint = directory.parent if compressed else directory
    if not any(line.split()[4] == str(mountpoint) and (
            compressed or line.split(" - ", 1)[1].split()[0] == "ext4") for line in mounts):
        raise SystemExit(f"A captura exige uma montagem dedicada em {mountpoint}.")
    if compressed:
        directory.mkdir(exist_ok=False)
    if any(directory.iterdir()):
        raise SystemExit(f"O diretório {directory} precisa estar vazio.")
    reserve = calls * 200 * (window + 2 * ((calls + 9) // 10) + 60) * 112
    if shutil.disk_usage(directory).free < reserve:
        raise SystemExit(f"A captura precisa de pelo menos {reserve} bytes livres em {directory}.")


@contextmanager
def capture_process(argv, log, pcap, compressed):
    env = dict(os.environ, LC_ALL="C")
    if not compressed:
        process = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=log, env=env)
        yield process, None
        return
    with pcap.open("xb") as output:
        process = subprocess.Popen(argv, stdout=subprocess.PIPE, stderr=log, env=env)
        try:
            compressor = subprocess.Popen(
                ["taskset", "-c", str(ZIP_CPU), "gzip", "-1", "-n"],
                stdin=process.stdout, stdout=output, stderr=log, env=env,
            )
        except BaseException:
            process.kill()
            process.wait()
            raise
        finally:
            process.stdout.close()
        try:
            yield process, compressor
        finally:
            try:
                code = compressor.wait(timeout=30)
            except subprocess.TimeoutExpired:
                compressor.kill()
                compressor.wait()
                raise RuntimeError("O compressor de cabeçalhos não drenou em 30 segundos.") from None
            if code:
                raise RuntimeError(f"O compressor de cabeçalhos terminou com código {code}.")


def process_cpu_seconds(process):
    if process is None:
        return None
    try:
        fields = Path(f"/proc/{process.pid}/stat").read_text().rpartition(") ")[2].split()
    except FileNotFoundError:
        return None
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


@contextmanager
def record_wire(calls, window, compressed, topology_sha256):
    directory = Path("/evidence/wire") if compressed else WIRE
    verify_recorder_resources(calls, window, directory, compressed)
    pcap = directory / (CAPTURE + ".gz" if compressed else CAPTURE)
    log_path = directory / LOG
    argv = ["taskset", "-c", str(WIRE_CPU), "tcpdump", "-ni", "lo", "-Z", "root",
            "-B", "8192", "-s", "96", "-w", "-" if compressed else str(pcap), FILTER]
    started = ended = cpu_seconds = zip_cpu_seconds = None
    with log_path.open("xb") as log, capture_process(argv, log, pcap, compressed) as (process, compressor):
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
                cpu_seconds = process_cpu_seconds(process)
                zip_cpu_seconds = process_cpu_seconds(compressor)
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
    metadata = directory / "recorder.json"
    metadata.write_text(json.dumps({
        "schema": 1, "cpu": WIRE_CPU, "snaplen": 96, "filter": FILTER, "argv": argv,
        "started_epoch": started, "ended_epoch": ended,
        "cpu_seconds_before_sigint": cpu_seconds, "pcap_bytes": pcap.stat().st_size,
        "format": "gzip" if compressed else "raw", "compression_cpu": ZIP_CPU if compressed else None,
        "compression_cpu_seconds_before_sigint": zip_cpu_seconds,
        "cpu_topology_sha256": topology_sha256,
    }, indent=2) + "\n")
    with (directory / "manifest.sha256").open("x") as manifest:
        for path in (pcap, log_path, metadata):
            with path.open("rb") as source:
                manifest.write(f"{file_digest(source, 'sha256').hexdigest()}  {path.name}\n")


def main():
    sys.argv = sys.argv[1:]
    sys.path.insert(0, str(Path(sys.argv[0]).parent))
    from scenarios import P4_CODEC_BY_MODE

    recorder = nullcontext()
    groups = {role: [int(cpu) for cpu in sys.argv[sys.argv.index(f"--{role}-cpus") + 1].split(",")]
              for role in ("sbc", "gen")}
    groups["sip_capture"] = [int(sys.argv[sys.argv.index("--tcpdump-cpu") + 1])]
    wire_enabled = os.environ.get("LUMINOR_DOCKER_WIRE", "0")
    if wire_enabled not in {"0", "1"}:
        raise SystemExit("LUMINOR_DOCKER_WIRE aceita 0 ou 1.")
    if wire_enabled == "1":
        if sys.argv[sys.argv.index("--mode") + 1] not in P4_CODEC_BY_MODE:
            raise SystemExit("A captura contínua exige um perfil P4 sem transcodificação.")
        calls = int(sys.argv[sys.argv.index("--calls") + 1])
        window = int(sys.argv[sys.argv.index("--window") + 1])
        wire_format = os.environ.get("LUMINOR_DOCKER_WIRE_FORMAT", "raw")
        if wire_format not in {"raw", "gzip"}:
            raise SystemExit("LUMINOR_DOCKER_WIRE_FORMAT aceita raw ou gzip.")
        groups["rtp_capture"] = [WIRE_CPU]
        if wire_format == "gzip":
            groups["compression"] = [ZIP_CPU]
    topology = Path("/evidence/cpu-topology.json")
    verify_cpu_topology(groups, topology)
    if wire_enabled == "1":
        with topology.open("rb") as source:
            topology_sha256 = file_digest(source, "sha256").hexdigest()
        recorder = record_wire(calls, window, wire_format == "gzip", topology_sha256)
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
