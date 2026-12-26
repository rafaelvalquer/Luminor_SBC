from ipaddress import IPv4Address
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
import unittest


LAB = Path(__file__).resolve().parent
tool = runpy.run_path(str(LAB / "verify-rc2-media-layout.py"))
from rtpengine_rc2 import INSTANCES, media_options


class Rc2MediaLayoutTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.bind = IPv4Address("192.168.56.20")
        self.reference = self.config("reference", 22230, 31000, 31319)
        self.optimized = self.config("optimized", 22231, 31320, 31639)
        self.legacy = self.config("legacy", 2223, 20000, 20199)

    def config(self, name, ng, low, high, bind="192.168.56.20"):
        path = self.root / f"{name}.conf"
        path.write_text(f"[rtpengine]\ninterface={bind}\nlisten-ng=127.0.0.1:{ng}\n"
                        f"port-min={low}\nport-max={high}\ntable=-1\n", encoding="utf-8")
        return path

    def plan(self, **params):
        defaults = {"legacy": self.legacy, "policy_bind": self.bind, "policy_range": (10000, 39999),
                    "ephemeral": (32768, 60999)}
        return tool["build"](self.reference, self.optimized, **(defaults | params))

    def test_compiles_both_profiles_and_preserves_runtime_default(self):
        plan = self.plan()
        self.assertEqual(plan["instances"]["optimized"]["rtp_rtcp_pairs"], 160)
        self.assertIn("--port-max=31639", plan["instances"]["optimized"]["options"])
        self.assertEqual(plan["inputs"]["legacy"]["media_ports"], (20000, 20199))
        settings, _ = tool["load"](self.reference)
        with self.assertRaisesRegex(ValueError, "NG or RTP"):
            media_options(settings, INSTANCES["reference"])
        old = self.config("reference", 22230, 30000, 30099)
        settings, _ = tool["load"](old)
        self.assertIn("--port-max=30099", media_options(settings, INSTANCES["reference"]))

    def test_rejects_paired_pool_overlap_and_legacy_configured_collisions(self):
        self.config("optimized", 22231, 31200, 31519)
        with self.assertRaisesRegex(ValueError, "se sobrepõem"):
            self.plan()
        self.config("optimized", 22231, 31320, 31639)
        self.config("legacy", 2223, 31000, 31099)
        with self.assertRaisesRegex(ValueError, "instância legada"):
            self.plan()
        self.config("legacy", 22230, 20000, 20199)
        with self.assertRaisesRegex(ValueError, "socket NG local"):
            self.plan()

    def test_rejects_reserved_ephemeral_unprotected_or_unpaired_ports(self):
        for low, high, error in ((22230, 22239, "porta reservada"), (32768, 33001, "efêmeras"),
                                 (31001, 31319, "porta RTP par"), (31000, 31318, "porta RTP par"),
                                 (1000, 1201, "fora de 1024")):
            with self.subTest(low=low, high=high):
                self.config("reference", 22230, low, high)
                with self.assertRaisesRegex(ValueError, error):
                    self.plan()
        self.config("reference", 22230, 31000, 31319)
        with self.assertRaisesRegex(ValueError, "cobertura"):
            self.plan(policy_range=(10000, 31315))

    def test_rejects_wrong_bind_duplicate_directives_and_ng(self):
        self.config("reference", 22230, 31000, 31319, bind="192.168.56.40")
        with self.assertRaisesRegex(ValueError, "interface IPv4"):
            self.plan()
        self.config("reference", 22231, 31000, 31319)
        with self.assertRaisesRegex(ValueError, "NG or RTP"):
            self.plan()
        with self.reference.open("a", encoding="utf-8") as stream:
            stream.write("port-min=32000\n")
        with self.assertRaises(tool["ConfigError"]):
            self.plan()

    def test_layout_revision_is_stable_across_counter_changes_only(self):
        plan = self.plan()
        snapshot = {"rendered_policy_sha256": "a" * 64, "ruleset_sha256": "b" * 64}
        first = tool["bind_snapshot"](plan, snapshot)
        second = tool["bind_snapshot"](plan, dict(snapshot, ruleset_sha256="c" * 64))
        self.assertEqual(first["layout_revision_sha256"], second["layout_revision_sha256"])
        self.assertNotEqual(first["firewall_snapshot"]["ruleset_sha256"], second["firewall_snapshot"]["ruleset_sha256"])
        self.config("optimized", 22231, 31320, 31641)
        third = tool["bind_snapshot"](self.plan(), snapshot)
        self.assertNotEqual(first["layout_revision_sha256"], third["layout_revision_sha256"])
