from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_rc2_cpu_budget import compare, verify_audio, verify_topology
from run import digest


def arms():
    original = {number: {"role": "sbc", "smt": str(number)} for number in range(4)}
    other = {12: {"role": "gen", "smt": "12"}, 14: {"role": "sip_rtp_capture", "smt": "14"}}
    additional = {number: {"role": "sbc", "smt": str(number)} for number in range(4, 8)}
    identity = {"mode": "standard", "sources": {"runner": "abc"}, "image": "image",
                "runtime_hashes": {"rtpengine": "hash"}, "argv": ["--poller-size=128", "--port-max=14000"],
                "fixtures": {"uac": "pcma", "uas": "g729"}, "scenarios": {"uas": "hash"},
                "parameters": {"capture": "sip", "gen_cpus": [12]}}
    small = {"sbc_cpu_count": 4, "sbc_cpus": list(original), "cpu_inventory": original | other,
             "cpuset": [*original, *other], "start": "2026-12-27T12:00:00+00:00", "end": "2026-12-27T12:01:00+00:00",
             "attempts": 100, "calls": 100, "active_calls_avg": 16, "caps": 10, "cps": 10, "ng_packets_per_second": 1600,
             "cpu_us_per_packet": 20, "sipp_cpu_us_per_packet": 5, "container_cpu_us_per_packet": 30}
    large = dict(small, sbc_cpu_count=8, sbc_cpus=[*original, *additional], cpu_inventory=original | additional | other,
                 cpuset=[*original, *additional, *other], start="2026-12-27T12:01:30+00:00", end="2026-12-27T12:02:30+00:00",
                 cpu_us_per_packet=15)
    return (small, identity), (large, deepcopy(identity))


class CpuComparisonTest(unittest.TestCase):
    def test_compares_chronological_orders_within_one_percent(self):
        first, second = arms()
        second[0]["calls"] = 101
        report = compare((first, second))
        self.assertEqual(report["added_sbc_cpus"], [4, 5, 6, 7])
        self.assertEqual(report["comparison_1x8_vs_1x4_percent"]["cpu_us_per_packet"], -25)
        first[0].update(start="2026-12-27T12:03:00+00:00", end="2026-12-27T12:04:00+00:00")
        self.assertEqual(compare((second, first))["comparison_1x8_vs_1x4_percent"]["cpu_us_per_packet"], -25)

    def test_rejects_changes_to_sources_image_elf_or_profile(self):
        for name, changed in (("sources", {}), ("image", "other-image"), ("runtime_hashes", {"rtpengine": "other"}),
                              ("argv", ["--poller-size=16"]), ("fixtures", {"uac": "other"}),
                              ("scenarios", {}), ("parameters", {"capture": "changed"})):
            with self.subTest(field=name):
                first, second = arms()
                second[1][name] = changed
                with self.assertRaisesRegex(ValueError, name):
                    compare((first, second))

    def test_rejects_overlap_or_delivered_load_drift(self):
        first, second = arms()
        with self.assertRaisesRegex(ValueError, "cronológica"):
            compare((second, first))
        second[0]["ng_packets_per_second"] = 1617
        with self.assertRaisesRegex(ValueError, "ng_packets_per_second"):
            compare((first, second))

    def test_rejects_changed_generator_or_repurposed_idle_cpu(self):
        first, second = arms()
        second[0]["cpu_inventory"][12] = {"role": "gen", "smt": "12-13"}
        with self.assertRaisesRegex(ValueError, "demais papéis"):
            compare((first, second))
        first, second = arms()
        first[0]["cpuset"].append(4)
        with self.assertRaisesRegex(ValueError, "quatro vCPUs"):
            compare((first, second))


class VerificationTest(unittest.TestCase):
    def test_checks_both_observed_topologies_and_poller_affinities(self):
        argv = ["rtpengine", "--num-threads=4", "--poller-size=128", "--port-max=14000"]
        snapshot = {"argv": argv, "pollers": [{"tid": number, "cpus": [0, 1, 2, 3]} for number in range(4)]}
        library = "/codec/libbcg729.so.0"
        result = {"parameters": {"rc2_lib": library}, "hashes_inputs": {"rtpengine": "verified-sha"},
                  "window": {"start_epoch": 10, "end_epoch": 40},
                  "rtpengine_topology": {"verified": True, "expect_io_uring": False,
                                         "expected_media_epolls": 1, "media_epolls": ["4"],
                                         "expected_poller_threads": 4, "executable_sha256": "verified-sha",
                                         "loaded_libraries": [library], "version": "v1",
                                         "startup": dict(deepcopy(snapshot), epoch=9),
                                         "sustained": dict(deepcopy(snapshot), epoch=20)}}
        self.assertEqual(verify_topology(result, 4, 128, {0, 1, 2, 3})[0],
                         ["rtpengine", "--poller-size=128", "--port-max=14000"])
        result["rtpengine_topology"]["sustained"]["pollers"][2]["cpus"] = [3, 4, 5, 6]
        with self.assertRaisesRegex(ValueError, "afinidade"):
            verify_topology(result, 4, 128, {0, 1, 2, 3})

    def test_binds_audio_to_result_capture_and_both_expected_directions(self):
        with TemporaryDirectory() as directory:
            bridge = Path(directory)
            path = bridge / "sample.pcap"
            path.write_bytes(b"pcap fixture")
            fingerprint = digest(path)
            result = {"parameters": {"rtp_sample_count": 1, "shards": [{"uac_ip": "10.0.0.1", "uas_ip": "10.0.0.2"}]},
                      "fixtures": {"uac": {"codec": "PCMA", "frequency_hz": 440},
                                   "uas": {"codec": "G729", "frequency_hz": 880}},
                      "rtp_samples": [{"capture_file": {"path": "sample.pcap", "sha256": fingerprint},
                                       "packet_cap_hit": False, "capture_log_dropped": "0 packets dropped by kernel"}]}
            tested = [{"pass": True, "windows": 3, "matched": 3}]
            audio = {"status": "PASS_SAMPLED_STEADY_TONES", "result_sha256": "result",
                     "captures": [{"capture_sha256": fingerprint, "directions": [
                         {"destination": "10.0.0.1", "codec": "PCMA", "frequency_hz": 880,
                          "wrong_codec_datagrams": 0, "tested": tested},
                         {"destination": "10.0.0.2", "codec": "G729", "frequency_hz": 440,
                          "wrong_codec_datagrams": 0, "tested": tested}]}]}
            manifest = {"sample.pcap": fingerprint}
            self.assertEqual(verify_audio(audio, result, "result", bridge, manifest), 6)
            with self.assertRaisesRegex(ValueError, "outro resultado"):
                verify_audio(audio, result, "different-result", bridge, manifest)
            audio["captures"][0]["directions"].pop()
            with self.assertRaisesRegex(ValueError, "direções"):
                verify_audio(audio, result, "result", bridge, manifest)


if __name__ == "__main__":
    unittest.main()
