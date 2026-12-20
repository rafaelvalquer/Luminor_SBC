from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from hold_sip import analyze, Packet, verify


NANOSECONDS = 1_000_000_000


def message(call, ms, method, status=None, *, seq=None, branch=None, to_tag=None):
    default_branch = "invite" if method == "INVITE" else method.lower()
    return Packet(
        ms * 1_000_000, "192.168.56.10" if status is None else "192.168.56.20", call,
        seq if seq is not None else (2 if method == "BYE" else 1),
        method, method if status is None else "", status, f"from-{call}",
        to_tag if to_tag is not None else ("" if method == "INVITE" and status is None else f"to-{call}"),
        branch or default_branch,
    )


def call(call_id, invite, invite_ok, ack, bye):
    return [
        message(call_id, invite, "INVITE"),
        message(call_id, invite_ok, "INVITE", 200),
        message(call_id, ack, "ACK"),
        message(call_id, bye, "BYE"),
        message(call_id, bye + 5, "BYE", 200),
    ]


def capture_rows(packets):
    rows = "\n".join("\t".join(map(str, (
        f"{packet.at // NANOSECONDS}.{packet.at % NANOSECONDS + 1:09d}", packet.source,
        packet.call_id, packet.seq, packet.method, packet.request, packet.status or "",
        packet.from_tag, packet.to_tag, packet.branch,
    ))) for packet in packets)
    return rows


class HoldSipTest(unittest.TestCase):
    def test_window_is_centered_between_all_established_and_first_bye(self):
        packets = sorted(call("a", 0, 100, 110, 10_000) + call("b", 115, 315, 1_000, 9_000),
                         key=lambda packet: packet.at)
        report = analyze(packets, 2, 4)
        self.assertEqual((report["min_established"], report["max_established"]), (2, 2))
        self.assertEqual((report["attempts"], report["completed"], report["failed"]), (2, 2, 0))
        self.assertEqual(report["plateau_start_ns"], NANOSECONDS)
        self.assertEqual(report["plateau_end_ns"], 9 * NANOSECONDS)
        self.assertEqual(report["window_start_ns"], 3 * NANOSECONDS)
        self.assertEqual(report["window_end_ns"], 7 * NANOSECONDS)
        self.assertEqual(report["invite_200_ms"], {"p50": 100, "p95": 200, "p99": 200})
        self.assertAlmostEqual(report["caps_observed"], 1000 / 115)
        self.assertAlmostEqual(report["cps_established_observed"], 1000 / 215)

    def test_local_capture_allows_one_tick_only_between_distinct_dialogs(self):
        first = call("a", 0, 100, 110, 5_000)
        second = call("b", 101, 102, 103, 5_001)
        second[0] = replace(second[0], at=first[1].at - 1000)
        ordered = [first[0], first[1], *second[:3], *sorted(first[2:] + second[3:], key=lambda p: p.at)]
        with self.assertRaisesRegex(ValueError, "retrocedeu"):
            analyze(ordered, 2, 1)
        report = analyze(ordered, 2, 1, capture_skew_ns=1000)
        self.assertEqual(report["capture_time_inversions"], 1)
        self.assertEqual(report["capture_max_skew_ns"], 1000)
        with self.assertRaisesRegex(ValueError, "retrocedeu"):
            analyze(ordered, 2, 1, capture_skew_ns=999)
        bounded = [first[0], first[1], replace(second[0], at=first[1].at - 10_000), *ordered[3:]]
        self.assertEqual(analyze(bounded, 2, 1, capture_skew_ns=10_000)["capture_max_skew_ns"], 10_000)
        too_far = [*bounded]
        too_far[2] = replace(too_far[2], at=too_far[2].at - 1)
        with self.assertRaisesRegex(ValueError, "retrocedeu"):
            analyze(too_far, 2, 1, capture_skew_ns=10_000)
        same_dialog = [first[0], first[1], replace(first[2], at=first[1].at - 1), *first[3:]]
        with self.assertRaisesRegex(ValueError, "retrocedeu"):
            analyze(same_dialog, 1, 1, capture_skew_ns=1000)

    def test_observed_rates_need_distinct_timestamps(self):
        packets = call("a", 0, 100, 110, 5_000)
        single = analyze(packets, 1, 1)
        self.assertIsNone(single["caps_observed"])
        self.assertIsNone(single["cps_established_observed"])
        packets = sorted(packets + call("b", 0, 100, 110, 5_000), key=lambda packet: packet.at)
        simultaneous = analyze(packets, 2, 1)
        self.assertIsNone(simultaneous["caps_observed"])
        self.assertIsNone(simultaneous["cps_established_observed"])

    def test_duplicate_messages_do_not_extend_window(self):
        packets = call("a", 0, 100, 110, 3_000)
        packets.extend((
            message("a", 80, "INVITE"), message("a", 105, "INVITE", 200), message("a", 120, "ACK"),
            message("a", 3_010, "BYE"), message("a", 3_015, "BYE", 200),
        ))
        report = analyze(sorted(packets, key=lambda packet: packet.at), 1, 1)
        self.assertEqual(report["retransmissions"], 5)
        self.assertEqual(report["plateau_end_ns"], 3 * NANOSECONDS)
        self.assertEqual(report["completed"], 1)

    def test_incomplete_dialog_or_insufficient_overlap_invalidates(self):
        with self.assertRaisesRegex(ValueError, "200 BYE"):
            analyze(call("a", 0, 100, 110, 5_000)[:-1], 1, 1)
        with self.assertRaisesRegex(ValueError, "patamar"):
            analyze(call("a", 0, 100, 110, 900), 1, 1)
        with self.assertRaisesRegex(ValueError, "patamar"):
            analyze(call("a", 0, 100, 110, 2_000) + call("b", 2_500, 2_600, 2_700, 5_000), 2, 1)
        with self.assertRaisesRegex(ValueError, "tentativas"):
            analyze(call("a", 0, 100, 110, 900), 2, 1)

    def test_reused_call_id_or_mismatched_response_transaction_invalidates(self):
        packets = call("a", 0, 100, 110, 5_000)
        with self.assertRaisesRegex(ValueError, "outra transação INVITE"):
            analyze(packets[:1] + [message("a", 50, "INVITE", branch="other")] + packets[1:], 1, 1)
        with self.assertRaisesRegex(ValueError, "BYE correspondente"):
            analyze(packets[:-1] + [message("a", 5_005, "BYE", 200, branch="other")], 1, 1)
        with self.assertRaisesRegex(ValueError, "tag de destino"):
            analyze(packets[:2] + [message("a", 110, "ACK", to_tag="other")] + packets[3:], 1, 1)
        with self.assertRaisesRegex(ValueError, "resposta final 200"):
            analyze(packets[:1] + [message("a", 110, "INVITE", 486)], 1, 1)

    def test_uas_counts_egress_dialog_and_filters_out_first_leg(self):
        packets = [replace(packet, source="192.168.56.20" if packet.status is None else "192.168.56.30",
                           seq=packet.seq + 60)
                   for packet in call("b2b", 0, 100, 110, 5_000)]
        with patch("hold_sip.subprocess.run", return_value=SimpleNamespace(stdout=capture_rows(packets))) as run:
            report = verify(Path("capture.pcap"), 1, 1, leg="uas")
        self.assertEqual(report["completed"], 1)
        self.assertEqual(report["invite_200_ms"]["p99"], 100)
        display_filter = run.call_args.args[0]
        display_filter = display_filter[display_filter.index("-Y") + 1]
        self.assertIn("ip.src == 192.168.56.20 && ip.dst == 192.168.56.30", display_filter)
        self.assertIn("ip.src == 192.168.56.30 && ip.dst == 192.168.56.20", display_filter)
        self.assertNotIn("192.168.56.10", display_filter)
        with self.assertRaisesRegex(ValueError, "requisição SIP fora da perna"):
            analyze(packets, 1, 1)
        with self.assertRaisesRegex(ValueError, "resposta SIP fora da perna"):
            analyze(packets[:1] + [replace(packets[1], source="192.168.56.10")] + packets[2:], 1, 1, leg="uas")

    def test_parser_keeps_nanoseconds_and_uses_first_leg_filter(self):
        packets = call("a", 0, 100, 110, 5_000)
        rows = capture_rows(packets)
        with patch("hold_sip.subprocess.run", return_value=SimpleNamespace(stdout=rows)) as run:
            report = verify(Path("capture.pcap"), 1, 1)
        self.assertEqual(report["plateau_start_ns"], 110_000_001)
        command = run.call_args.args[0]
        filter_text = command[command.index("-Y") + 1]
        self.assertIn("ip.src == 192.168.56.10 && ip.dst == 192.168.56.20", filter_text)
        self.assertIn("ip.src == 192.168.56.20 && ip.dst == 192.168.56.10", filter_text)
        self.assertNotIn("192.168.56.30", filter_text)


if __name__ == "__main__":
    unittest.main()
