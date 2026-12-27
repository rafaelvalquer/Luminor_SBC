from collections import Counter
import unittest

from bridge_config import ENGAGE, INIT, SOCKET
from capacity_config import capacity_layout


class CapacityLayoutTest(unittest.TestCase):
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

    def test_eight_cpu_arms_keep_eight_shards_and_640_ports(self):
        cpus = [4, 6, 8, 10, 16, 18, 20, 22]
        for instances in (1, 2, 4, 8):
            plan = capacity_layout(cpus, instances, 128)
            with self.subTest(instances=instances):
                self.assertEqual(plan.shard_count, 8)
                self.assertEqual([c for daemon in plan.daemons for c in daemon.cpus], cpus)
                self.assertEqual(sum(d.port_max - d.port_min + 1 for d in plan.daemons), 640)
                self.assertEqual(plan.daemons[-1].port_max, 32639)

    def test_fixed_eight_shards_keep_targets_and_ports_across_cpu_budgets(self):
        four = [16, 18, 20, 22]
        eight = [0, 2, 4, 6, *four]
        for instances in (1, 2, 4):
            with self.subTest(instances=instances):
                control = capacity_layout(four, instances, 128, shards=8)
                scaled = capacity_layout(eight, instances, 128, shards=8)
                self.assertEqual(scaled, capacity_layout(eight, instances, 128))
                self.assertEqual(control.trunk_sets, scaled.trunk_sets)
                set_counts = Counter(control.trunk_sets.values())
                self.assertEqual(set_counts, {50 + i: 8 // instances for i in range(instances)})
                self.assertEqual(control.targets, scaled.targets)
                for before, after in zip(control.daemons, scaled.daemons, strict=True):
                    self.assertEqual((before.ng_port, before.port_min, before.port_max),
                                     (after.ng_port, after.port_min, after.port_max))
                    self.assertEqual(len(after.cpus), 2 * len(before.cpus))

    def test_fixed_shards_reject_invalid_count_empty_daemons_and_unbalanced_calls(self):
        cpus = [0, 2, 4, 6, 16, 18, 20, 22]
        with self.assertRaisesRegex(ValueError, "quatro ou oito shards"):
            capacity_layout(cpus, 2, 128, shards=6)
        with self.assertRaisesRegex(ValueError, "divididos igualmente"):
            capacity_layout(cpus, 8, 128, shards=4)
        for calls in (4, 132):
            with self.subTest(calls=calls), self.assertRaisesRegex(ValueError, "concorrência igualmente divisível"):
                capacity_layout(cpus, 4, calls, shards=8)
