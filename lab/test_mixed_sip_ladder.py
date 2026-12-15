import tempfile
import unittest
from pathlib import Path

import mixed_sip_ladder as ladder


class Projection:
    def __init__(self, level):
        fields = "fixture-node|boot|trace|f"
        diag = "udp|300" if level == "diagnostic" else "|0"
        self.messages = [
            f"{fields}|{leg}|{direction}|{attempt}|{method}|{status}|{cseq}|{diag}"
            for leg, req, resp, attempt in (("ingress", "in", "out", 0), ("egress", "out", "in", 1))
            for method, direction, status, cseq in (
                ("INVITE", req, 0, 1), ("INVITE", resp, 200, 1), ("ACK", req, 0, 1),
                ("BYE", req, 0, 2), ("BYE", resp, 200, 2),
            )
        ]
        self.authorized = "fixture-node|boot|trace"

    def query(self, statement):
        return {
            "SELECT count(*) FROM luminor.sip_trace": "1",
            ladder.MESSAGES: "\n".join(self.messages),
            ladder.AUTHORIZED: self.authorized,
        }[statement]


class MixedSIPLadderTest(unittest.TestCase):
    def test_requires_authorized_calls_and_complete_dialogs(self):
        database = Projection("standard")
        self.assertEqual(ladder.verify_projection(database, "standard", 1)["messages"], 10)
        with self.assertRaisesRegex(RuntimeError, "trace count"):
            ladder.verify_projection(database, "essential", 0)
        database.authorized = "fixture-node|boot|another"
        with self.assertRaisesRegex(RuntimeError, "authorized inbound"):
            ladder.verify_projection(database, "standard", 1)
        database.authorized = "fixture-node|boot|trace"
        database.messages.pop()
        with self.assertRaisesRegex(RuntimeError, "message sequence"):
            ladder.verify_projection(database, "standard", 1)

    def test_diagnostic_metadata_is_profile_specific(self):
        database = Projection("diagnostic")
        self.assertEqual(ladder.verify_projection(database, "diagnostic", 1)["diagnostic_messages"], 10)
        with self.assertRaisesRegex(RuntimeError, "unexpected Diagnostic"):
            ladder.verify_projection(database, "standard", 1)
        database.messages[-1] = database.messages[-1].removesuffix("udp|300") + "|0"
        with self.assertRaisesRegex(RuntimeError, "lacks UDP"):
            ladder.verify_projection(database, "diagnostic", 1)

    def test_reads_actual_default_slog_format_and_rejects_drops(self):
        snapshot = ("2026/12/15 11:29:52 INFO SIP trace collector counters stored=10 invalid=0 "
                    "queue_full=0 trace_limit=0 identity_rejected=0 persist_errors=0 "
                    "prune_errors=0 pruned=0 profile_skipped=0\n")
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "sip-trace.log"
            log.write_text(snapshot)
            self.assertEqual(ladder.verify_counters(log, 10)["stored"], 10)
            log.write_text(snapshot.replace("queue_full=0", "queue_full=1"))
            with self.assertRaisesRegex(RuntimeError, "unexpected SIP Ladder collector counters"):
                ladder.verify_counters(log, 10)


if __name__ == "__main__":
    unittest.main()
