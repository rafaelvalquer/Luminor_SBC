from unittest import TestCase

from sip_only_probe import SBC, UAC, UAS, classification, media_lines, observations, sdp, wire


EMPTY = {"antes": 0, "apos": 0, "apos_drenagem": 0}


def packet(src, dst, start, *, leg="a", to_tag=True, body=None):
    via = (f"Via: SIP/2.0/UDP {UAC}:5060;branch=z9hG4bK{leg};rport"
           if start.startswith(("INVITE ", "ACK "))
           else f"Via: SIP/2.0/UDP {UAC}:5060;branch=z9hG4bK{leg};received={UAC};rport=5060")
    to = "To: <sip:7000@lab>" + (";tag=callee" if to_tag else "")
    method = "ACK" if start.startswith("ACK ") else "INVITE"
    headers = [start, via, "From: <sip:6000@lab>;tag=caller", to, f"Call-ID: {leg}@lab", f"CSeq: 1 {method}"]
    if body is not None:
        headers.append("Content-Type: application/sdp")
    return src, dst, "5060", "5060", wire(headers, body or "")


class SipOnlyProbeTest(TestCase):
    def test_sdp_distinguishes_absent_body_from_zero_media_offer(self):
        self.assertIsNone(media_lines(wire(["SIP/2.0 200 OK"])))
        self.assertEqual(media_lines(packet(UAC, SBC, "INVITE sip:7000@lab SIP/2.0", body=sdp(UAC, "sem-m"))[-1]), [])
        self.assertEqual(media_lines(packet(UAC, SBC, "INVITE sip:7000@lab SIP/2.0",
                                            body=sdp(UAC, "porta-zero"))[-1]), ["m=audio 0 RTP/AVP 8"])

    def test_503_with_correlated_ack_is_rejection_even_if_ng_leaks_session(self):
        pak = [
            packet(UAC, SBC, "INVITE sip:7000@lab SIP/2.0", to_tag=False, body=sdp(UAC, "sem-m")),
            packet(SBC, UAC, "SIP/2.0 100 Trying", to_tag=False),
            ("127.0.0.1", "127.0.0.1", "40000", "2223", b'offer {"command":"offer"}'),
            ("127.0.0.1", "127.0.0.1", "2223", "40000", b'offer {"result":"error","error-reason":"Error rewriting SDP"}'),
            packet(SBC, UAC, "SIP/2.0 503 Service Unavailable"),
            packet(UAC, SBC, "ACK sip:7000@lab SIP/2.0"),
        ]
        received = observations(pak, "sem-m")
        self.assertEqual(received["sip_respostas_uac"], [100, 503])
        self.assertFalse(received["invite_chegou_ao_uas"])
        self.assertEqual(received["ng_erros"], ["Error rewriting SDP"])
        self.assertEqual(received["pacotes"]["rtp"], 0)
        self.assertEqual(classification(received, {**EMPTY, "apos": 1}, False), "REJEITADO_NO_RUNTIME_TESTADO")
        self.assertEqual(classification(observations(pak[:-1], "sem-m"), EMPTY, False), "NEGATIVA_SEM_ACK")

    def test_completed_zero_port_exchange_requires_no_media_or_ng(self):
        key = "porta-zero"
        pak = [
            packet(UAC, SBC, "INVITE sip:7000@lab SIP/2.0", to_tag=False, body=sdp(UAC, key)),
            packet(SBC, UAS, "INVITE sip:7000@lab SIP/2.0", leg="b", to_tag=False, body=sdp(SBC, key)),
            packet(UAS, SBC, "SIP/2.0 200 OK", leg="b", body=sdp(UAS, key)),
            packet(SBC, UAC, "SIP/2.0 200 OK", body=sdp(SBC, key)),
        ]
        received = observations(pak, key)
        self.assertTrue(received["invite_chegou_ao_uas"])
        self.assertEqual(received["sip_respostas_uas"], [200])
        self.assertTrue(received["sdp_pernas_sem_midia"])
        self.assertEqual(classification(received, EMPTY, True), "PASS_SIP_ONLY_FUNCIONAL")
        self.assertEqual(classification(received, EMPTY, False), "SIP_ESTABELECIDO_SEM_PROVA_COMPLETA")
        with_rtp = observations([*pak, (SBC, UAC, "20000", "21000", b"\x80\x08" + bytes(170))], key)
        self.assertEqual(with_rtp["pacotes"]["rtp"], 1)
        self.assertEqual(classification(with_rtp, EMPTY, True), "SIP_ESTABELECIDO_SEM_PROVA_COMPLETA")
        self.assertEqual(classification({**received, "ng_comandos": ["offer"]}, EMPTY, True),
                         "SIP_ESTABELECIDO_COM_ATIVIDADE_NG")
        self.assertEqual(classification(observations(pak[:1], key), EMPTY, False), "SEM_RESPOSTA_FINAL")
