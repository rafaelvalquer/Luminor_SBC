"""The opt-in r2 producer preserves routing decisions and the legacy writer."""

from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import test_routing_plan_v2 as v2


COMPILER = v2.ENGINE / "compile-trunks.py"
CDR = ["--cdr-socket", "/run/luminor-cdr/evi.sock", "--cdr-node", "fixture-node",
       "--cdr-generation", "0123456789abcdef0123456789abcdef",
       "--cdr-journal", "/run/luminor-cdr/events.log", "--routing-trace"]


class RoutingProvenanceTest(unittest.TestCase):
    def compile_pair(self, profile):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "source.json"
            source.write_bytes(json.dumps(profile, ensure_ascii=False).encode("utf-8"))
            configs = []
            for name, extra in (("r1", []), ("r2", ["--routing-trace-provenance"])):
                output = Path(directory) / f"{name}.cfg"
                result = subprocess.run([sys.executable, str(COMPILER), str(source), "--out", str(output), *CDR, *extra],
                                        capture_output=True)
                self.assertEqual(result.returncode, 0, result.stderr.decode("utf-8", errors="replace"))
                configs.append(output.read_bytes().decode("utf-8"))
            legacy, candidate = configs
            self.assertNotIn("routing-provenance-v2", legacy)
            self.assertNotIn("trace_egress_trunk", legacy)
            self.assertTrue(candidate.startswith("# luminor-requires: routing-provenance-v2\n"))
            row = re.search(r'pv_printf\(\$avp\(trace_attempt_row\), "(r2\|[^"]+)"\);', candidate)
            self.assertIsNotNone(row)
            fields = row.group(1).split("|")
            self.assertEqual((len(fields), fields[-2:]),
                             (18, ["$var(trace_egress)", sha256(source.read_bytes()).hexdigest()]))
            old_row = re.search(r'pv_printf\(\$avp\(trace_attempt_row\), "(r1\|[^"]+)"\);', legacy)
            self.assertEqual(fields[1:16], old_row.group(1).split("|")[1:])
            # The queue consumed by signaling remains exactly the same string.
            extract = lambda config: [line for line in config.splitlines() if line.strip().startswith("$b2b_logic.ctx(failover_uris) = ")]
            self.assertEqual(extract(legacy), extract(candidate))
            return legacy, candidate

    def test_direct_and_legacy_artifact_is_unchanged(self):
        legacy, candidate = self.compile_pair(deepcopy(v2.EXAMPLE))
        self.assertEqual(sha256(legacy.encode("utf-8")).hexdigest(),
                         "a70220a73c8aea99bf9266c6aa3216467aad2e1ebcbfb9838f33000a9040ed21")
        self.assertIn('$var(trace_selected_trunk) = "operator_a";', candidate)
        self.assertIn('$var(trace_selected_trunk) = "operator_b";', candidate)
        self.assertIn('$b2b_logic.ctx(trace_egress_trunk) = $var(trace_selected_trunk);', candidate)
        self.assertIn('$var(trace_egress) = "-";', candidate)

        # Different direct routes may use distinct configured names for the
        # same endpoint. Each route must keep its selected identity.
        aliases = deepcopy(v2.EXAMPLE)
        aliases["trunks"][2]["address"] = aliases["trunks"][1]["address"]
        _, candidate = self.compile_pair(aliases)
        self.assertIn('$var(trace_selected_trunk) = "operator_a";', candidate)
        self.assertIn('$var(trace_selected_trunk) = "operator_b";', candidate)

    def group_profile(self):
        profile = deepcopy(v2.EXAMPLE)
        profile["routes"] = [{"inbound": "pbx", "route_group": "operators", "number": "7000"}]
        profile["route_groups"] = {"operators": {"strategy": "priority", "currency": "BRL", "members": [
            {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 20},
            {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 10},
        ], "failover": {"retries": 1, "responses": [503]}}}
        return profile

    def test_static_retry_trunk_is_carried_beside_the_uri(self):
        legacy, candidate = self.compile_pair(self.group_profile())
        self.assertIn('$var(trace_selected_trunk) = "operator_a";', candidate)
        self.assertIn('$b2b_logic.ctx(trace_retry_trunks) = "operator_b|";', candidate)
        self.assertIn('$var(trace_retry_trunk) = $(b2b_logic.ctx(trace_retry_trunks){s.select,0,|});', candidate)
        self.assertIn('$b2b_logic.ctx(trace_egress_trunk) = $var(trace_retry_trunk);', candidate)
        self.assertIn('$b2b_logic.ctx(trace_retry_trunks) = NULL;', candidate)
        send = 'if (b2b_client_new("alternate", $var(retry_uri)) && b2b_bridge_retry("alternate")) {'
        self.assertIn(send, legacy)
        self.assertLess(candidate.index('$b2b_logic.ctx(trace_egress_trunk) = $var(trace_retry_trunk);'), candidate.index(send))

    def test_probe_queue_is_observed_without_switching_selection_mode(self):
        profile = self.group_profile()
        profile["route_groups"]["operators"]["availability"] = "probe"
        profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a", "operator_b"]}
        _, candidate = self.compile_pair(profile)
        self.assertIn('$var(healthy_queue) = "";', candidate)
        self.assertNotIn("routing_v2_probe_retry_1", candidate)
        self.assertIn('$var(healthy_trace_queue) = $var(healthy_trace_queue) + "operator_b|";', candidate)
        self.assertIn('$b2b_logic.ctx(trace_retry_trunks) = $var(healthy_trace_queue);', candidate)

    def test_weighted_and_tariff_selectors_preserve_the_selected_member(self):
        for strategy in ("weighted", "least_cost"):
            with self.subTest(strategy=strategy):
                profile = self.group_profile()
                group = profile["route_groups"]["operators"]
                del group["failover"]
                group["strategy"] = strategy
                if strategy == "weighted":
                    for index, member in enumerate(group["members"], 1):
                        member["weight"] = index
                else:
                    group["members"][1]["tariffs"] = [{"prefix": "7", "cost_micros_per_minute": 1,
                                                       "valid_from": "2026-01-01T00:00:00Z", "valid_until": "2026-02-01T00:00:00Z"}]
                _, candidate = self.compile_pair(profile)
                for name in ("operator_a", "operator_b"):
                    self.assertIn(f'$var(trace_selected_trunk) = "{name}";', candidate)

    def test_v2_probe_metadata_follows_the_contiguous_valid_retry_prefix(self):
        profile = v2.RoutingPlanCompilerTests().group_egress_profile()
        group = profile["route_groups"]["egress"]
        group["availability"] = "probe"
        profile["trunk_probes"] = {"interval": 5, "trunks": [member["trunk"] for member in group["members"]]}
        _, candidate = self.compile_pair(profile)
        self.assertIn('$var(routing_v2_selected_nap) = "operator_b";', candidate)
        self.assertIn('$var(trace_selected_trunk) = "operator_b";', candidate)
        self.assertIn('if ($var(routing_v2_retry_open) == 1 && $var(routing_v2_probe_retry_1) == 1)', candidate)
        self.assertIn('$var(routing_v2_trace_queue) = $var(routing_v2_trace_queue) + "operator_b|";', candidate)
        self.assertIn('$var(routing_v2_trace_queue) = $var(routing_v2_trace_queue) + "operator_c|";', candidate)
        self.assertIn('$b2b_logic.ctx(trace_retry_trunks) = $var(routing_v2_trace_queue);', candidate)

    def test_flag_requires_explicit_routing_journal_and_artifact(self):
        with TemporaryDirectory() as directory:
            output = Path(directory) / "rejected.cfg"
            example = v2.ENGINE / "templates" / "p1-trunks.example.json"
            for extra in ([], ["--routing-trace"], [part for part in CDR if part != "--routing-trace"]):
                with self.subTest(extra=extra):
                    result = subprocess.run([sys.executable, str(COMPILER), str(example), "--out", str(output),
                                             "--routing-trace-provenance", *extra], capture_output=True, text=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("--routing-trace-provenance requires", result.stderr)
                    self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
