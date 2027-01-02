"""Arm the G.729 c1720 follow-up against the late 589-second hypothesis."""

import argparse
import json
from pathlib import Path
import time

from sipp_send_trace import endpoint, record, sockets


# The archived affected block occupied stable sender-port ordinals 14–63.
# Include neighboring controls. The final SIP/NG replay must verify coverage.
PORT_SAMPLE = slice(7, 71)
OFFSET_NS = 588_900_000_000
CAPTURE_NS = 950_000_000
PREPARE_NS = 5_000_000_000


def select_ports(udp, source_ip, lower, upper):
    ports = set()
    for line in udp.splitlines()[1:]:
        fields = line.split()
        if len(fields) < 10:
            raise ValueError("registro UDP truncado ao selecionar o recorte tardio")
        local, remote = endpoint(fields[1]), endpoint(fields[2])
        if local[0] == source_ip and lower <= local[1] <= upper and local[1] % 2 == 0 and remote[1]:
            ports.add(local[1])
    selected = sorted(ports)[PORT_SAMPLE]
    if len(selected) != PORT_SAMPLE.stop - PORT_SAMPLE.start:
        raise ValueError("coorte de portas RTP insuficiente para o recorte tardio")
    return selected, len(ports)


def observe(pid, source_ip, lower, upper, sustained_ns, tracefs, helper, out):
    target_ns = sustained_ns + OFFSET_NS
    prepare_ns = target_ns - PREPARE_NS
    delay = prepare_ns - time.monotonic_ns()
    if delay < 0:
        raise ValueError("observador iniciado depois da preparação programada")
    time.sleep(delay / 1_000_000_000)
    udp = Path(f"/proc/{pid}/net/udp").read_text()
    ports, eligible = select_ports(udp, source_ip, lower, upper)
    if any(row["source"][0] != source_ip for row in sockets(pid, ports).values()):
        raise ValueError("socket selecionado diverge da origem SIPp prevista")
    report = out / "g729-late-sipp-send.json"
    with record(tracefs, pid, ports, report, helper, start_ns=target_ns):
        time.sleep(CAPTURE_NS / 1_000_000_000)
    (out / "g729-late-sipp-plan.json").write_text(json.dumps({
        "sustained_start_monotonic_ns": sustained_ns,
        "window_start_monotonic_ns": target_ns,
        "duration_ns": CAPTURE_NS,
        "source_ip": source_ip,
        "active_rtp_ports_before_window": eligible,
        "source_port_ordinals": [PORT_SAMPLE.start, PORT_SAMPLE.stop],
        "source_port_ordinals_end_exclusive": True,
        "selected_ports": ports,
        "coverage_requires_sip_and_rtp_replay": True,
        "capacity_eligible": False,
    }, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pid", type=int)
    parser.add_argument("source_ip")
    parser.add_argument("lower", type=int)
    parser.add_argument("upper", type=int)
    parser.add_argument("sustained_ns", type=int)
    for name in ("tracefs", "helper", "out"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    observe(**vars(args))


if __name__ == "__main__":
    main()
