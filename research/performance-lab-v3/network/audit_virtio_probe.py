#!/usr/bin/env python3
"""Concilia PCAPs e contadores da sonda VirtIO no TAP privado."""
import base64
import json
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "benchmarks/capacity-cps10/generator"))
from rtp_analysis import _ipv4_udp, _iter_pcap, _percentiles

HOST = "192.168.58.10"
GUEST = "192.168.58.20"
PORT = 23876
EXPECTED = 100


def field(proof, name):
    values = re.findall(rf"^LUMINOR_GUEST_{name}=(.+)$", proof, re.M)
    if len(values) != 1:
        raise ValueError(f"campo do guest ausente ou repetido: {name}")
    return values[0]


def capture(path, log, nonce):
    if (log.splitlines().count(f"{2 * EXPECTED} packets captured") != 1
            or log.splitlines().count("0 packets dropped by kernel") != 1):
        raise ValueError(f"cobertura de captura insuficiente: {path.name}")
    events = []
    peer_ports = set()
    for _, raw, linktype in _iter_pcap(path, strict_records=True):
        packet = _ipv4_udp(raw, linktype)
        if packet is None:
            raise ValueError(f"datagrama inválido: {path.name}")
        src, dst, sport, dport, payload, _ = packet
        if (src, dst, dport) == (HOST, GUEST, PORT):
            direction, peer_port = "ida", sport
        elif (src, dst, sport) == (GUEST, HOST, PORT):
            direction, peer_port = "volta", dport
        else:
            raise ValueError("fluxo fora do TAP privado")
        peer_ports.add(peer_port)
        events.append((direction, payload))
    sequence = [(direction, seq.to_bytes(4, "big") + nonce)
                for seq in range(EXPECTED) for direction in ("ida", "volta")]
    if len(peer_ports) != 1 or events != sequence:
        raise ValueError(f"sequência, payload ou socket divergente: {path.name}")
    return len(events), peer_ports.pop()


def counters(before, after, interface):
    first, = before
    last, = after
    if (first["ifname"], last["ifname"]) != (interface, interface) or first["ifindex"] != last["ifindex"]:
        raise ValueError(f"identidade de interface divergente: {interface}")
    result = {}
    for direction in ("rx", "tx"):
        start = first["stats64"][direction]
        end = last["stats64"][direction]
        delta = {key: end[key] - start[key] for key in ("packets", "bytes", "errors", "dropped")}
        if delta["packets"] < EXPECTED or delta["errors"] or delta["dropped"]:
            raise ValueError(f"contadores incompatíveis com a sonda: {interface}/{direction}")
        result[direction] = delta
    return result


def verify_topology(root):
    if (root / "run-status").read_text().strip() != "0":
        raise ValueError("execução do QEMU ou teardown falhou")
    if (root / "host-before.jsonl").read_bytes() != (root / "host-after.jsonl").read_bytes():
        raise ValueError("inventário de rede do host divergente")
    namespace = (root / "namespace-id").read_text().strip()
    host_namespace = (root / "host-namespace-id").read_text().strip()
    links = {row["ifname"]: row for row in json.loads((root / "namespace-links.json").read_text())}
    if (any(not re.fullmatch(r"net:\[\d+\]", value) for value in (namespace, host_namespace))
            or namespace == host_namespace
            or links.keys() != {"lo", "p5tap"}
            or links["p5tap"]["linkinfo"]["info_kind"] != "tun"
            or links["p5tap"]["linkinfo"]["info_data"]["type"] != "tap"):
        raise ValueError("topologia não corresponde ao TAP privado")
    routes = [row for name in ("namespace-routes.json", "namespace-routes-ipv6.json")
              for row in json.loads((root / name).read_text())]
    if any(row.get("dst") == "default" for row in routes):
        raise ValueError("rota externa no namespace da VM")
    console = (root / "guest-console.log").read_text(errors="replace")
    proof = (root / "guest-proof.log").read_text()
    if field(proof, "STATUS") != "0" or field(proof, "DRIVER") != "virtio_net" or "Power down" not in console:
        raise ValueError("driver, resultado ou poweroff do guest sem prova")
    return proof


def audit(root):
    proof = verify_topology(root)
    decoded = base64.b64decode(field(proof, "PCAP"), validate=True)
    guest_pcap = root / "guest.pcap"
    if guest_pcap.exists():
        if guest_pcap.read_bytes() != decoded:
            raise ValueError("PCAP do guest diverge da captura publicada no serial")
    else:
        with guest_pcap.open("xb") as output:
            output.write(decoded)
    guest_log = base64.b64decode(field(proof, "CAPTURE_LOG"), validate=True).decode("utf-8")
    host_log = (root / "host-tcpdump.log").read_text()
    echo = json.loads((root / "echo.json").read_text())
    nonce = bytes.fromhex(echo["nonce"])
    if len(nonce) != 16:
        raise ValueError("identificador de sessão de eco inválido")
    host_count, host_port = capture(root / "host.pcap", host_log, nonce)
    guest_count, guest_port = capture(guest_pcap, guest_log, nonce)
    if host_port != guest_port:
        raise ValueError("socket do cliente divergente entre capturas")
    counts = {"host": host_count, "guest": guest_count}
    if (echo["packets"] != EXPECTED or len(echo["rtt_ns"]) != EXPECTED
            or any(type(value) is not int or value <= 0 for value in echo["rtt_ns"])):
        raise ValueError("resultado de eco inválido")
    guest_before = json.loads(field(proof, "BEFORE"))
    guest_after = json.loads(field(proof, "AFTER"))
    if any(len(rows) != 1 or rows[0].get("parentbus") != "virtio" for rows in (guest_before, guest_after)):
        raise ValueError("inventário do guest sem barramento VirtIO")
    return {
        "status": "PASS", "driver": "virtio_net", "packet_counts": counts,
        "rtt_host_ms": _percentiles([value / 1e6 for value in echo["rtt_ns"]]),
        "host_tap": counters(
            json.loads((root / "host-link-before.json").read_text()),
            json.loads((root / "host-link-after.json").read_text()), "p5tap"),
        "guest": counters(guest_before, guest_after, "p5guest"),
    }


if __name__ == "__main__":
    try:
        print(json.dumps(audit(Path(sys.argv[1])), indent=2))
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(str(exc))
