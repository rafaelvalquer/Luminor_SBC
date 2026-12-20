from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from bridge_internal_latency import Observation
import cohort_ng
from hold_sip import SBC, UAC, UAS


def sdp(host, port):
    return f"c=IN IP4 {host}\r\nm=audio {port} RTP/AVP 8"


class LifecycleTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.capture = Path(folder.name) / "call.pcap"
        self.capture.touch()
        self.decoded, self.requests, self.replies = {}, {}, {}
        self.caller, self.callee, self.samples = {}, {}, {}
        for i in (1, 2):
            call = str(i)
            src, dst, first, second = (base + i*2 for base in (21000, 22000, 30000, 31000))
            self.caller[src], self.callee[dst] = first, second
            self.samples[call] = {first, second}
            for j, stage in enumerate(("offer", "answer", "delete")):
                cookie = (34001, f"{call}-{stage}")
                req, resp = f"{call}-{stage}-req".encode(), f"{call}-{stage}-rsp".encode()
                self.requests[cookie] = Observation((10*j, 10*j), req)
                self.replies[cookie] = Observation((10*j+1, 10*j+1), resp)
                self.decoded[req] = {"command": stage, "call-id": call}
                self.decoded[resp] = {"result": "ok"}
                if stage != "delete":
                    self.decoded[req]["sdp"] = sdp(UAC, src) if stage == "offer" else sdp(UAS, dst)
                    self.decoded[resp]["sdp"] = sdp(SBC, second if stage == "offer" else first)

    def check(self):
        with (patch.object(cohort_ng, "collect", return_value=(None, None, self.requests, self.replies)),
              patch("cohort_ng.runpy.run_path", return_value={"decode": self.decoded.__getitem__})):
            return cohort_ng.verify_ng_lifecycle(self.capture, 22230, self.caller, self.callee, self.samples)

    def test_all_six_transactions(self):
        proof = self.check()
        self.assertEqual(proof["1"]["relay_uac"], 30002)
        self.assertEqual(proof["2"]["porta_uas"], 22004)

    def test_swapped_answers_between_sessions(self):
        self.decoded[b"1-answer-req"]["call-id"] = "2"
        self.decoded[b"2-answer-req"]["call-id"] = "1"
        with self.assertRaisesRegex(ValueError, "mesma sessão"):
            self.check()

    def test_swapped_rewritten_answers(self):
        self.decoded[b"1-answer-rsp"]["sdp"], self.decoded[b"2-answer-rsp"]["sdp"] = (
            self.decoded[b"2-answer-rsp"]["sdp"], self.decoded[b"1-answer-rsp"]["sdp"])
        with self.assertRaisesRegex(ValueError, "mesma sessão"):
            self.check()

    def test_delete_missing(self):
        self.requests.pop((34001, "2-delete"))
        with self.assertRaisesRegex(ValueError, "completos"):
            self.check()

    def test_delete_warning_or_non_ok(self):
        for reply in ({"result": "ok", "warning": "unknown session"}, {"result": "error"}):
            self.decoded[b"2-delete-rsp"] = reply
            with self.subTest(reply=reply), self.assertRaisesRegex(ValueError, "Resposta NG inválida"):
                self.check()

    def test_delete_before_answer(self):
        self.requests[34001, "1-delete"].stamp = (2, 2)
        with self.assertRaisesRegex(ValueError, "Cronologia"):
            self.check()
