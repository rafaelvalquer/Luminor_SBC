import unittest
from unittest.mock import Mock, patch

import run_bridge
from bridge_lifecycle import added_session, cancel_on_channels, query_generation, remove_confirmed, snapshot


class LifecycleInventoryTest(unittest.TestCase):
    def test_insertion_preserves_other_dialogues_on_both_ports(self):
        previous = {22230: {"survivor"}, 22231: {"neighbor"}}
        overlap = {22230: {"survivor", "pending"}, 22231: {"neighbor"}}
        self.assertEqual(added_session(previous, overlap, 22230), "pending")
        for invalid in ({22230: {"pending"}, 22231: {"neighbor"}},
                        {22230: {"survivor", "pending"}, 22231: {"other"}},
                        {22230: {"survivor"}, 22231: {"neighbor", "pending"}}):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "inventário"):
                added_session(previous, invalid, 22230)

    def test_cleanup_checks_each_daemon_instead_of_total_count(self):
        overlap = {22230: {"survivor", "pending"}, 22231: {"neighbor"}}
        moved = {22230: {"neighbor"}, 22231: {"survivor"}}
        expected = {22230: {"survivor"}, 22231: {"neighbor"}}
        with patch("bridge_lifecycle.snapshot", side_effect=[overlap, expected]) as observed:
            with patch("bridge_lifecycle.time.sleep"):
                self.assertEqual(remove_confirmed(overlap, 22230, "pending"), expected)
        self.assertEqual(observed.call_count, 2)
        self.assertIn("pending", overlap[22230])
        with patch("bridge_lifecycle.snapshot", side_effect=[moved, expected]) as observed:
            with self.assertRaisesRegex(ValueError, "outra sessão"):
                remove_confirmed(overlap, 22230, "pending")
        self.assertEqual(observed.call_count, 1)

    def test_snapshot_rejects_truncation_and_generation_requires_microseconds(self):
        with patch("bridge_lifecycle.ng.list_calls", return_value={"limit_reached": True, "calls": []}):
            with self.assertRaisesRegex(ValueError, "incompleto"):
                snapshot([22230])
        reply = {"created": 1780000000, "created_us": 322, "tags": {"peer": {}, "caller": {}}}
        with patch("bridge_lifecycle.ng.query", Mock(return_value=reply)):
            self.assertEqual(query_generation(22230, "active"), {
                "created": [1780000000, 322], "tags": ["caller", "peer"],
            })
            del reply["created_us"]
            with self.assertRaisesRegex(ValueError, "criação e tags"):
                query_generation(22230, "active")

    def test_waits_for_ringing_without_sdp_before_witness_and_cancel(self):
        caller = Mock(address="192.168.56.10")
        callee = Mock()
        call = Mock(legs=(caller, callee))
        sbc = ("192.168.56.20", 5060)
        provisional_sdp = b"INVITE sip:7000 SIP/2.0\r\n\r\nc=IN IP4 192.168.56.20\r\nm=audio 30002 RTP/AVP 8\r\n"
        callee.sip.recvfrom.return_value = (provisional_sdp, sbc)
        begin = Mock(return_value=(b"INVITE", [], "sip:7000", "Call-ID: cancel-in"))
        answer = Mock()
        cancel = Mock(return_value="cancel-out")
        expect = Mock(return_value=Mock(body=""))
        witness = Mock()
        sequence = Mock()
        for name, stage in (("answer", answer), ("expect", expect), ("witness", witness), ("cancel", cancel)):
            sequence.attach_mock(stage, name)
        driver = {"invite": begin, "SBC": sbc, "answer": answer, "cancel_pending": cancel}
        self.assertEqual(cancel_on_channels(call, "7000", driver, expect, witness), ["cancel-in", "cancel-out"])
        begin.assert_called_once_with("7000", caller.address, media_port=23000)
        self.assertEqual([stage[0] for stage in sequence.mock_calls], ["answer", "expect", "witness", "cancel"])
        witness.assert_called_once_with(30002)
