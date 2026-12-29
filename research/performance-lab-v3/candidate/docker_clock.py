"""Sidecar experimental de relógio para a sinalização do contêiner."""

from contextlib import contextmanager
from hashlib import file_digest
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time


SOURCE = Path(__file__).resolve().parents[1] / "capacity/monotonic"
CPU = 8
IMMEDIATE_BUFFER_KIB = 16_384
DESTINATION = Path("/evidence/clock-control")
BINARY = Path("/clock-bin/luminor-clock-control")


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


@contextmanager
def recording(command, stdout, stderr):
    process = subprocess.Popen(command, stdout=stdout, stderr=stderr, env={**os.environ, "LC_ALL": "C"})
    try:
        yield process
    finally:
        if process.poll() is None:
            process.send_signal(signal.SIGINT)
        try:
            code = process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            raise RuntimeError(f"O coletor {command[3]} não drenou em 10 segundos.") from None
        if code:
            raise RuntimeError(f"O coletor {command[3]} terminou com código {code}.")


def ready(process, path, marker):
    deadline = time.monotonic() + 5
    while not path.read_bytes().startswith(marker):
        if process.poll() is not None or time.monotonic() >= deadline:
            raise RuntimeError(f"O coletor {path.name} não ficou pronto.")
        time.sleep(0.05)


@contextmanager
def record_control(instances, marker_port, *, immediate=False, early_ingress=False):
    DESTINATION.mkdir(exist_ok=False)
    source = SOURCE / "socket_probe.c"
    definitions = ["-DFULL_DATAGRAM", "-DCONTROL_ONLY"]
    if early_ingress:
        definitions.append("-DEARLY_INGRESS_TAP_EXPERIMENT")
    subprocess.run(["cc", "-std=c11", "-O2", "-Wall", "-Wextra", "-Werror", *definitions,
                    str(source), "-o", str(BINARY)], check=True)
    ports = [value for port in range(22250, 22250 + instances) for value in ("--ng-port", str(port))]
    ports += ["--marker-port", str(marker_port)]
    expression = subprocess.check_output([str(BINARY), *ports, "--print-filter"], text=True).strip()
    pin = ["taskset", "-c", str(CPU)]
    capture = pin + ["tcpdump"]
    if immediate:
        # Preserve immediate kernel delivery but avoid flushing the Windows bind mount per packet.
        capture += ["--immediate-mode", "-B", str(IMMEDIATE_BUFFER_KIB)]
    else:
        capture.append("-U")
    capture += ["-n", "-i", "lo", "-Q", "in", "-y", "EN10MB", "-s", "0",
                "-Z", "root", "-w", str(DESTINATION / "wall.pcap"), expression]
    sensor = pin + [str(BINARY), *ports]
    collector = {"cpu": CPU, "filter": expression, "source_sha256": digest(source),
                 "executable_sha256": digest(BINARY), "immediate": immediate,
                 "pcap_buffer_kib": IMMEDIATE_BUFFER_KIB if immediate else None,
                 "pcap_packet_flush": not immediate,
                 "tap_protocol": "ETH_P_ALL" if early_ingress else "ETH_P_IP",
                 "timestamp": "bpf_ktime_get_ns", "packet_ignore_outgoing": True,
                 "build_definitions": definitions}
    with (DESTINATION / "collector.json").open("x") as manifest:
        json.dump(collector, manifest, indent=2)
        manifest.write("\n")
    pcap_log, ticks, sensor_log = (DESTINATION / name for name in ("tcpdump.log", "monotonic.bin", "probe.log"))
    with (pcap_log.open("xb") as pcap_errors, ticks.open("xb") as clock,
          sensor_log.open("xb") as clock_errors, recording(capture, subprocess.DEVNULL, pcap_errors) as tcpdump,
          recording(sensor, clock, clock_errors) as probe):
        ready(probe, ticks, b"LMRCTL1\n")
        deadline = time.monotonic() + 5
        while b"listening on lo" not in pcap_log.read_bytes():
            if tcpdump.poll() is not None or time.monotonic() >= deadline:
                raise RuntimeError("O tcpdump de controle não ficou pronto.")
            time.sleep(0.05)
        yield
    audit = [sys.executable, "-B", str(SOURCE / "protocol_canary.py"), str(DESTINATION),
             "--control-only", *ports]
    report = json.loads(subprocess.check_output(audit, text=True))
    report["collector"] = collector
    with (DESTINATION / "protocol-report.json").open("x") as output:
        json.dump(report, output, indent=2)
        output.write("\n")
