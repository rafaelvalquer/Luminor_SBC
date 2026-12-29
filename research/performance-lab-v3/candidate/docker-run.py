"""Run the isolated Docker generator and optionally record RTP headers."""

from contextlib import contextmanager, nullcontext
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import signal
import socket
import subprocess
import sys
import time

from docker_clock import CPU as CLOCK_CPU, ready, record_control

WIRE = Path("/wire")
WIRE_CPU = 12
ZIP_CPU = 10
MARKER_PORT = 31998
CAPTURE = "rtp-headers.pcap"
LOG = "rtp-headers.log"
PASSIVE_CLOCK_PROFILE = "passive-c2000"
FILTER = (
    "udp and ((((src host 192.168.56.20 and dst net 192.168.56.0/24)"
    " or (dst host 192.168.56.20 and src net 192.168.56.0/24)) and not port 5060)"
    " or (host 127.0.0.1 and dst port 31998))"
)


def marker(kind):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as peer:
        peer.sendto(f"LUMINOR-P4-WIRE-{kind}".encode(), ("127.0.0.1", MARKER_PORT))


def verify_recorder_resources(calls, window, directory, compressed, clock_enabled):
    mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    mountpoint = directory.parent if compressed else directory
    if not any(line.split()[4] == str(mountpoint) and (
            compressed or line.split(" - ", 1)[1].split()[0] == "ext4") for line in mounts):
        raise SystemExit(f"A captura exige uma montagem dedicada em {mountpoint}.")
    if compressed:
        directory.mkdir(exist_ok=False)
    if any(directory.iterdir()):
        raise SystemExit(f"O diretório {directory} precisa estar vazio.")
    cpuset = Path("/sys/fs/cgroup/cpuset.cpus.effective").read_text().strip()
    ranges = [part.split("-") for part in cpuset.split(",")]
    recorder_cpus = (WIRE_CPU, ZIP_CPU) if compressed else (WIRE_CPU,)
    if clock_enabled:
        recorder_cpus += (CLOCK_CPU,)
    if not all(any(int(bounds[0]) <= cpu <= int(bounds[-1]) for bounds in ranges) for cpu in recorder_cpus):
        raise SystemExit("As CPUs da captura precisam integrar o cpuset do contêiner.")
    def sibling(cpu):
        path = Path(f"/sys/devices/system/cpu/cpu{cpu}/topology/thread_siblings_list")
        return path.read_text().strip()

    if len({sibling(cpu) for cpu in (*recorder_cpus, 14, 16, 18, 20, 22, 24, 26, 28, 30)}) != len(recorder_cpus) + 9:
        raise SystemExit("As CPUs da captura e da bancada precisam estar em núcleos SMT distintos.")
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
def record_wire(calls, window, compressed, clock_enabled=False, buffer_kib=8192):
    directory = Path("/evidence/wire") if compressed else WIRE
    verify_recorder_resources(calls, window, directory, compressed, clock_enabled)
    pcap = directory / (CAPTURE + ".gz" if compressed else CAPTURE)
    log_path = directory / LOG
    argv = ["taskset", "-c", str(WIRE_CPU), "tcpdump", "-ni", "lo", "-Z", "root",
            "-B", str(buffer_kib), "-s", "96", "-w", "-" if compressed else str(pcap), FILTER]
    outcome = {"complete": False}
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
            yield outcome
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
    outcome["complete"] = (returncode == 0 and ended is not None
                           and b"0 packets dropped by kernel" in log_path.read_bytes().splitlines())
    metadata = directory / "recorder.json"
    metadata.write_text(json.dumps({
        "schema": 1, "cpu": WIRE_CPU, "snaplen": 96, "filter": FILTER, "argv": argv,
        "started_epoch": started, "ended_epoch": ended,
        "capture_complete": outcome["complete"], "tcpdump_exit_code": returncode,
        "cpu_seconds_before_sigint": cpu_seconds, "pcap_bytes": pcap.stat().st_size,
        "format": "gzip" if compressed else "raw", "compression_cpu": ZIP_CPU if compressed else None,
        "compression_cpu_seconds_before_sigint": zip_cpu_seconds,
    }, indent=2) + "\n")
    with (directory / "manifest.sha256").open("x") as manifest:
        for path in (pcap, log_path, metadata):
            with path.open("rb") as source:
                manifest.write(f"{file_digest(source, 'sha256').hexdigest()}  {path.name}\n")


@contextmanager
def record_ng_diagnostic(instances):
    destination = Path("/evidence/ng-diagnostic.jsonl")
    with destination.open("xb") as output:
        process = subprocess.Popen(
            ["taskset", "-c", "6", sys.executable, "-B", str(Path(__file__).with_name("ng_probe.py")),
             "--instances", str(instances)],
            stdout=output,
        )
        try:
            ready(process, destination, b'{"kind": "start"')
            yield
        finally:
            early = process.poll() is not None
            if not early:
                process.terminate()
            try:
                status = process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise RuntimeError("A sonda NG excedeu o prazo de encerramento.") from None
            if early or status:
                raise RuntimeError(f"A sonda NG ficou incompleta, código de saída {status}.")
            # Give both live collectors time to flush the last loopback replies.
            time.sleep(0.25)


def validate_passive_clock_profile(argv, clock_enabled, ng_enabled, sched_profile):
    values = {
        "--machine": "ryzen-wsl2-native",
        "--mode": "passthrough_g729",
        "--calls": "2000",
        "--window": "300",
        "--caps": "10",
        "--p4-instances": "4",
        "--shards": "4",
        "--p4-cdr-nice": "5",
        "--p4-rc1-mi-module": "/scratch/mi_datagram.so",
        "--capture": "sip",
        "--rtp-capture": "sample",
        "--rtp-sample-packets": "2000000",
        "--rtp-sample-count": "3",
        "--rtp-sample-seconds": "1.2",
    }
    flags = {
        "--p4-full-services", "--p4-rc1-ports", "--p4-rtp-quiet", "--p4-sample-guard",
        "--keep-full-pcap", "--strict-measurement", "--exploration",
    }
    scheduler_options = {
        "--bridge-engine-sched", "--bridge-sched-rtp-sample", "--bridge-sched-cpu-occupancy",
        "--bridge-sched-buffer-kib",
    }
    excluded = {
        "--sip-process-order", "--bridge-sched-slice", "--p4-rotate-relay-cpus",
        "--bridge-udp-stage-so", "--bridge-udp-stage-records", "--p4-native-selection",
        "--p4-port-reserve-pct", "--repeat",
    }
    if sched_profile:
        excluded.add("--sample-sipp-tasks")
        values.update({"--bridge-sched-rtp-sample": "1", "--bridge-sched-buffer-kib": "8192",
                       "--sbc-cpus": "16,18,20,22", "--gen-cpus": "24,26,28,30", "--tcpdump-cpu": "14",
                       "--settle": "5"})
        flags.update({"--bridge-engine-sched", "--bridge-sched-cpu-occupancy"})
    else:
        excluded |= scheduler_options
    required = values.keys() | flags
    guarded = required | excluded
    options = [argument.partition("=")[0] for argument in argv if argument.startswith("--")]
    arguments = dict(zip(argv, argv[1:]))
    if (
        clock_enabled != "1" or ng_enabled != "0"
        or os.environ.get("LUMINOR_DOCKER_WIRE") != "1"
        or os.environ.get("LUMINOR_DOCKER_WIRE_FORMAT") != "gzip"
        or os.environ.get("LUMINOR_DOCKER_WIRE_BUFFER_KIB") != "131072"
        or any(options.count(option) != 1 or option not in argv for option in required)
        or any(
            any(name.startswith(option) for name in guarded)
            for option in options if option not in required
        )
        or any(arguments.get(option) != value for option, value in values.items())
    ):
        raise SystemExit("O tap passivo exige o perfil nativo G.729 RC.1 c2000/300 s selado.")
    if sched_profile:
        start = argv.index("--bridge-engine-sched") + 1
        trace_args = argv[start:start + 3]
        if (len(trace_args) != 3 or trace_args[:2] != ["/clock-bin/tracefs", "/clock-bin/trace-tid"]
                or re.fullmatch(r"luminor_bridge_[0-9a-f]{12}", trace_args[2]) is None):
            raise SystemExit("O tracefs G.729 c2000 exige montagem privada e calibração de TIDs.")


def main():
    sys.argv = sys.argv[1:]
    sys.path.insert(0, str(Path(sys.argv[0]).parent))
    from scenarios import P4_CODEC_BY_MODE

    recorder = nullcontext()
    clock = nullcontext()
    ng_diagnostic = nullcontext()
    ng_enabled = os.environ.get("LUMINOR_DOCKER_NG_DIAGNOSTIC", "0")
    if ng_enabled not in {"0", "1"}:
        raise SystemExit("LUMINOR_DOCKER_NG_DIAGNOSTIC aceita 0 ou 1.")
    clock_enabled = os.environ.get("LUMINOR_DOCKER_CLOCK_CONTROL", "0")
    early_ingress = os.environ.get("LUMINOR_DOCKER_CLOCK_EARLY_INGRESS", "0")
    sched_profile = os.environ.get("LUMINOR_DOCKER_SCHED_PROFILE", "")
    if sched_profile and (sched_profile != "g729-c2000" or early_ingress != PASSIVE_CLOCK_PROFILE):
        raise SystemExit("O tracefs G.729 c2000 exige o tap passivo nativo selado.")
    if early_ingress == PASSIVE_CLOCK_PROFILE:
        validate_passive_clock_profile(sys.argv[1:], clock_enabled, ng_enabled, sched_profile)
    elif early_ingress not in {"0", "1"} or (early_ingress == "1" and (
            clock_enabled != "1" or ng_enabled != "0" or "--sip-process-order" not in sys.argv
            or sys.argv[sys.argv.index("--mode") + 1] != "passthrough_g729"
            or sys.argv[sys.argv.index("--machine") + 1] != "ryzen-wsl2-native"
            or "--p4-rc1-mi-module" not in sys.argv or "--p4-rc1-ports" not in sys.argv
            or "--p4-full-services" not in sys.argv)):
        raise SystemExit("Tap antecipado exige o diagnóstico G.729 RC.1 selado e a captura de controle.")
    wire_enabled = os.environ.get("LUMINOR_DOCKER_WIRE", "0")
    if wire_enabled not in {"0", "1"}:
        raise SystemExit("LUMINOR_DOCKER_WIRE aceita 0 ou 1.")
    if clock_enabled not in {"0", "1"} or (clock_enabled == "1" and wire_enabled != "1"):
        raise SystemExit("O sidecar de relógio aceita 0 ou 1 e precisa da captura contínua de referência.")
    if wire_enabled == "1":
        if sys.argv[sys.argv.index("--mode") + 1] not in P4_CODEC_BY_MODE:
            raise SystemExit("A captura contínua exige um perfil P4 sem transcodificação.")
        calls = int(sys.argv[sys.argv.index("--calls") + 1])
        window = int(sys.argv[sys.argv.index("--window") + 1])
        wire_format = os.environ.get("LUMINOR_DOCKER_WIRE_FORMAT", "raw")
        if wire_format not in {"raw", "gzip"}:
            raise SystemExit("LUMINOR_DOCKER_WIRE_FORMAT aceita raw ou gzip.")
        buffer_value = os.environ.get("LUMINOR_DOCKER_WIRE_BUFFER_KIB", "8192")
        if not (buffer_value.isascii() and buffer_value.isdecimal() and len(buffer_value) <= 6
                and 8192 <= int(buffer_value) <= 131072):
            raise SystemExit("LUMINOR_DOCKER_WIRE_BUFFER_KIB aceita inteiros de 8192 a 131072.")
        if clock_enabled == "1":
            instances = int(sys.argv[sys.argv.index("--p4-instances") + 1])
            if early_ingress == "1" and (
                    (calls, window, instances) != (32, 30, 4)
                    or sys.argv[sys.argv.index("--caps") + 1] != "10"
                    or sys.argv[sys.argv.index("--shards") + 1] != "4"
                    or sys.argv[sys.argv.index("--p4-cdr-nice") + 1] != "5"):
                raise SystemExit("Tap antecipado exige c32/30 s a 10 CAPS, quatro instâncias e CDR nice 5.")
            clock = record_control(instances, MARKER_PORT, immediate=ng_enabled == "1",
                                   early_ingress=early_ingress != "0")
        recorder = record_wire(calls, window, wire_format == "gzip", clock_enabled == "1", int(buffer_value))
    if ng_enabled == "1":
        if (clock_enabled != "1" or os.environ.get("LUMINOR_DOCKER_P4_FULL") != "1"
                or sys.argv[sys.argv.index("--mode") + 1] != "bridge"
                or int(sys.argv[sys.argv.index("--caps") + 1]) != 10
                or not 8 <= calls <= 752 or not 30 <= window <= 120):
            raise SystemExit("A sonda exige Bridge P4 completo, sidecar, 10 CAPS, até c752 e até 120 s.")
        ng_diagnostic = record_ng_diagnostic(instances)
    exit_status = None
    trial_metadata = {"CLOCK_CONTROL_PROFILE": early_ingress} if early_ingress == PASSIVE_CLOCK_PROFILE else None
    if sched_profile:
        trial_metadata["SCHED_DIAGNOSTIC_PROFILE"] = sched_profile
    try:
        with clock, recorder as wire, ng_diagnostic:
            try:
                runpy.run_path(sys.argv[0], init_globals=trial_metadata, run_name="__main__")
            except SystemExit as exc:
                exit_status = exc.code
        if wire is not None and not wire["complete"]:
            raise RuntimeError("Captura RTP contínua com erro, descartes ou encerramento incompleto.")
    finally:
        scratch = Path("/scratch/bridge")
        if scratch.is_dir():
            shutil.copytree(scratch, "/evidence/bridge")
    raise SystemExit(exit_status)


if __name__ == "__main__":
    main()
