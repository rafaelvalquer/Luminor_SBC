import unittest

from audit_docker_pair import compare, compare_cpu_budget, compare_matrix


class DockerPairTest(unittest.TestCase):
    def arms(self):
        dual = {"instances": 2, "start": "2026-12-27T12:00:00+00:00", "end": "2026-12-27T12:05:00+00:00",
                "active_calls_avg": 501.0, "caps": 10.0, "ng_packets_per_second": 50000, "cpu_us_per_packet": 16.0}
        control = dict(dual, instances=1, start="2026-12-27T12:10:00+00:00", end="2026-12-27T12:15:00+00:00",
                       cpu_us_per_packet=20.0)
        return (dual, {"quiet_ms": 160}), (control, {"quiet_ms": 160})

    def test_reports_dual_cost_relative_to_control_regardless_of_order(self):
        self.assertAlmostEqual(compare(self.arms()), -20.0)

    def test_rejects_profile_drift_load_drift_and_overlap(self):
        first, second = self.arms()
        with self.assertRaisesRegex(ValueError, "perfis diferentes.*quiet_ms"):
            compare((first, (second[0], {"quiet_ms": 0})))
        with self.assertRaisesRegex(ValueError, "carga entregue: ng_packets_per_second"):
            compare((first, (dict(second[0], ng_packets_per_second=49000), second[1])))
        with self.assertRaisesRegex(ValueError, "sobrepostas"):
            compare((second, first))

    def test_matrix_reports_four_instances_and_requires_distinct_topologies(self):
        dual, control = self.arms()
        base_metrics = {"container_cpu_us_per_ng_packet": 30.0, "rss_mib": 150.0,
                        "sip_p99_ms": 8.0, "rtp_p99_ms": 0.2}
        dual = (dict(dual[0], **base_metrics), dual[1])
        control = (dict(control[0], **base_metrics), control[1])
        quad = (dict(dual[0], instances=4, cpu_us_per_packet=15.0,
                     start="2026-12-27T12:20:00+00:00", end="2026-12-27T12:25:00+00:00"), dual[1])
        comparisons = compare_matrix((dual, control, quad))
        self.assertEqual([row["instances"] for row in comparisons], [2, 4])
        self.assertAlmostEqual(comparisons[1]["cpu_delta_percent"], -25.0)
        with self.assertRaisesRegex(ValueError, "topologias distintas"):
            compare_matrix((dual, control, (dict(quad[0], instances=1), quad[1])))

    def test_compares_cpu_budgets_only_with_fixed_generator_and_sbc_affinity_extension(self):
        small, large = (row for row, _ in self.arms())
        generator = {"shards": list(range(8)), "calls_per_shard": [60] * 8}
        common = {"docker_image": "image", "tested_source_sha256": {"runner": "digest"},
                  "generator_contract": generator, "container_cpu_us_per_ng_packet": 30.0,
                  "sipp_cpu_us_per_ng_packet": 9.0, "rss_mib": 150.0, "sip_p99_ms": 8.0, "rtp_p99_ms": 0.2}
        small = dict(small, **common, sbc_cpu_count=4)
        large = dict(large, **common, sbc_cpu_count=8, instances=2)
        shared = {str(cpu): {"role": "sbc"} for cpu in range(4)} | {"12": {"role": "gen"}}
        added = {str(cpu): {"role": "sbc"} for cpu in range(4, 8)}
        base = {"profile": {"sbc_cpus": "0-3", "calls": 128}, "cgroup": {"cpu.max": "max 100000"},
                "cpu_topology": {"cpus": shared, "cpuset": "0-3,12"}}
        expanded = dict(base, profile={"sbc_cpus": "0-7", "calls": 128},
                        cpu_topology={"cpus": shared | added, "cpuset": "0-7,12"})
        self.assertAlmostEqual(compare_cpu_budget(((small, base), (large, expanded)))["cpu_delta_percent"], 25.0)
        with self.assertRaisesRegex(ValueError, "mesmo gerador"):
            alternative = dict(generator, calls_per_shard=[59] * 8)
            compare_cpu_budget(((small, base), (dict(large, generator_contract=alternative), expanded)))
        with self.assertRaisesRegex(ValueError, "perfis diferentes.*runtime"):
            compare_cpu_budget(((small, dict(base, runtime="one")), (large, dict(expanded, runtime="two"))))
        with self.assertRaisesRegex(ValueError, "carga entregue"):
            compare_cpu_budget(((small, base), (dict(large, caps=8.0), expanded)))
        with self.assertRaisesRegex(ValueError, "adicionais apenas no SBC"):
            invalid = dict(expanded, cpu_topology={"cpus": shared | added | {"7": {"role": "gen"}}})
            compare_cpu_budget(((small, base), (large, invalid)))
