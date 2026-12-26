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
