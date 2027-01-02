"""Exercise the unprivileged native userspace control in private loopback."""

from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import time

from rtpengine_ng import exchange, summarize_session


def check_media(daemon):
    def ng(command, **fields):
        reply = exchange({"command": command, **fields}, port=22232)
        if reply.get("result") != ("pong" if command == "ping" else "ok"):
            raise ValueError(f"unexpected NG result for {command}")
        return reply

    deadline = time.monotonic() + 5
    while True:
        try:
            ng("ping")
            break
        except (OSError, ValueError):
            if daemon.poll() is not None or time.monotonic() >= deadline:
                raise
            time.sleep(0.1)
    result = {}
    for codec, pt in (("PCMA", 8), ("PCMU", 0)):
        with ExitStack() as stack:
            peers = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(2)]
            for peer in peers:
                peer.bind(("127.0.0.1", 0))
                peer.settimeout(1)

            def sdp(peer):
                return "\r\n".join(("v=0", "o=lab 1 1 IN IP4 127.0.0.1", "s=lab", "c=IN IP4 127.0.0.1",
                                    "t=0 0", f"m=audio {peer.getsockname()[1]} RTP/AVP {pt}",
                                    f"a=rtpmap:{pt} {codec}/8000", ""))

            common = {"call-id": f"luminor-native-{codec.lower()}-control", "from-tag": "from"}
            offer = ng("offer", sdp=sdp(peers[0]), **common)
            answer = ng("answer", sdp=sdp(peers[1]), **common, **{"to-tag": "to"})
            ports = [int(re.search(r"(?m)^m=audio (\d+) ", reply["sdp"])[1]) for reply in (answer, offer)]
            if len(set(ports)) != 2 or any(not 30200 <= port <= 30299 for port in ports):
                raise ValueError("relay fora do pool userspace")
            for seq in range(1, 31):
                packets = [struct.pack("!BBHII", 0x80, pt, seq, seq*160, side+1) + bytes([seq+side])*160
                           for side in range(2)]
                for peer, port, packet in zip(peers, ports, packets, strict=True):
                    peer.sendto(packet, ("127.0.0.1", port))
                for side, peer in enumerate(peers):
                    received, source = peer.recvfrom(2048)
                    if received != packets[1-side] or source != ("127.0.0.1", ports[side]):
                        raise ValueError("origem ou payload RTP divergente")
                time.sleep(0.02)
            query = ng("query", **{"call-id": common["call-id"]})
            streams = [s for s in summarize_session(query, common["call-id"])["streams"] if s["rtp"] is True]
            if len(streams) != 2 or any(s["packets"] != 30 or s["kernelized"] or s["errors"] for s in streams):
                raise ValueError(f"contadores ou modo de mídia divergentes: {streams}")
            ng("delete", **common, **{"to-tag": "to"})
            if ng("list", limit=8)["calls"]:
                raise ValueError("sessão residual após DELETE")
            result[codec] = {"rtp_packets_per_direction": 30, "userspace_streams": 2, "residual_sessions": 0}
    return result


def main():
    binary, output = map(Path, sys.argv[1:3])
    parent, expected = sys.argv[3:]
    if os.stat("/proc/self/ns/net").st_ino == int(parent) or {name for _, name in socket.if_nameindex()} != {"lo"}:
        raise ValueError("use um namespace de rede novo com somente loopback")
    if any(subprocess.check_output(["ip", family, "route", "show", "table", "all", "default"])
           for family in ("-4", "-6")):
        raise ValueError("rota padrão inesperada")
    digest = hashlib.sha256(binary.read_bytes()).hexdigest()
    if digest != expected:
        raise ValueError("binário RTPengine divergente")
    command = [str(binary), "--config-file=none", "--foreground", "--log-stderr", "--table=-1",
               "--nftables-chain=", "--interface=127.0.0.1", "--listen-ng=127.0.0.1:22232",
               "--port-min=30200", "--port-max=30299", "--delete-delay=0", "--num-threads=1"]
    (output / "command.json").write_text(json.dumps(command))
    with (output / "rtpengine.log").open("x") as log, subprocess.Popen(command, stdout=log, stderr=log) as daemon:
        try:
            records = check_media(daemon)
        finally:
            if daemon.poll() is None:
                daemon.terminate()
                try:
                    daemon.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    daemon.kill()
                    daemon.wait()
                    raise
    result = {"status": "PASS_NATIVE_USERSPACE_MEDIA_CONTROL", "capacity_eligible": False, "daemon_table": -1,
              "binary_sha256": digest, "codecs": records}
    (output / "summary.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
