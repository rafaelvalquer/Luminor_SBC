from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))

from bridge_config import render_sets
from capacity_config import capacity_layout
from rc1_admission import BOUNDARY_CALL, DESTINATION, VARIABLE, WITNESS, render_boundary_witness, render_closed
from rc1_revision import MARKER


class RC1AdmissionTest(unittest.TestCase):
    base = Path(__file__).resolve().parents[3] / "engines/opensips/templates/p0.cfg"

    def setUp(self):
        layout = capacity_layout([16, 18, 20, 22], 4, 1500, rc1_ports=True)
        self.artifact = MARKER + render_sets(self.base.read_text(encoding="utf-8"),
                                            layout.daemons, layout.trunk_sets).encode("utf-8")

    def test_gate_is_closed_on_start_and_checks_again_after_tm_registration(self):
        artifact = render_closed(self.artifact).decode("utf-8")
        self.assertTrue(artifact.startswith(MARKER.decode()))
        self.assertIn(f'modparam("cfgutils", "shvset", "{VARIABLE}=i:0")', artifact)
        gate = artifact.split(DESTINATION, 1)[1].split("$rtp_relay =", 1)[0]
        tests = f"$shv({VARIABLE}) != 1"
        self.assertEqual(gate.count(tests), 2)
        self.assertLess(gate.index(tests), gate.index("t_newtran()"))
        self.assertLess(gate.index("t_newtran()"), gate.rindex(tests))
        self.assertLess(artifact.index('is_method("CANCEL")'), artifact.index(DESTINATION))

    def test_refuses_unmarked_and_existing_admission_configuration(self):
        for fixture in (self.artifact[len(MARKER):], self.artifact + b"t_newtran();\n",
                        render_closed(self.artifact)):
            with self.subTest(fixture=fixture[:50]), self.assertRaises(ValueError):
                render_closed(fixture)

    def test_boundary_witness_comes_after_the_transaction_and_before_the_recheck(self):
        cfg = render_boundary_witness(self.artifact).decode("utf-8")
        gate = cfg.split(DESTINATION, 1)[1].split("$rtp_relay =", 1)[0]
        witness = gate.index(f"$shv({WITNESS}) = 1")
        self.assertIn(f'if ($ci == "{BOUNDARY_CALL.decode()}")', gate)
        self.assertLess(gate.index("t_newtran()"), witness)
        self.assertLess(witness, gate.index('t_reply(503,'))
        self.assertNotIn(WITNESS, render_closed(self.artifact).decode("utf-8"))
