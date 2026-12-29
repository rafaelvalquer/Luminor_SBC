import unittest

from bridge_config import ENGAGE, INIT, SOCKET
from capacity_config import capacity_layout


class CapacityShardTests(unittest.TestCase):
    def test_eight_shards_preserve_four_cpu_media_budget(self):
        plan = capacity_layout([16, 18, 20, 22], 2, 688, shards=8)
        self.assertEqual(plan.shard_count, 8)
        self.assertEqual([daemon.cpus for daemon in plan.daemons], [(16, 18), (20, 22)])
        self.assertEqual(list(plan.trunk_sets.values()), [50, 51] * 4)
        self.assertEqual(list(plan.targets.values()), [344, 344])


class CapacityLayoutTest(unittest.TestCase):
    def test_rotating_four_relays_changes_only_cpu_assignment(self):
        cpus = [16, 18, 20, 22]
        control = capacity_layout(cpus, 4, 752, shards=8)
        rotated = capacity_layout(cpus[1:] + cpus[:1], 4, 752, shards=8)
        self.assertEqual([d.cpus for d in rotated.daemons], [(18,), (20,), (22,), (16,)])
        original = control.evidence()
        updated = rotated.evidence()
        for before, after in zip(original["daemons"], updated["daemons"], strict=True):
            del before["cpus"], after["cpus"]
        self.assertEqual(original, updated)

    def test_same_four_shards_and_media_reservation_in_each_arm(self):
        base = "\n".join((SOCKET, "    # END ingress policy", "    # END destination policy",
                          ENGAGE, INIT, ""))
        for size in (1, 2, 4):
            with self.subTest(size=size):
                plan = capacity_layout([16, 18, 20, 22], size, 128)
                self.assertEqual(plan.daemons[0].port_min, 32000)
                self.assertEqual(plan.daemons[-1].port_max, 32639)
                self.assertEqual(sum(plan.targets.values()), 128)
                self.assertEqual([cpu for daemon in plan.daemons for cpu in daemon.cpus], [16, 18, 20, 22])
                self.assertEqual(list(plan.trunk_sets.values()), [50 + i % size for i in range(4)])
                rendered = plan.render(base)
                self.assertNotIn(SOCKET, rendered)
                for daemon in plan.daemons:
                    self.assertIn(f"{daemon.set_id} == udp:127.0.0.1:{daemon.ng_port}", rendered)
                    self.assertIn(f'rtp_relay_engage("rtpengine", {daemon.set_id})', rendered)

    def test_rejects_unbalanced_target_and_invalid_trunk(self):
        with self.assertRaises(ValueError):
            capacity_layout([16, 18, 20, 22], 2, 129)
        plan = capacity_layout([16, 18, 20, 22], 1, 128)
        plan.trunk_sets['pbx"'] = 50
        with self.assertRaisesRegex(ValueError, "trunk inválido"):
            plan.render("")

    def test_port_reserve_expands_pools_without_changing_calls_or_workers(self):
        cpus = [16, 18, 20, 22]
        baseline = capacity_layout(cpus, 2, 128)
        expanded = capacity_layout(cpus, 2, 128, port_reserve_pct=100)
        self.assertEqual(expanded.targets, baseline.targets)
        self.assertEqual(expanded.trunk_sets, baseline.trunk_sets)
        self.assertEqual([(daemon.ng_port, daemon.cpus) for daemon in expanded.daemons],
                         [(daemon.ng_port, daemon.cpus) for daemon in baseline.daemons])
        self.assertEqual([(daemon.port_min, daemon.port_max) for daemon in expanded.daemons],
                         [(32000, 32511), (32512, 33023)])

    def test_rc1_keeps_full_media_pools_during_a_functional_canary(self):
        cpus = [16, 18, 20, 22]
        canary = capacity_layout(cpus, 4, 32, rc1_ports=True)
        full = capacity_layout(cpus, 4, 1500, rc1_ports=True)
        self.assertEqual(canary.daemons, full.daemons)
        self.assertEqual(list(canary.targets.values()), [8] * 4)
        self.assertEqual(list(full.targets.values()), [375] * 4)
        self.assertEqual([(d.port_min, d.port_max) for d in full.daemons],
                         [(24000, 25875), (25876, 27751), (27752, 29627), (29628, 31503)])
        with self.assertRaises(ValueError):
            capacity_layout(cpus, 2, 32, rc1_ports=True)
        with self.assertRaises(ValueError):
            capacity_layout(cpus, 4, 1504, rc1_ports=True)

    def test_native_shares_a_set_without_changing_pools_or_workers(self):
        base = "\n".join((SOCKET, "    # END ingress policy", "    # END destination policy",
                          ENGAGE, INIT, ""))
        cpus = [16, 18, 20, 22]
        control = capacity_layout(cpus, 2, 128)
        native = capacity_layout(cpus, 2, 128, native=True)
        self.assertEqual([(d.ng_port, d.port_min, d.port_max, d.cpus) for d in control.daemons],
                         [(d.ng_port, d.port_min, d.port_max, d.cpus) for d in native.daemons])
        self.assertEqual(set(native.trunk_sets.values()), {50})
        rendered = native.render(base)
        self.assertIn("50 == udp:127.0.0.1:22250 udp:127.0.0.1:22251", rendered)
        self.assertEqual(rendered.count('rtp_relay_engage("rtpengine", 50)'), 1)

    def test_rc1_c2000_reserves_exact_pools_without_changing_ng_or_cpu_budget(self):
        cpus = [16, 18, 20, 22]
        plan = capacity_layout(cpus, 4, 2000, rc1_ports=True)
        self.assertEqual(list(plan.targets.items()), [(22250 + i, 500) for i in range(4)])
        self.assertEqual([d.cpus for d in plan.daemons], [(cpu,) for cpu in cpus])
        self.assertEqual([(d.port_min, d.port_max) for d in plan.daemons],
                         [(22400, 24899), (24900, 27399), (27400, 29899), (29900, 32399)])
        self.assertEqual(plan.trunk_sets, {f"pbx_{i}": 50 + i for i in range(4)})
        for instances, calls in ((1, 2000), (2, 2000), (4, 1996), (4, 2004)):
            with self.subTest(instances=instances, calls=calls), self.assertRaises(ValueError):
                capacity_layout(cpus, instances, calls, rc1_ports=True)

    def test_rc1_c2400_preserves_the_cpu_budget_and_avoids_control_ports(self):
        cpus = [16, 18, 20, 22]
        plan = capacity_layout(cpus, 4, 2400, rc1_ports=True)
        self.assertEqual(list(plan.targets.items()), [(22250 + i, 600) for i in range(4)])
        self.assertEqual([d.cpus for d in plan.daemons], [(cpu,) for cpu in cpus])
        self.assertEqual([(d.port_min, d.port_max) for d in plan.daemons],
                         [(19000, 21999), (22254, 25253), (25254, 28253), (28254, 31253)])
        self.assertEqual(plan.trunk_sets, {f"pbx_{i}": 50 + i for i in range(4)})
        for instances, calls in ((1, 2400), (2, 2400), (4, 2396), (4, 2404)):
            with self.subTest(instances=instances, calls=calls), self.assertRaises(ValueError):
                capacity_layout(cpus, instances, calls, rc1_ports=True)

    def test_rc1_c1640_keeps_the_cpu_budget_and_stays_below_ephemeral_ports(self):
        cpus = [16, 18, 20, 22]
        plan = capacity_layout(cpus, 4, 1640, rc1_ports=True)
        self.assertEqual(list(plan.targets.values()), [410] * 4)
        self.assertEqual([d.cpus for d in plan.daemons], [(16,), (18,), (20,), (22,)])
        self.assertEqual([(d.port_min, d.port_max) for d in plan.daemons],
                         [(24000, 26051), (26052, 28103), (28104, 30155), (30156, 32207)])
        for instances, calls in ((1, 1640), (4, 1636), (4, 1644)):
            with self.subTest(instances=instances, calls=calls), self.assertRaises(ValueError):
                capacity_layout(cpus, instances, calls, rc1_ports=True)

    def test_eight_cpu_arms_keep_eight_shards_and_640_ports(self):
        cpus = [4, 6, 8, 10, 16, 18, 20, 22]
        for instances in (1, 2, 4, 8):
            plan = capacity_layout(cpus, instances, 128)
            with self.subTest(instances=instances):
                self.assertEqual(plan.shard_count, 8)
                self.assertEqual([c for daemon in plan.daemons for c in daemon.cpus], cpus)
                self.assertEqual(sum(d.port_max - d.port_min + 1 for d in plan.daemons), 640)
                self.assertEqual(plan.daemons[-1].port_max, 32639)
