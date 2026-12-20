"""Mídia PCMA de endpoints autorizados da coorte SDES. Chaves vivem apenas em memória."""
import asyncio
import base64
from dataclasses import dataclass, field
from hashlib import sha256
import os
import re
import socket
import struct

from hold_rtp import tone_frames
from hold_sip import SBC, UAC, UAS

FRAMES = 200
RTP = struct.Struct("!BBHII")
PROFILES = {"sdes-ingress": (True, False), "sdes-egress": (False, True), "sdes-both": (True, True)}
SUITE = "AES_CM_128_HMAC_SHA1_80"


def relay_sdp(sdp, secure, *, host=SBC, offer=False):
    lines = sdp.splitlines()
    media = [line for line in lines if line.startswith("m=")]
    proto = "RTP/SAVP" if secure else "RTP/AVP"
    match = re.fullmatch(rf"m=audio ([1-9][0-9]*) {proto} 8", media[0]) if len(media) == 1 else None
    if (not match or not 1024 <= int(match[1]) <= 65534
            or {line for line in lines if line.startswith("c=")} != {f"c=IN IP4 {host}"}
            or any(line in ("a=inactive", "a=sendonly", "a=recvonly") for line in lines)
            or any(line.lower() != "a=rtpmap:8 pcma/8000" for line in lines if line.startswith("a=rtpmap:"))):
        raise ValueError("SDP sem PCMA/PT8 bidirecional ancorado no SBC")
    crypto = [line for line in lines if line.startswith("a=crypto:")]
    if bool(crypto) != secure or (secure and not offer and len(crypto) != 1):
        raise ValueError("Número inesperado de atributos SDES")
    if not secure:
        return int(match[1]), None, None
    supported = re.compile(rf"a=crypto:([1-9][0-9]*) {SUITE} inline:([A-Za-z0-9+/]{{40}})")
    selected = [keyline for line in crypto if (keyline := supported.fullmatch(line))]
    if len(selected) != 1:
        raise ValueError("A suíte SDES esperada deve ter uma única opção")
    keyline = selected[0]
    return int(match[1]), keyline[1], base64.b64decode(keyline[2], validate=True)


@dataclass
class Endpoint:
    address: str
    port: int
    ssrc: int
    secure: bool
    sock: socket.socket = field(repr=False)
    secret: bytes = field(repr=False)
    outbound: object = field(default=None, repr=False)
    inbound: object = field(default=None, repr=False)
    relay: int = 0
    dialog: str = ""

    @classmethod
    def open(cls, address, index, ssrc, secure, cleanup):
        if address not in (UAC, UAS) or not 0 <= index < 25:
            raise ValueError("Endpoint fora da coorte privada")
        port = (21000 if address == UAC else 22000) + 2 * index
        sock = cleanup.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
        sock.bind((address, port))
        sock.setblocking(False)
        return cls(address, port, ssrc, secure, sock, os.urandom(30) if secure else b"")

    def sdp(self, tag="1"):
        proto = "RTP/SAVP" if self.secure else "RTP/AVP"
        lines = ["v=0", f"o=lab {self.ssrc} 1 IN IP4 {self.address}", "s=Luminor",
                 f"c=IN IP4 {self.address}", "t=0 0", f"m=audio {self.port} {proto} 8",
                 "a=rtpmap:8 PCMA/8000", "a=sendrecv"]
        if self.secure:
            lines.append(f"a=crypto:{tag} {SUITE} inline:{base64.b64encode(self.secret).decode('ascii')}")
        return "\r\n".join([*lines, ""])

    def negotiate(self, remote, fixture, *, answer=False):
        self.relay, tag, incoming = relay_sdp(remote, self.secure, offer=not answer)
        if self.secure:
            if answer and tag != "1":
                raise ValueError("A resposta não selecionou a tag oferecida")
            self.inbound = fixture.Session(fixture.Policy(incoming, fixture.Policy.SSRC_ANY_INBOUND))
            self.outbound = fixture.Session(fixture.Policy(self.secret, fixture.Policy.SSRC_ANY_OUTBOUND))
        return tag

    def packet(self, index):
        tones = tone_frames(440 if self.address == UAC else 880)
        data = RTP.pack(128, 8, index, index * 160, self.ssrc) + tones[index % len(tones)]
        return self.outbound.protect(data) if self.secure else data

    async def receive(self, origin):
        loop = asyncio.get_running_loop()
        tones = tone_frames(440 if origin.address == UAC else 880)
        audio = sha256()
        for index in range(FRAMES):
            wire, source = await loop.sock_recvfrom(self.sock, 2048)
            if source != (SBC, self.relay) or len(wire) != 172 + (10 if self.secure else 0):
                raise ValueError("Origem ou tamanho do pacote de mídia divergente")
            plain = self.inbound.unprotect(wire) if self.secure else wire
            flags, pt, seq, ts, ssrc = RTP.unpack_from(plain)
            if ((flags, pt & 127, seq, ts, ssrc) != (128, 8, index, index * 160, origin.ssrc)
                    or plain[12:] != tones[index % len(tones)]):
                raise ValueError("Sequência, SSRC, timestamp ou áudio da sessão divergente")
            audio.update(plain[12:])
        return {"quadros": FRAMES, "ssrc_origem": origin.ssrc, "sha256_pcma": audio.hexdigest(),
                "autenticados_libsrtp": FRAMES if self.secure else 0}

    def public(self):
        return {"call_id_sip": self.dialog, "ip": self.address, "porta": self.port, "relay": self.relay,
                "ssrc_origem": self.ssrc, "perfil": "RTP/SAVP" if self.secure else "RTP/AVP"}


async def transmit(endpoints):
    loop = asyncio.get_running_loop()
    start = loop.time()
    delay_max = 0.0
    for index in range(FRAMES):
        target = start + index / 50
        await asyncio.sleep(max(0, target - loop.time()))
        for ep in endpoints:
            await loop.sock_sendto(ep.sock, ep.packet(index), (SBC, ep.relay))
        delay_max = max(delay_max, loop.time() - target)
    return delay_max * 1000
