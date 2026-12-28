"""Controles negativos do vínculo de relógios na sonda NG."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_ng_probe import correlate, read_probe
from ng_probe import DEADLINE_NS, PERIOD_NS


class NgProbeAuditTest(unittest.TestCase):
    def setUp(self):
        self.cookie = b"0123456789abcdef12345678"
        self.row = {"port": 22250, "status": "pong", "mono_send_ns": 10_000_000,
                    "mono_reply_ns": 11_000_000, "rtt_ns": 1_000_000, "wall_send_ns": 20_000_000,
                    "scheduled_mono_ns": 9_990_000, "batch_start_mono_ns": 10_000_000}
        self.request = self.cookie, "request"
        self.reply = self.cookie, "reply"
        self.mono = {self.request: (10_100_000, 1, 31000, b"request"),
                     self.reply: (10_800_000, 2, 31000, b"reply")}
        self.wall = {self.request: (20_100_000, 20, 31000, b"request"),
                     self.reply: (20_800_000, 21, 31000, b"reply")}

    def test_reports_distinct_delays_at_the_probe_and_on_the_wire(self):
        sample, = correlate({self.cookie: self.row}, self.mono, self.wall)
        self.assertEqual(sample["pre_wire_ns"], 100_000)
        self.assertEqual(sample["wire_rtt_ns"], 700_000)
        self.assertEqual(sample["post_wire_ns"], 200_000)
        self.assertEqual(sample["probe_rtt_ns"], 1_000_000)
        self.assertEqual(sample["reply_wall_frame"], 21)

    def test_wire_reply_does_not_promote_a_user_timeout(self):
        self.row["status"] = "timeout"
        sample, = correlate({self.cookie: self.row}, self.mono, self.wall)
        self.assertEqual(sample["status"], "timeout")
        self.assertEqual(sample["wire_pong_without_observation"], "before_deadline")
        _, number, local, fingerprint = self.mono[self.reply]
        self.mono[self.reply] = self.row["batch_start_mono_ns"] + DEADLINE_NS, number, local, fingerprint
        sample, = correlate({self.cookie: self.row}, self.mono, self.wall)
        self.assertEqual(sample["wire_pong_without_observation"], "after_deadline")

    def test_rejects_divergent_capture_and_impossible_order(self):
        with self.assertRaisesRegex(ValueError, "divergiram"):
            list(correlate({self.cookie: self.row}, self.mono, {self.request:self.wall[self.request]}))
        self.row["mono_reply_ns"] = 10_700_000
        with self.assertRaisesRegex(ValueError, "resposta anterior"):
            list(correlate({self.cookie: self.row}, self.mono, self.wall))

    def test_rejects_wrong_ephemeral_port(self):
        for evidence in (self.wall,self.mono):
            at, ordinal, _, fingerprint = evidence[self.reply]
            evidence[self.reply] = at, ordinal, 31001, fingerprint
        with self.assertRaisesRegex(ValueError, "porta de retorno"):
            list(correlate({self.cookie: self.row}, self.mono, self.wall))

    def test_rejects_partial_batch_even_with_terminal_record(self):
        with TemporaryDirectory() as directory:
            probe = Path(directory) / "ng-diagnostic.jsonl"
            start = {"kind":"start","ports":[22250,22251],"period_ns":PERIOD_NS,"deadline_ns":DEADLINE_NS,
                     "started_mono_ns":9_000_000}
            row = {**self.row,"kind":"ping","cookie":self.cookie.decode(),"rtt_ns":1_000_000}
            end = {"kind":"end","coverage_incomplete":False,"batches":1,"ended_mono_ns":12_000_000}
            probe.write_text("\n".join(json.dumps(event) for event in (start,row,end)),encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cobertura da sonda incompletos"):
                read_probe(probe)

    def test_rejects_end_before_pong_in_an_earlier_port_row(self):
        with TemporaryDirectory() as directory:
            probe = Path(directory) / "ng-diagnostic.jsonl"
            start = {"kind":"start","ports":[22250,22251],"period_ns":PERIOD_NS,"deadline_ns":DEADLINE_NS,
                     "started_mono_ns":9_000_000}
            first = {**self.row,"kind":"ping","cookie":self.cookie.decode()}
            second = {**first,"port":22251,"cookie":"0"*24,"status":"timeout","mono_send_ns":10_000_200}
            second.pop("mono_reply_ns")
            second.pop("rtt_ns")
            end = {"kind":"end","coverage_incomplete":False,"batches":1,"ended_mono_ns":10_000_300}
            probe.write_text(chr(10).join(json.dumps(event) for event in (start,first,second,end)),encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "cobertura da sonda incompletos"):
                read_probe(probe)


if __name__ == "__main__":
    unittest.main()
