#!/usr/bin/env python3
"""Check RC.2 loading and NG isolation in a disposable Linux namespace."""

import argparse
from contextlib import ExitStack
import hashlib
from ipaddress import IPv4Address
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import time

from rtpengine_ng import exchange


def ping(port, process):
    deadline = time.monotonic() + 5
    while process.poll() is None and time.monotonic() < deadline:
        try:
            if exchange({"command": "ping"}, port=port).get("result") == "pong":
                return
        except OSError:
            time.sleep(0.1)
    raise RuntimeError(f"RTPengine PID {process.pid} did not answer on NG port {port}")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def mapped_hash(pid, library):
    maps = Path(f"/proc/{pid}/maps").read_text().splitlines()
    rows = [line.split(maxsplit=5) for line in maps]
    loaded = {tuple(row[3:]) for row in rows if len(row) == 6 and "libbcg729.so" in row[5]}
    with library.open("rb") as file:
        identity = os.fstat(file.fileno())
        if len(loaded) != 1:
            raise RuntimeError(f"expected exactly one G.729 ELF for PID {pid}, got {loaded}")
        device, inode, path = loaded.pop()
        major, minor = (int(part, 16) for part in device.split(":"))
        expected = (os.major(identity.st_dev), os.minor(identity.st_dev), identity.st_ino, str(library))
        observed = (major, minor, int(inode), path)
        if observed != expected:
            raise RuntimeError(f"G.729 mapping for PID {pid}: {observed!r}, expected {expected!r}")
        return hashlib.file_digest(file, "sha256").hexdigest()


def request_offer(port, call):
    return exchange({
        "command": "offer", "call-id": call, "from-tag": call,
        "sdp": "v=0\r\no=- 1 1 IN IP4 127.0.0.1\r\ns=RC2\r\nc=IN IP4 127.0.0.1\r\n"
               "t=0 0\r\nm=audio 25000 RTP/AVP 18\r\na=rtpmap:18 G729/8000\r\n",
    }, port=port)


def offered_port(offer, port, media_ports):
    if offer.get("result") != "ok":
        raise RuntimeError(f"NG offer failed on {port}: {offer}")
    audio = next(line for line in offer["sdp"].splitlines() if line.startswith("m=audio "))
    rtp_port = int(audio.split()[1])
    if not media_ports[0] <= rtp_port < media_ports[1] or rtp_port % 2:
        raise RuntimeError(f"RTP port {rtp_port} escaped the instance range")
    return rtp_port


def delete_session(port, call):
    result = exchange({"command": "delete", "call-id": call, "from-tag": call}, port=port)
    if result.get("result") != "ok":
        raise RuntimeError(f"NG delete failed on {port}: {result}")


def owned_pool_ports(pid, media_ports):
    proc = Path(f"/proc/{pid}")
    owned = set()
    for fd in (proc / "fd").iterdir():
        try:
            owned.add(os.readlink(fd))
        except FileNotFoundError:
            continue
    ports = set()
    for line in (proc / "net/udp").read_text().splitlines()[1:]:
        fields = line.split()
        address, raw_port = fields[1].split(":")
        port = int(raw_port, 16)
        if (address == "0100007F" and media_ports[0] <= port <= media_ports[1]
                and f"socket:[{fields[9]}]" in owned):
            ports.add(port)
    return ports


def prove_exhaustion(reference, optimized):
    port = reference["ng_port"]
    peer_port = optimized["ng_port"]
    ranges = reference["media_ports"]
    created = []
    first_ports = {reference["rtp_port"]}
    rejected = None
    rejected_call = None
    for index in range((ranges[1] - ranges[0] + 1) // 2):
        call = f"reference-extra-{index}"
        offer = request_offer(port, call)
        if offer.get("result") == "error":
            rejected = offer.get("error-reason", "")
            if rejected != "Ran out of ports":
                raise RuntimeError(f"resposta de esgotamento sem diagnóstico de porta: {offer}")
            rejected_call = call
            break
        allocated = offered_port(offer, port, ranges)
        if allocated in first_ports:
            raise RuntimeError("duas ofertas simultâneas obtiveram a mesma porta")
        first_ports.add(allocated)
        created.append(call)
    if not rejected:
        raise RuntimeError("pool estreito aceitou mais ofertas que pares RTP/RTCP reservados")
    own = exchange({"command": "list", "limit": 100}, port=port)
    if set(own.get("calls", [])) != {"reference", *created} or rejected_call in own["calls"]:
        raise RuntimeError("inventário Reference divergiu das ofertas confirmadas")
    occupied = owned_pool_ports(reference["pid"], ranges)
    expected = set(range(ranges[0], ranges[1] + 1))
    if occupied != expected:
        raise RuntimeError(f"esgotamento antes de ocupar o pool Reference: {sorted(expected - occupied)}")
    if exchange({"command": "list", "limit": 100}, port=peer_port).get("calls") != ["optimized"]:
        raise RuntimeError("esgotamento afetou inventário da instância Optimized")
    peer_extra = offered_port(request_offer(peer_port, "optimized-extra"),
                              peer_port, optimized["media_ports"])
    delete_session(peer_port, "optimized-extra")
    for call in created:
        delete_session(port, call)
    delete_session(port, "reference")
    # O daemon processa a liberação da porta de mídia após DELETE.
    deadline = time.monotonic() + 3
    while True:
        response = request_offer(port, "reference")
        if response.get("result") == "ok" or time.monotonic() >= deadline:
            reallocated = offered_port(response, port, ranges)
            break
        time.sleep(0.1)
    return {"simultaneous_reference": len(first_ports), "first_ports": sorted(first_ports),
            "owned_ports_at_exhaustion": sorted(occupied), "rejected_call": rejected_call,
            "reference_reallocated": reallocated, "optimized_extra": peer_extra, "error": rejected}


def run(archive, sums, installed, *, layout=None, runtime_library_dir=None, startup_proof=False):
    verifier = runpy.run_path(str(Path(__file__).resolve().parents[1] / "installer/verify-transcoding-rc2.py"))
    proof, files = verifier["verify"](archive, sums)
    executable = shutil.which("rtpengine")
    if executable is None:
        raise RuntimeError("rtpengine is absent")
    env = {key: value for key, value in os.environ.items() if not key.startswith("LD_")}
    with ExitStack() as cleanup:
        root = Path(cleanup.enter_context(tempfile.TemporaryDirectory())).resolve()
        release = verifier["INSTALL_BASE"] / proof["version"]
        if installed:
            verifier["check_installation"](release, files)
        for prefix, port, rtp_min in (("reference", 22230, 30000), ("optimized", 22231, 30100)):
            relative = f"{prefix}/lib/libbcg729.so.0"
            library = release / relative if installed else root / relative
            if not installed:
                library.parent.mkdir(parents=True)
                library.write_bytes(files[relative])
            log = cleanup.enter_context((root / f"{prefix}.log").open("w+"))
            media_ports = (rtp_min, rtp_min + 99)
            options = [
                "--config-file=none", "--nftables-chain=",
                "--interface=127.0.0.1", f"--listen-ng=127.0.0.1:{port}", "--table=-1",
                f"--port-min={rtp_min}", f"--port-max={rtp_min + 99}", "--delete-delay=0",
            ]
            if layout is not None:
                media_ports = layout["inputs"][prefix]["media_ports"]
                options = layout["instances"][prefix]["options"]
            search_path = str(library.parent)
            if runtime_library_dir is not None:
                search_path += f":{runtime_library_dir}"
            process = subprocess.Popen([executable, "--foreground", "--log-stderr", *options],
                                       env={**env, "LD_LIBRARY_PATH": search_path}, stdout=log, stderr=log)
            cleanup.callback(stop, process)
            try:
                ping(port, process)
                digest = mapped_hash(process.pid, library)
                if layout is not None:
                    from rtpengine_rc2 import owns_ng_socket
                    if (not owns_ng_socket(Path(f"/proc/{process.pid}"), port)
                            or exchange({"command": "list", "limit": 100}, port=port).get("calls") != []):
                        raise RuntimeError(f"socket NG não pertence ao processo ou contém sessões: {port}")
            except (OSError, RuntimeError):
                log.seek(0)
                print(log.read())
                raise
            variant = proof["variants"][prefix]
            if digest != variant["shared_sha256"]:
                raise RuntimeError(f"{prefix} loaded an unexpected SHA-256")
            if startup_proof:
                from rtpengine_rc2 import INSTANCES, wait_ready

                variant["startup_probe"] = wait_ready(process.pid, INSTANCES[prefix], 4, mode="USERSPACE")
            variant.update(pid=process.pid, ng_port=port, mapped_path=str(library),
                           mapped_sha256=digest, media_ports=media_ports,
                           rtp_port=offered_port(request_offer(port, prefix), port, media_ports))

        variants = proof["variants"]
        if layout is not None:
            proof["media_layout"] = layout
            proof["pool_isolation"] = prove_exhaustion(variants["reference"], variants["optimized"])
        for prefix, other in (("reference", "optimized"), ("optimized", "reference")):
            port = variants[prefix]["ng_port"]
            own = exchange({"command": "list", "limit": 10}, port=port)
            cross = exchange({"command": "query", "call-id": other}, port=port)
            if own.get("calls") != [prefix] or cross.get("result") != "error":
                raise RuntimeError(f"session escaped its NG instance: {own}, {cross}")
            delete_session(port, prefix)
            if exchange({"command": "list", "limit": 10}, port=port).get("calls") != []:
                raise RuntimeError(f"{prefix} left a residual session")
    return proof


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("sha256sums", type=Path)
    parser.add_argument("--installed", action="store_true", help="run from the verified versioned installation")
    parser.add_argument("--isolated-pools", nargs=2, type=Path, metavar=("REFERENCE", "OPTIMIZED"))
    parser.add_argument("--runtime-library-dir", type=Path)
    parser.add_argument("--startup-proof", action="store_true",
                        help="confere a sonda de partida das faixas históricas em userspace")
    args = parser.parse_args()
    layout = None
    if args.startup_proof and (not args.installed or args.isolated_pools):
        parser.error("a sonda histórica exige a instalação versionada e as faixas atribuídas")
    if args.isolated_pools or args.startup_proof:
        links = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
        if os.getpid() != 1 or [line.split(": ", 2)[1] for line in links] != ["lo"]:
            parser.error("a prova de pools exige PID 1 e loopback exclusivo")
        if any(subprocess.check_output(["ip", family, "route", "show", "table", "all", "default"]).strip()
               for family in ("-4", "-6")):
            parser.error("a prova de pools exige namespace sem rota padrão")
    if args.isolated_pools:
        preflight = runpy.run_path(str(Path(__file__).with_name("verify-rc2-media-layout.py")))
        layout = preflight["build"](*args.isolated_pools, legacy=None, policy_bind=IPv4Address("127.0.0.1"),
                                    policy_range=(31000, 31999), ephemeral=(32768, 60999))
        if any(not 4 <= entry["rtp_rtcp_pairs"] <= 16 for entry in layout["instances"].values()):
            parser.error("a prova de esgotamento exige entre 4 e 16 pares de portas por instância")
    print(json.dumps(run(args.archive, args.sha256sums, args.installed,
                         layout=layout, runtime_library_dir=args.runtime_library_dir,
                         startup_proof=args.startup_proof), indent=2, sort_keys=True))
