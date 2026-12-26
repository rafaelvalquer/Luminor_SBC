import tempfile
import unittest
from pathlib import Path

from bridge_config import ENGAGE, SOCKET, make_layout, prepare, render_overlay


class BridgeConfigTest(unittest.TestCase):
    def test_compiles_real_profile_and_overlays_only_affinity(self):
        with tempfile.TemporaryDirectory() as scratch:
            for arm, sets in (("1x4", (43, 43)), ("2x2", (43, 44)), ("4x1", (43, 44, 45, 46))):
                with self.subTest(arm=arm):
                    path = prepare(Path(scratch) / arm, arm, (0, 2, 4, 6))
                    base = path.with_name("opensips-base.cfg").read_text()
                    cfg = path.read_text()
                    for section in ("ingress", "destination"):
                        start = f"# BEGIN {section} policy"
                        end = f"# END {section} policy"
                        self.assertEqual(base.split(start)[1].split(end)[0],
                                         cfg.split(start)[1].split(end)[0])
                    self.assertIn('b2b_init_request("top hiding")', cfg)
                    self.assertEqual(cfg.count('rtp_relay_engage("rtpengine",'), len(set(sets)))
                    for index, set_id in enumerate(sets):
                        self.assertIn(f'($var(ingress_trunk) == "pbx_{index}") {{\n'
                                      f'        $var(p4_set) = "{set_id}";', cfg)
                    self.assertIn('$b2b_logic.ctx(p4_set) = $var(p4_set);', cfg)
                    self.assertNotIn(SOCKET, cfg)
                    self.assertNotIn(ENGAGE, cfg)
                    with self.assertRaises(ValueError):
                        render_overlay(base + ENGAGE, arm, (0, 2, 4, 6))
                    with self.assertRaises(ValueError):
                        render_overlay(base.replace("# END ingress policy", ""), arm, (0, 2, 4, 6))

    def test_worker_and_port_budgets_equal(self):
        cpus = (0, 2, 4, 6)
        for arm in ("1x4", "2x2", "4x1"):
            layout = make_layout(arm, cpus)
            self.assertEqual(tuple(i for instance in layout for i in instance.cpus), cpus)
            self.assertEqual(sum(d.port_max - d.port_min + 1 for d in layout), 200)
            self.assertEqual({port for daemon in layout for port in range(daemon.port_min, daemon.port_max + 1)},
                             set(range(30000, 30200)))
        with self.assertRaises(ValueError):
            make_layout("2x2", (0, 1, 1, 2))


if __name__ == "__main__":
    unittest.main()
