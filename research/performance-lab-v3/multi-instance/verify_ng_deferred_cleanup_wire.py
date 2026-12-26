#!/usr/bin/env python3
"""Prova NG real com registro SIP terminal simulado, em daemon próprio."""

from __future__ import annotations

import argparse
from contextlib import ExitStack
from dataclasses import asdict
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import select
import shutil
import signal
import socket
import subprocess
import sys
import time

from verify_ng_deferred_cleanup import Daemon, Lease, OwnershipError, Session, Terminal, reconcile


SCRIPT = Path(__file__).resolve()
sys.path.insert(0, str(SCRIPT.parents[3] / "lab"))
from rtpengine_ng import exchange


HOST = "127.0.0.1"
PEERS = ("127.0.0.2", "127.0.0.3")
NG_PORT = 22230
FIRST_MEDIA, LAST_MEDIA = 30000, 30099
PROOF_SET = 43  # identificador lógico da fixture, sem tabela no kernel
LAUNCH_SCOPE = "LUMINOR_P2_WIRE_PARENT_NETNS"
LAUNCH_USER_SCOPE = "LUMINOR_P2_WIRE_PARENT_USERNS"


def netns(pid):
    return os.readlink(f"/proc/{pid}/ns/net")


def identity(pid):
    raw = Path(f"/proc/{pid}/stat").read_text()
    return int(raw.rsplit(") ", 1)[1].split()[19])


def namespace_pids():
    return {int(p.name) for p in Path("/proc").iterdir() if p.name.isdecimal()}


def require_loopback():
    # Consulte o namespace de rede do processo, mesmo se /sys veio do pai.
    if [name for _, name in socket.if_nameindex()] != ["lo"]:
        raise OwnershipError("A fixture requer somente a interface lo.")


def require_no_default(ip):
    for family in ("-4", "-6"):
        routes = subprocess.check_output([ip, family, "route", "show", "table", "all", "default"],
                                         text=True, timeout=2)
        if routes.strip():
            raise OwnershipError("Rota padrão incompatível com a fixture.")


def ng_socket_inodes():
    expected = f"0100007F:{NG_PORT:04X}"
    inodes = []
    for table in ("udp", "udp6"):
        for line in Path(f"/proc/net/{table}").read_text().splitlines()[1:]:
            columns = line.split()
            if int(columns[1].rsplit(":", 1)[1], 16) != NG_PORT:
                continue
            if table != "udp" or columns[1] != expected:
                raise OwnershipError("Listener NG da fixture fora do loopback reservado.")
            inodes.append(columns[9])
    return inodes


def bind_peer(stack, host):
    sock = stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    sock.bind((host, 0))
    port = sock.getsockname()[1]
    if FIRST_MEDIA <= port <= LAST_MEDIA or port == NG_PORT:
        raise OwnershipError("O socket RTP do peer conflita com as portas reservadas.")
    sock.settimeout(0.5)
    return sock


def describe(host, port):
    return (f"v=0\r\no=- 1 1 IN IP4 {host}\r\ns=Fixture P2\r\nc=IN IP4 {host}\r\n"
            f"t=0 0\r\nm=audio {port} RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n"
            "a=ptime:20\r\na=sendrecv\r\n")


def relay_port(reply):
    lines = reply["sdp"].splitlines()
    media = [line for line in lines if line.startswith("m=")]
    addresses = [line for line in lines if line.startswith("c=")]
    match = re.fullmatch(r"m=audio ([0-9]+) RTP/AVP 8", media[0]) if len(media) == 1 else None
    if not match or addresses != [f"c=IN IP4 {HOST}"] or any(
        line.startswith("a=rtcp-mux") for line in lines
    ):
        raise OwnershipError("SDP de relay incompatível com PCMA no loopback.")
    port = int(match[1])
    if port % 2 or not FIRST_MEDIA <= port < LAST_MEDIA:
        raise OwnershipError("Porta RTP de relay fora da faixa de teste.")
    return port


def observed_session(reply, session, peers):
    if (reply.get("result") != "ok" or type(reply.get("created")) is not int
            or type(reply.get("created_us")) is not int
            or not isinstance(reply.get("tags"), dict)
            or reply["tags"].keys() != {session.from_tag, session.to_tag}):
        raise OwnershipError("O query não identificou a geração e as duas tags esperadas.")
    for tag, port, peer in zip((session.from_tag, session.to_tag), session.ports, peers, strict=True):
        item = reply["tags"][tag]
        medias = item.get("medias", [])
        if item.get("tag") != tag or len(medias) != 1:
            raise OwnershipError("O query retornou mídia ou tag incompatível.")
        streams = [s for s in medias[0].get("streams", []) if "RTP" in s.get("flags", [])]
        address, peer_port = peer.getsockname()
        if (len(streams) != 1 or streams[0].get("local port") != port
                or streams[0].get("local address") != HOST
                or streams[0].get("endpoint") != {"family": "IPv4", "address": address, "port": peer_port}
                or streams[0].get("advertised endpoint") != streams[0].get("endpoint")):
            raise OwnershipError("A identidade RTP observada divergiu do SDP.")
    return reply["created"], reply["created_us"]


class FixtureBackend:
    def __init__(self, proc, binary, stack, proof, namespace):
        self.proc = proc
        self.binary = binary
        self.stack = stack
        self.proof = proof
        self.owner = Daemon(namespace, proc.pid, identity(proc.pid), NG_PORT, PROOF_SET)
        nonce = secrets.token_hex(12)
        self.ids = (f"p2-wire-{nonce}-a", f"p2-wire-{nonce}-b")
        self.owned = {}
        self.token = None
        self.deletes = []
        self.relayed_packets = 0

    def proof_guard(self, *, require_socket=True):
        owner = self.owner
        require_loopback()
        if (os.getpid() != 1 or self.proc.poll() is not None
                or netns("self") != owner.namespace or netns(owner.pid) != owner.namespace
                or os.readlink(f"/proc/{owner.pid}/ns/pid") != os.readlink("/proc/self/ns/pid")
                or identity(owner.pid) != owner.start_ticks
                or Path(f"/proc/{owner.pid}/exe").resolve(strict=True) != self.binary):
            raise OwnershipError("Mudou a identidade do daemon ou do namespace.")
        if namespace_pids() != {1, owner.pid}:
            raise OwnershipError("Há processos alheios no namespace privado.")
        if require_socket:
            inodes = ng_socket_inodes()
            if len(inodes) != 1:
                raise OwnershipError("O socket NG exclusivo não está pronto.")
            fds = Path(f"/proc/{owner.pid}/fd")
            for fd in fds.iterdir():
                try:
                    if os.readlink(fd) == f"socket:[{inodes[0]}]":
                        return
                except FileNotFoundError:
                    continue
            raise OwnershipError("O socket NG não pertence ao daemon iniciado pela prova.")

    def request(self, command, **fields):
        if command in ("offer", "answer", "query", "delete"):
            if fields.get("call-id") not in self.ids:
                raise OwnershipError("Operação fora dos IDs sintéticos do executor.")
        elif command not in ("ping", "list"):
            raise OwnershipError("Comando NG fora da fixture.")
        self.proof_guard()
        reply = exchange({"command": command, **fields}, port=NG_PORT)
        self.proof_guard()
        if command in ("list", "query", "delete"):
            self.proof.append({"command": command, "call_id": fields.get("call-id"),
                               "reply": reply})
        return reply

    def lease(self):
        self.proof_guard()
        if self.token is None:
            raise OwnershipError("A geração da admissão ainda não foi congelada.")
        return self.token

    def healthy(self):
        return self.request("ping").get("result") == "pong"

    def list_calls(self):
        reply = self.request("list", limit=4)
        calls = reply.get("calls")
        if (reply.get("result") != "ok" or reply.get("limit_reached")
                or not isinstance(calls, list) or len(calls) >= 4
                or any(not isinstance(cid, str) or cid not in self.ids for cid in calls)
                or len(set(calls)) != len(calls)):
            raise OwnershipError("Inventário NG divergente ou truncado.")
        return tuple(calls)

    def raw_query(self, call_id):
        if call_id not in self.ids:
            raise OwnershipError("Call-ID alheio ao executor.")
        reply = self.request("query", **{"call-id": call_id})
        if reply.get("result") == "error" and reply.get("error-reason") == "Unknown call-id":
            return None
        if reply.get("result") != "ok":
            raise OwnershipError("Query NG sem confirmação de identidade ou ausência.")
        return reply

    def query(self, call_id):
        if self.token is None or call_id not in self.owned:
            raise OwnershipError("Consulta fora do manifesto congelado.")
        session, peers, creation = self.owned[call_id]
        reply = self.raw_query(call_id)
        if reply is None:
            return None
        if observed_session(reply, session, peers) != creation:
            raise OwnershipError("O Call-ID foi reciclado no daemon.")
        return session

    def create(self, index):
        call_id = self.ids[index]
        if self.token is not None or call_id in self.owned or set(self.list_calls()) != self.owned.keys():
            raise OwnershipError("A admissão não pertence à preparação exclusiva da fixture.")
        peers = tuple(bind_peer(self.stack, host) for host in PEERS)
        from_tag, to_tag = f"p2-{index}-left", f"p2-{index}-right"
        common = {"call-id": call_id, "from-tag": from_tag, "flags": ["trust address"]}
        offer = self.request("offer", sdp=describe(*peers[0].getsockname()), **common)
        if offer.get("result") != "ok":
            raise OwnershipError("Oferta NG da fixture recusada.")
        answer = self.request("answer", sdp=describe(*peers[1].getsockname()), **{"to-tag": to_tag, **common})
        if answer.get("result") != "ok":
            raise OwnershipError("Resposta NG da fixture recusada.")
        session = Session(self.owner, call_id, index + 1, from_tag, to_tag, None,
                          (relay_port(answer), relay_port(offer)))
        reply = self.raw_query(call_id)
        if reply is None:
            raise OwnershipError("Sessão anunciada ausente.")
        creation = observed_session(reply, session, peers)
        self.owned[call_id] = session, peers, creation
        self.proof.append({"command": "negotiated", "call_id": call_id, "offer": offer, "answer": answer,
                           "creation": creation, "session": asdict(session)})
        return session

    def freeze(self):
        if self.token is not None or self.owned.keys() != set(self.ids):
            raise OwnershipError("A fixture precisa ter somente A e B antes de congelar admissão.")
        if set(self.list_calls()) != set(self.ids) or not self.healthy():
            raise OwnershipError("A e B não coexistem no daemon exclusivo.")
        self.token = Lease(self.owner, revision=1, admission_frozen=True)
        return self.token

    def delete_owned(self, target, lease):
        left, right = self.ids
        if (self.lease() != lease or target.call_id != left or self.deletes
                or target != self.owned[left][0] or not self.healthy()
                or set(self.list_calls()) != {left, right}
                or self.query(right) != self.owned[right][0] or self.query(left) != target):
            raise OwnershipError("A deleção perdeu a autorização exclusiva de A.")
        self.proof_guard()
        # NG não oferece compare-and-delete. Este namespace não admite clientes concorrentes.
        self.deletes.append(target.call_id)
        return self.request("delete", **{"call-id": target.call_id, "delete delay": 0}).get("result")

    def forward(self, survivor, packets):
        call_id = self.ids[1]
        if survivor.call_id != call_id or self.query(call_id) != survivor:
            raise OwnershipError("Somente a mídia da sessão B pode ser exercitada.")
        _, peers, _ = self.owned[call_id]
        destinations = tuple((HOST, port) for port in survivor.ports)
        received = ([], [])
        for pair in zip(*packets, strict=True):
            for side, packet in enumerate(pair):
                peers[side].sendto(packet, destinations[side])
            for side, packet in enumerate(pair):
                data, source = peers[1 - side].recvfrom(2048)
                if source != destinations[1 - side] or data != packet:
                    raise OwnershipError("Origem, RTP ou payload PCMA de B divergente.")
                received[side].append(data)
            time.sleep(0.02)
        if select.select(peers, [], [], 0.05)[0]:
            raise OwnershipError("B recebeu RTP inesperado ou duplicado.")
        self.proof_guard()
        self.relayed_packets += sum(map(len, received))
        return tuple(tuple(stream) for stream in received)


def stop_owned(proc, pidfd):
    if proc.poll() is not None:
        raise OwnershipError("O daemon próprio encerrou antes do teardown.")
    signal.pidfd_send_signal(pidfd, signal.SIGTERM)
    try:
        if proc.wait(timeout=4) != 0:
            raise OwnershipError("Encerramento inesperado do daemon próprio.")
    except subprocess.TimeoutExpired as exc:
        signal.pidfd_send_signal(pidfd, signal.SIGKILL)
        proc.wait(timeout=4)
        raise OwnershipError("O daemon próprio não encerrou com SIGTERM.") from exc


def run(binary, output, namespace, isolation):
    if ng_socket_inodes():
        raise OwnershipError("Já há um socket NG no namespace da prova.")
    proof = []
    result = {"schema": 1, "scope": "real_ng_and_pcma_no_real_sip", "status": "FAIL",
              "isolation": isolation,
              "delete_requests": []}
    try:
        with ExitStack() as stack:
            env = {k: v for k, v in os.environ.items() if not k.startswith("LD_")}
            env["LD_LIBRARY_PATH"] = str(binary.parent.parent / "lib")
            argv = [str(binary), "--config-file=none", "--foreground", "--log-stderr",
                    "--interface=127.0.0.1", f"--listen-ng={HOST}:{NG_PORT}", "--table=-1",
                    f"--port-min={FIRST_MEDIA}", f"--port-max={LAST_MEDIA}",
                    "--delete-delay=0", "--num-threads=1"]
            with binary.open("rb") as elf:
                result["rtpengine_sha256"] = hashlib.file_digest(elf, "sha256").hexdigest()
            result["rtpengine_args"] = argv
            with (output / "rtpengine.log").open("xb") as log:
                proc = subprocess.Popen(argv, cwd=output, env=env, stdout=log, stderr=subprocess.STDOUT)
            try:
                pidfd = os.pidfd_open(proc.pid)
            except OSError:
                proc.kill()
                proc.wait(timeout=4)
                raise
            stack.callback(os.close, pidfd)
            stack.callback(stop_owned, proc, pidfd)
            backend = FixtureBackend(proc, binary, stack, proof, namespace)
            result["daemon"] = asdict(backend.owner)
            result["delete_requests"] = backend.deletes
            deadline = time.monotonic() + 15
            while time.monotonic() < deadline:
                backend.proof_guard(require_socket=False)
                if ng_socket_inodes():
                    try:
                        if backend.healthy():
                            break
                    except TimeoutError:
                        pass
                time.sleep(0.05)
            else:
                raise OwnershipError("Timeout aguardando a prontidão NG do filho.")
            if backend.list_calls():
                raise OwnershipError("O daemon recém-iniciado precisa estar vazio.")
            target, survivor = backend.create(0), backend.create(1)
            lease = backend.freeze()
            terminal = Terminal(target, True, True, revision=lease.revision)
            result["terminal"] = {"synthetic": True, "sip_on_wire": False, **asdict(terminal)}
            if backend.query(target.call_id) != target:
                raise OwnershipError("A sessão A precisa existir antes da reconciliação.")
            first = reconcile(backend, lease, terminal, survivor, media_start=1)
            second = reconcile(backend, lease, terminal, survivor, media_start=41)
            remaining = backend.list_calls()
            if (first != "deleted" or second != "already_absent" or backend.deletes != [target.call_id]
                    or remaining != (survivor.call_id,) or backend.query(survivor.call_id) != survivor
                    or not backend.healthy()):
                raise OwnershipError("A prova não demonstrou deleção única e sobrevivência de B.")
            result.update(first=first, second=second, remaining_calls_before_stop=remaining,
                          bidirectional_pcma_packets=backend.relayed_packets)
        if ng_socket_inodes() or namespace_pids() != {1}:
            raise OwnershipError("Socket ou processo residual após parar o daemon.")
        result["teardown"] = "namespace_empty"
        result["status"] = "PASS"
    except (OSError, ValueError, KeyError, TypeError, OwnershipError, subprocess.SubprocessError) as exc:
        result["error"] = str(exc)
    result["ng_evidence"] = proof
    (output / "result.json").write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "ng_evidence"}, ensure_ascii=False))
    return int(result["status"] != "PASS")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime", type=Path, required=True, help="bundle Linux verificado com bin/rtpengine e lib/")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--local-userns", action="store_true",
                        help="cria namespaces privados de usuário, rede, PID e montagem no Linux local")
    args = parser.parse_args()
    try:
        if (sys.platform != "linux" or not hasattr(os, "pidfd_open")
                or not hasattr(signal, "pidfd_send_signal")):
            raise OwnershipError("A prova exige Linux com suporte a pidfd.")
        if not args.local_userns and not Path("/.dockerenv").is_file():
            raise OwnershipError("Use um contêiner Docker isolado ou a opção local de namespaces privados.")
        ip = shutil.which("ip")
        if ip is None:
            raise OwnershipError("A prova exige iproute2.")
        namespace = netns("self")
        outer = os.environ.pop(LAUNCH_SCOPE, None)
        outer_user = os.environ.pop(LAUNCH_USER_SCOPE, None)
        userns = os.readlink("/proc/self/ns/user")
        if not args.local_userns or outer is not None:
            require_loopback()
            require_no_default(ip)
        if outer is None:
            unshare = shutil.which("unshare")
            if unshare is None:
                raise OwnershipError("A prova exige util-linux unshare.")
            os.environ[LAUNCH_SCOPE] = namespace
            user_flags = []
            if args.local_userns:
                os.environ[LAUNCH_USER_SCOPE] = userns
                user_flags = ["--user", "--map-root-user"]
            os.execv(unshare, [unshare, *user_flags, "--net", "--pid", "--fork", "--kill-child", "--mount-proc",
                               sys.executable, "-B", str(SCRIPT), *sys.argv[1:]])
        if not re.fullmatch(r"net:\[[0-9]+\]", outer) or outer == namespace or os.getpid() != 1 or netns(1) != namespace:
            raise OwnershipError("A prova precisa ser PID 1 em namespace de rede novo.")
        if args.local_userns and (not re.fullmatch(r"user:\[[0-9]+\]", outer_user or "")
                                  or outer_user == userns or os.readlink("/proc/1/ns/user") != userns):
            raise OwnershipError("A prova local exige namespace de usuário novo.")
        if namespace_pids() != {1}:
            raise OwnershipError("O namespace PID precisa conter somente o executor antes da prova.")
        signal.signal(signal.SIGTERM, interrupted)
        runtime = args.runtime.resolve(strict=True)
        binary = (runtime / "bin" / "rtpengine").resolve(strict=True)
        if not binary.is_relative_to(runtime) or not os.access(binary, os.X_OK) or not (runtime / "lib").is_dir():
            raise OwnershipError("Bundle Linux sem daemon executável ou bibliotecas.")
        output = args.out.resolve()
        output.mkdir(parents=True, mode=0o700, exist_ok=False)
        subprocess.run([ip, "link", "set", "dev", "lo", "up"], check=True, timeout=2)
        require_no_default(ip)
        isolation = {"mode": "local-userns" if args.local_userns else "docker",
                     "outer_netns": outer, "netns": namespace,
                     "outer_userns": outer_user, "userns": userns}
        return run(binary, output, namespace, isolation)
    except (OSError, OwnershipError, subprocess.SubprocessError) as exc:
        parser.exit(2, f"Precondição da fixture P2: {exc}\n")


def interrupted(_signum, _frame):
    raise OwnershipError("A prova foi interrompida.")


if __name__ == "__main__":
    raise SystemExit(main())
