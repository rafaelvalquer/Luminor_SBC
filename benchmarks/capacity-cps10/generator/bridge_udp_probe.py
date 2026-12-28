"""Escopo, disparo e exportação do diagnóstico UDP em memória no SBC P4."""

import fcntl
from hashlib import sha256
import os
import struct
import time


NG_PORT = 22252
G729_NG_PORT = 22253
SBC_IP = "192.168.56.20"
ARTIFACT = "bridge-udp-events.bin"
HEADER = struct.Struct("<8s6I")
RECORD_BYTES = 216
RECORDS = 8192
MAX_RECORDS = 131072
PUBLISHED = 32
WINDOW_BYTES = 16


class UdpProbe:
    def __init__(self, library, executable, daemon, evidence, *, capacity=RECORDS, codec="PCMA"):
        if type(capacity) is not int or not RECORDS <= capacity <= MAX_RECORDS:
            raise ValueError("Capacidade inválida do buffer UDP.")
        self.capacity = capacity
        self.buffer_bytes = HEADER.size + capacity * RECORD_BYTES
        target = {"PCMA": NG_PORT, "G729": G729_NG_PORT}.get(codec)
        if target is None or daemon.ng_port != target:
            raise ValueError("A sonda UDP exige o daemon NG selecionado.")
        self.library = library
        self.executable = executable
        self.evidence = evidence
        evidence.update(ng_port=target, codec=codec, sample=1, address=SBC_IP,
                        relay_port_min=daemon.port_min, relay_port_max=daemon.port_max, events_file=ARTIFACT,
                        buffer_capacity=capacity)
        self.fd = os.memfd_create("luminor-bridge-udp-stage", os.MFD_CLOEXEC | os.MFD_ALLOW_SEALING)
        try:
            os.ftruncate(self.fd, self.buffer_bytes + WINDOW_BYTES)
            fcntl.fcntl(self.fd, fcntl.F_ADD_SEALS, fcntl.F_SEAL_SHRINK | fcntl.F_SEAL_GROW | fcntl.F_SEAL_SEAL)
        except OSError:
            os.close(self.fd)
            raise

    def child_env(self):
        low, high = (self.evidence[key] for key in ("relay_port_min", "relay_port_max"))
        return {"LD_PRELOAD": str(self.library), "LUMINOR_UDP_STAGE_EXE": str(self.executable),
                "LUMINOR_UDP_STAGE_MEMFD": str(self.fd), "LUMINOR_UDP_STAGE_TRACK_PORTS": "1",
                "LUMINOR_UDP_STAGE_P4_PORTS": f"{low}:{high}",
                "LUMINOR_UDP_STAGE_CODEC": self.evidence["codec"]}

    def arm(self, seconds):
        if "arm_start_monotonic_ns" in self.evidence or not 0 < seconds <= 2:
            raise ValueError("A coleta UDP exige uma única janela curta.")
        start = time.monotonic_ns()
        end = start + round(seconds * 1_000_000_000)
        # O coletor lê start primeiro. A publicação de um start válido habilita a janela inteira.
        if (os.pwrite(self.fd, struct.pack("<Q", end), self.buffer_bytes + 8) != 8
                or os.pwrite(self.fd, struct.pack("<Q", start), self.buffer_bytes) != 8):
            raise OSError("Janela da sonda UDP escrita parcialmente.")
        self.evidence.update(arm_start_monotonic_ns=start, arm_end_monotonic_ns=end)

    def finish(self, output, *, writer_stopped):
        try:
            if not writer_stopped:
                raise ValueError("Encerramento do escritor da sonda UDP sem confirmação.")
            data = os.pread(self.fd, self.buffer_bytes, 0)
            if len(data) != self.buffer_bytes:
                raise ValueError("Buffer UDP incompleto após o encerramento do daemon.")
            with (output / ARTIFACT).open("xb") as stream:
                stream.write(data)
            self.evidence["events_sha256"] = sha256(data).hexdigest()
            if "arm_start_monotonic_ns" not in self.evidence:
                raise ValueError("O primeiro recorte RTP não armou a sonda UDP.")
            magic, version, stride, capacity, slots, overflow, reserved = HEADER.unpack_from(data)
            if (magic, version, stride, capacity, reserved) != (b"LURTPB1\0", 1, RECORD_BYTES, self.capacity, 0):
                raise ValueError("Cabeçalho binário RTP incompatível.")
            if not 0 < slots <= capacity or overflow:
                raise ValueError("Buffer UDP vazio ou saturado.")
            if any(data[start:start + 4] != b"\x01\0\0\0"
                   for start in range(HEADER.size + PUBLISHED,
                                      HEADER.size + PUBLISHED + slots * RECORD_BYTES, RECORD_BYTES)):
                raise ValueError("Há reservas sem publicação no buffer UDP.")
        finally:
            os.close(self.fd)
