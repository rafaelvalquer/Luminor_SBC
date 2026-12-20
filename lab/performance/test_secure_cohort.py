"""Regressões dos endpoints e do vínculo entre mídia, diálogo e consulta NG."""
import asyncio
from base64 import b64encode
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, TestCase, main, skipUnless
from unittest.mock import AsyncMock, Mock, patch

from bridge_internal_latency import Observation
from secure_cohort import save_failure
from secure_cohort_proof import ng_lifecycle
from hold_rtp import tone_frames
from hold_sip import SBC, UAC, UAS
from secure_cohort_endpoints import Egress, ng_pairs, sdes_fixture
from secure_cohort_media import Endpoint, FRAMES, PROFILES, SUITE, relay_sdp


def endpoint(host, index, secure):
    return Endpoint(host, (21000 if host == UAC else 22000) + index * 2,
                    (100000 if host == UAC else 200000) + index, secure, None, os.urandom(30) if secure else b"")


def peer_offer(port, secure, key, tag="1"):
    lines = ["v=0", f"c=IN IP4 {SBC}", f"m=audio {port} {'RTP/SAVP' if secure else 'RTP/AVP'} 8",
             "a=rtpmap:8 PCMA/8000", "a=sendrecv"]
    if secure:
        lines.append(f"a=crypto:{tag} {SUITE} inline:{b64encode(key).decode()}")
    return "\r\n".join([*lines, ""])


class PrivateProofTest(TestCase):
    def test_sdes_key_ownership_in_ng_transactions(self):
        # O mesmo segredo pode reaparecer no retorno da mesma negociação.
        # Qualquer reaproveitamento em outro Call-ID deve invalidar a prova.
        for shared in (False, True):
            with self.subTest(shared=shared), TemporaryDirectory() as directory:
                path = Path(directory) / "call.pcap"
                path.touch()
                requests, replies, rows = {}, {}, {}
                keys = [os.urandom(30), os.urandom(30)]
                for n in (0, 1):
                    call = f"cid-{n}"
                    key = keys[0 if shared else n]
                    uac = {"ip": UAC, "porta": 21000+2*n, "relay": 30000+4*n}
                    uas = {"ip": UAS, "porta": 22000+2*n, "relay": 30002+4*n}
                    rows[call] = {"uac": uac, "uas": uas}
                    for i, op in enumerate(("offer", "answer", "delete")):
                        cookie = n, i
                        req, res = {"command": op, "call-id": call}, {"result": "ok"}
                        if op != "delete":
                            src, dst = (uac, uas) if op == "offer" else (uas, uac)
                            req["sdp"] = peer_offer(src["porta"], True, key).replace(SBC, src["ip"])
                            res["sdp"] = peer_offer(dst["relay"], True, key)
                        requests[cookie] = Observation((2*i, n), json.dumps(req).encode())
                        replies[cookie] = Observation((2*i+1, n), json.dumps(res).encode())
                with patch("secure_cohort_proof.collect", return_value=({}, {}, requests, replies)):
                    if shared:
                        with self.assertRaisesRegex(ValueError, "sessões NG distintas"):
                            ng_lifecycle(path, rows, {UAC: True, UAS: True})
                    else:
                        ng_lifecycle(path, rows, {UAC: True, UAS: True})
                        for key in keys:
                            self.assertNotIn(b64encode(key).decode(), json.dumps(rows))

    def test_error_payload_excluded_from_report_and_trace(self):
        marker = "fixture-private-sdp-value"
        with TemporaryDirectory() as directory:
            target = Path(directory) / "piloto.json"
            try:
                raise ValueError(marker)
            except ValueError as inner:
                error = ExceptionGroup(marker, [inner])
                save_failure(target, {"etapa": "correlacao_sip_ng_midia"}, error)
            report = json.loads(target.read_bytes())
            self.assertEqual(report, {"etapa": "correlacao_sip_ng_midia", "status": "INVALIDO",
                                      "motivo": "tarefas_concorrentes"})
            log = target.with_name("diagnostico-privado.log").read_text()
            self.assertIn("test_error_payload_excluded_from_report_and_trace", log)
            self.assertNotIn(marker, log)


class SdpTest(TestCase):
    def test_offer_with_suite_choice(self):
        key = os.urandom(30)
        offer = peer_offer(30008, True, key, "3")
        offer += "a=crypto:4 AES_CM_128_HMAC_SHA1_32 inline:" + b64encode(os.urandom(30)).decode() + "\r\n"
        self.assertEqual(relay_sdp(offer, True, offer=True), (30008, "3", key))

    def test_mixed_plain_leg(self):
        self.assertEqual(relay_sdp(peer_offer(30002, False, b""), False), (30002, None, None))

    def test_ng_pairing_uses_relays(self):
        callers = [endpoint(UAC, i, True) for i in range(2)]
        callees = [endpoint(UAS, i, False) for i in range(2)]
        for i, ep in enumerate([*callers, *callees]):
            ep.relay = 30000 + 2*i
        order = {"ng1": (callers[1], callees[0]), "ng2": (callers[0], callees[1])}
        def exchange(req):
            if req["command"] == "list":
                return {"result": "ok", "calls": ["ng2", "ng1"]}
            tags = {str(i): {"medias": [{"protocol": "RTP/SAVP" if ep.secure else "RTP/AVP",
                    "streams": [{"flags": ["RTP"], "stats": {"packets": FRAMES, "errors": 0},
                                 "local port": ep.relay, "last kernel packet": 0}]}]}
                    for i, ep in enumerate(order[req["call-id"]])}
            return {"result": "ok", "tags": tags}
        with patch("secure_cohort_endpoints.exchange", exchange):
            self.assertEqual(ng_pairs(callers, callees, FRAMES), order)


@skipUnless(importlib.util.find_spec("pylibsrtp"), "binding pylibsrtp não instalado")
class LibraryTest(IsolatedAsyncioTestCase):
    async def test_interleaved_sip_on_one_connection(self):
        fixture = sdes_fixture()
        endpoints = [endpoint(UAS, i, True) for i in range(2)]
        dispatcher = Egress(endpoints, fixture)
        stream = asyncio.StreamReader()
        tx = Mock()
        tx.sendall = stream.feed_data
        writer = Mock()
        writer.drain = AsyncMock()
        for method, sequence in (("INVITE", 1), ("ACK", 1), ("BYE", 2)):
            for i in (1, 0):
                uri = f"sips:7000@{UAS}:5061"
                dst = f"<{uri}>" + ("" if sequence == 1 and method == "INVITE" else ";tag=sdes-lab")
                offer = peer_offer(30002 + 2*i, True, os.urandom(30)) if method == "INVITE" else ""
                fixture.send_request(tx, SBC, f"<sips:caller@{SBC}>;tag={i}", f"<sips:caller@{SBC}>",
                                     str(i), method, uri, dst, sequence, offer)
        stream.feed_eof()
        await dispatcher.connection(stream, writer)
        self.assertFalse(dispatcher.error.done())
        self.assertEqual(dispatcher.closed, {"0", "1"})
        self.assertTrue(dispatcher.all_up.is_set())
        self.assertTrue(dispatcher.all_down.is_set())

    async def test_real_libsrtp_all_profiles_in_memory(self):
        fixture = sdes_fixture()
        for profile, security in PROFILES.items():
            calls = 25
            deliveries = {}
            coroutines = []
            sources = set()
            for index in range(calls):
                caller, callee = [endpoint(host, index, sec) for host, sec in zip((UAC, UAS), security)]
                for src, dst in ((caller, callee), (callee, caller)):
                    if src.secure:
                        self.assertNotIn(src.secret, sources)
                        sources.add(src.secret)
                    relay_key = os.urandom(30)
                    src.negotiate(peer_offer(30000 + 4*index, src.secure, os.urandom(30)), fixture)
                    dst.negotiate(peer_offer(30002 + 4*index, dst.secure, relay_key), fixture)
                    inbound = fixture.Session(fixture.Policy(src.secret, fixture.Policy.SSRC_ANY_INBOUND)) if src.secure else None
                    outgoing = fixture.Session(fixture.Policy(relay_key, fixture.Policy.SSRC_ANY_OUTBOUND)) if dst.secure else None
                    queue = []
                    for i in range(FRAMES):
                        packet = src.packet(i)
                        if inbound:
                            packet = inbound.unprotect(packet)
                        queue.append(outgoing.protect(packet) if outgoing else packet)
                    # Cada direção tem seu próprio receptor, com a sessão negociada naquele sentido.
                    receiver = Endpoint(dst.address, dst.port, dst.ssrc, dst.secure, object(), dst.secret,
                                        inbound=dst.inbound, relay=dst.relay)
                    deliveries[receiver.sock] = iter([(wire, (SBC, receiver.relay)) for wire in queue])
                    coroutines.append(receiver.receive(src))
            async def recv(sock, _size):
                return next(deliveries[sock])
            loop = asyncio.get_running_loop()
            with patch.object(loop, "sock_recvfrom", recv):
                results = await asyncio.gather(*coroutines)
            self.assertEqual(sum(r["quadros"] for r in results), 2*calls*FRAMES)
            self.assertEqual(sum(r["autenticados_libsrtp"] for r in results), sum(security)*calls*FRAMES)
            for i, report in enumerate(results):
                tone = tone_frames(440 if i % 2 == 0 else 880)
                self.assertEqual(report["sha256_pcma"], sha256(b"".join(tone) * (FRAMES // len(tone))).hexdigest(), profile)


if __name__ == "__main__":
    main()
