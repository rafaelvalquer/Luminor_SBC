from hashlib import sha256
from pathlib import Path
import unittest
from unittest.mock import patch

from hold_plan import RYZEN_PCMA_PROFILE, ResourceLimit, SafetyBudget, hold_plan
from pcma_shard_plan import (
    SBC_IP, UAC_IP, UAS_IP, fixture_config, make_plan, partition_media_ports, partition_signaling,
)


class PcmaShardPlanTest(unittest.TestCase):
    def test_divides_sip_and_rtp_ports_and_retains_global_storage_budget(self):
        budget = SafetyBudget(capture_mib=6144)
        with self.assertRaisesRegex(ResourceLimit, "descritores"):
            hold_plan(1024, 200, 60, budget, profile=RYZEN_PCMA_PROFILE)
        plan, pairs = make_plan(1024, 200, 60, 2, budget)
        self.assertEqual(plan.file_mib, 3959)
        self.assertEqual([pair.sip_port for pair in pairs], [5060, 5061])
        self.assertEqual([(pair.calls, pair.caps) for pair in pairs], [(512, 100), (512, 100)])
        for attr in ("uac_rtp", "uas_rtp"):
            left, right = [getattr(pair, attr) for pair in pairs]
            self.assertEqual(left[1] + 1, right[0])
            self.assertEqual(right[1] - right[0] + 1, 1024)
        with self.assertRaisesRegex(ValueError, "divisíveis"):
            make_plan(1024, 199, 60, 2, budget)
        with self.assertRaisesRegex(ResourceLimit, "Captura prevista"):
            make_plan(1024, 200, 60, 2, SafetyBudget())

    def test_uneven_calls_use_largest_pair_budget_and_contiguous_media_ranges(self):
        budget = SafetyBudget(capture_mib=12288)
        plan, pairs = make_plan(50, 4, 1800, 4, budget)
        self.assertEqual([(pair.calls, pair.caps) for pair in pairs],
                         [(13, 1), (13, 1), (12, 1), (12, 1)])
        self.assertEqual(plan.hold_s, 1800 + 13 + 13)
        self.assertEqual(plan.sipp_timeout_s, plan.hold_s + 13 + 25)
        for attr, lower in (("uac_rtp", 21000), ("uas_rtp", 22000)):
            ranges = [getattr(pair, attr) for pair in pairs]
            self.assertEqual(ranges, [(lower, lower + 25), (lower + 26, lower + 51),
                                      (lower + 52, lower + 75), (lower + 76, lower + 99)])
        with self.assertRaisesRegex(ResourceLimit, "descritores"):
            make_plan(50, 4, 1800, 4, SafetyBudget(capture_mib=12288, generator_fds=44))
        self.assertEqual(make_plan(50, 4, 1800, 4,
                                   SafetyBudget(capture_mib=12288, generator_fds=45))[0], plan)
        with self.assertRaisesRegex(ValueError, "pelo menos duas"):
            make_plan(7, 4, 60, 4, budget)

    def test_uneven_rate_guard_accounts_for_earlier_end_but_rejects_delayed_launch(self):
        _, pairs = make_plan(50, 4, 60, 4, SafetyBudget())

        def cohort(_, calls, seconds, leg, *, ports, include_extents, capture_skew_ns,
                   delay_shorter=False):
            del seconds, include_extents, capture_skew_ns
            shift = 500_000_000 if delay_shorter and 5062 in ports else 0
            start = 15_000_000_000 + shift
            end_invite = shift + (calls - 1) * 1_000_000_000
            return {"plateau_start_ns": start, "plateau_end_ns": start + 65_000_000_000,
                    "retransmissions": 0, "caps_observed": 1.0, "completed": calls,
                    "establishment_extents": {
                        "invite_ns": [shift, end_invite],
                        "answer_ns": [shift + 1_000_000, end_invite + 1_000_000],
                        "invite_200_ns": [1_000_000] * calls,
                        "call_ids": [f"{leg}-{ports}-{index}" for index in range(calls)],
                    }}

        with patch("pcma_shard_plan.verify", side_effect=cohort):
            result = partition_signaling(Path("sip.pcap"), pairs, 60)
        self.assertEqual(result["completed"], 50)
        self.assertAlmostEqual(result["caps_observed_between_pairs"], 46 / 12)
        self.assertEqual(result["caps_guard_normalized"], 4)
        with patch("pcma_shard_plan.verify",
                   side_effect=lambda *args, **kwargs: cohort(*args, **kwargs, delay_shorter=True)):
            with self.assertRaisesRegex(ValueError, "Taxa agregada"):
                partition_signaling(Path("sip.pcap"), pairs, 60)

    def test_config_only_rewrites_reviewed_source_and_keeps_explicit_pairs(self):
        _, pairs = make_plan(20, 4, 60, 2, SafetyBudget())
        original = (
            b'if ($si == "192.168.56.10" && $socket_in(proto) == "UDP" && $sp == 5060) {}\n'
            b'    if ($var(ingress_trunk) == "pbx" && $rU == "7000") {\n'
            b'        $ru = "sip:7001@192.168.56.31:5060";\n'
            b'    }\n    # END destination policy\n'
        )
        with self.assertRaisesRegex(ValueError, "perfil de origem"):
            fixture_config(original, pairs)
        with patch("pcma_shard_plan.SOURCE_SHA256", sha256(original).hexdigest()):
            generated = fixture_config(original, pairs)
        self.assertIn(b'$sp == 5060 || $sp == 5061', generated)
        self.assertIn(b'sip:7000@192.168.56.30:5060', generated)
        self.assertIn(b'sip:7000@192.168.56.30:5061', generated)
        self.assertIn(b'send_reply(404', generated)
        self.assertNotIn(b'192.168.56.31', generated)

    def test_global_rate_rejects_a_delayed_pair_with_common_plateau(self):
        _, pairs = make_plan(20, 4, 60, 2, SafetyBudget())
        def cohort(_, calls, seconds, leg, *, ports, include_extents, capture_skew_ns):
            self.assertEqual(capture_skew_ns, 10_000)
            del seconds, include_extents
            shift = 500_000_000 if 5061 in ports else 0
            start = 9_000_000_000 + shift
            return {"plateau_start_ns": start, "plateau_end_ns": start + 65_000_000_000,
                    "retransmissions": 0, "caps_observed": 2.0, "completed": calls,
                    "establishment_extents": {
                        "invite_ns": [shift, shift + 4_500_000_000],
                        "answer_ns": [shift + 1_000_000, shift + 4_501_000_000],
                        "invite_200_ns": [1_000_000] * calls,
                        "call_ids": [f"{leg}-{ports}-{index}" for index in range(calls)],
                    }}
        with patch("pcma_shard_plan.verify", side_effect=cohort):
            with self.assertRaisesRegex(ValueError, "Taxa agregada"):
                partition_signaling(Path("sip.pcap"), pairs, 60)
        def aligned(*args, **kwargs):
            result = cohort(*args, **kwargs)
            extent = result["establishment_extents"]
            extent["invite_ns"] = [0, 4_500_000_000]
            extent["answer_ns"] = [1_000_000, 4_501_000_000]
            return result
        with patch("pcma_shard_plan.verify", side_effect=aligned):
            result = partition_signaling(Path("sip.pcap"), pairs, 60)
        self.assertEqual(result["completed"], 20)
        self.assertEqual(result["caps_observed_between_pairs"], 4)
        self.assertEqual(result["window_end_ns"] - result["window_start_ns"], 60_000_000_000)
        self.assertEqual([pair["caps_configured"] for pair in result["partitions"]], [2, 2])
        def reused(*args, **kwargs):
            result = aligned(*args, **kwargs)
            result["establishment_extents"]["call_ids"] = [f"id-{n}" for n in range(10)]
            return result
        with patch("pcma_shard_plan.verify", side_effect=reused):
            with self.assertRaisesRegex(ValueError, "Call-ID repetido"):
                partition_signaling(Path("sip.pcap"), pairs, 60)

    def test_sdp_rejects_reused_sbc_port_even_with_unique_tuples(self):
        _, pairs = make_plan(4, 2, 60, 2, SafetyBudget())
        def ports(uac, uas, sbc_uac, sbc_uas):
            return {
                (UAC_IP, SBC_IP): {(uac, sbc_uac), (uac + 2, sbc_uac + 2)},
                (SBC_IP, UAC_IP): {(sbc_uac, uac), (sbc_uac + 2, uac + 2)},
                (UAS_IP, SBC_IP): {(uas, sbc_uas), (uas + 2, sbc_uas + 2)},
                (SBC_IP, UAS_IP): {(sbc_uas, uas), (sbc_uas + 2, uas + 2)},
            }
        first = ports(21000, 22000, 20000, 20004)
        with patch("pcma_shard_plan.sdp_ports", side_effect=[first, ports(21004, 22004, 20008, 20012)]):
            result = partition_media_ports(Path("sip.pcap"), pairs)
        self.assertEqual(len(result["sbc_uac"]), 4)
        with patch("pcma_shard_plan.sdp_ports", side_effect=[first, ports(21004, 22004, 20000, 20012)]):
            with self.assertRaisesRegex(ValueError, "reutilizou portas RTP"):
                partition_media_ports(Path("sip.pcap"), pairs)
