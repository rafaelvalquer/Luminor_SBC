"""Send two simultaneous synthetic PCMA sessions through separate NG instances."""

from contextlib import ExitStack
import json
from pathlib import Path
import re
import socket
import struct
import sys
import time

sys.path.insert(0, sys.argv[1])
from rtpengine_ng import exchange, summarize_session


# Leave the default delayed endpoint learning time before measuring offload.
FRAMES = 240


def ng(port, command, **fields):
    result = exchange({"command": command, **fields}, port=port)
    if result.get("result") != "ok":
        raise RuntimeError(f"NG {port} {command}: {result}")
    return result


def sdp(peer):
    ip, port = peer.getsockname()
    return (f"v=0\r\no=- 1 1 IN IP4 {ip}\r\ns=RC2 kernel\r\nc=IN IP4 {ip}\r\n"
            f"t=0 0\r\nm=audio {port} RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")


def target(response):
    match = re.search(r"^m=audio (\d+) RTP/AVP 8\r?$", response["sdp"], re.MULTILINE)
    if not match:
        raise RuntimeError(f"unexpected media answer: {response}")
    return "127.0.0.1", int(match[1])


def frame(sequence, ssrc):
    return struct.pack("!BBHII", 0x80, 8, sequence, 160 * sequence, ssrc) + bytes([ssrc]) * 160


def send_and_check(flows, start, count):
    sequences = range(start, start + count)
    for sequence in sequences:
        for source, _, address, ssrc in flows:
            source.sendto(frame(sequence, ssrc), address)
        time.sleep(0.02)
    for _, peer, _, ssrc in flows:
        observed = [peer.recv(2048) for _ in sequences]
        if observed != [frame(sequence, ssrc) for sequence in sequences]:
            raise RuntimeError(f"PCMA sequence, SSRC, or payload differs for flow {ssrc}")


def packet_count(entries, ports, wanted):
    blocks = [block for block, port in zip(entries, ports) if wanted == port]
    pattern = r"RTP payload type\s+8:\s+\d+ bytes,\s+([1-9]\d*) packets"
    match = re.search(pattern, blocks[0]) if len(blocks) == 1 else None
    if not match:
        raise RuntimeError(f"no kernel PCMA packets for port {wanted}")
    return int(match[1])


def run(evidence):
    sessions = (("reference", 22230, 43, 30000), ("optimized", 22231, 44, 30100))
    results = {}
    with ExitStack() as cleanup:
        flows = []
        calls = {}
        expected_ports = {}
        for index, (name, port, _, rtp_min) in enumerate(sessions):
            calls[name] = cleanup.enter_context(ExitStack())
            left, right = [cleanup.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(2)]
            for peer, addr in ((left, "192.0.2.10"), (right, "192.0.2.30")):
                peer.bind((addr, 0))
                peer.settimeout(1)
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)
            call = {"call-id": name, "from-tag": "left"}
            offer = ng(port, "offer", sdp=sdp(left), **call)
            calls[name].callback(ng, port, "delete", **call)
            answer = ng(port, "answer", sdp=sdp(right), **{"to-tag": "right", **call})
            outbound, inbound = target(offer), target(answer)
            assigned = {inbound[1], outbound[1]}
            if len(assigned) != 2 or not all(rtp_min <= item <= rtp_min + 99 for item in assigned):
                raise RuntimeError(f"{name} allocated outside its port range")
            expected_ports[name] = assigned
            flows.extend(((left, right, inbound, 2 * index + 1), (right, left, outbound, 2 * index + 2)))
        send_and_check(flows, 1, FRAMES)
        for name, port, table, rtp_min in sessions:
            call = ng(port, "query", **{"call-id": name})
            (evidence / f"{name}-ng.json").write_text(json.dumps(call, indent=2) + "\n")
            streams = [item for item in summarize_session(call, name)["streams"] if item["rtp"]]
            if (len(streams) != 2 or {item["local_port"] for item in streams} != expected_ports[name]
                    or not all(item["kernelized"] and (item["last_kernel_packet"] or 0) > 0
                               and item["packets"] == FRAMES for item in streams)):
                raise RuntimeError(f"{name} did not record two kernel PCMA streams: {streams}")
            table_dump = Path(f"/proc/rtpengine/{table}/list").read_text()
            (evidence / f"{name}-table.txt").write_text(table_dump)
            entries = table_dump.split("local inet4 ")[1:]
            ports = [int(entry.partition("\n")[0].rsplit(":", 1)[1]) for entry in entries]
            if not ports or not all(rtp_min <= item <= rtp_min + 99 for item in ports):
                raise RuntimeError(f"kernel table {table} has ports from outside {name}: {ports}")
            kernel_counts = {item["local_port"]: packet_count(entries, ports, item["local_port"]) for item in streams}
            results[name] = {"table": table, "rtp_ports": ports, "streams": streams, "kernel_packets": kernel_counts}
        calls["reference"].close()
        if Path("/proc/rtpengine/43/list").read_text().strip():
            raise RuntimeError("the deleted reference session retained kernel flows")
        send_and_check(flows[2:], FRAMES + 1, 20)
        retained = Path("/proc/rtpengine/44/list").read_text()
        (evidence / "optimized-table-after-reference-delete.txt").write_text(retained)
        entries = retained.split("local inet4 ")[1:]
        ports = [int(entry.partition("\n")[0].rsplit(":", 1)[1]) for entry in entries]
        before = results["optimized"]["kernel_packets"]
        after = {port: packet_count(entries, ports, port) for port in before}
        if any(after[port] - count != 20 for port, count in before.items()):
            raise RuntimeError("optimized kernel forwarding changed when reference ended")
        results["optimized"]["kernel_packets_after_reference_delete"] = after
    for name, port, table, _ in sessions:
        if ng(port, "list", limit=10)["calls"] or Path(f"/proc/rtpengine/{table}/list").read_text().strip():
            raise RuntimeError(f"residual session in {name}")
    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    run(Path(sys.argv[2]))
