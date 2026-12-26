from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_pcma_origin import read_veth_sources, source_inventory


class SourceInventoryTest(unittest.TestCase):
    def test_rejects_empty_dialogue_inventory(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            bridge = root / "bridge"
            bridge.mkdir()
            result = {"mode": "bridge", "schedule": {"total_calls": 0, "rtp_quiet_ms": 160},
                      "parameters": {"mode_spec": {"uac_codec": "PCMA", "uas_codec": "PCMA"}}}
            (bridge / "result.json").write_text(json.dumps(result), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "contagem positiva"):
                read_veth_sources(root)

    def test_origin_inventory_requires_the_expected_bytes_for_each_leg(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            uac, uas = b"a" * 160 + b"b" * 160, b"f" * 160 + b"g" * 160
            (root / "uac.alaw").write_bytes(uac)
            (root / "uas.alaw").write_bytes(uas)
            hashes = {"uac.alaw": sha256(uac).hexdigest(), "uas.alaw": sha256(uas).hexdigest()}
            frames, artifacts = source_inventory(root, hashes, 0.04)
            self.assertEqual(frames["forward"], (b"a" * 160, b"b" * 160))
            self.assertEqual(frames["reverse"], (b"f" * 160, b"g" * 160))
            self.assertEqual(artifacts["reverse"]["sha256"], hashes["uas.alaw"])
            with self.assertRaisesRegex(ValueError, "fixture PCMA divergente para uac"):
                source_inventory(root, hashes, 0.02)
            (root / "uac.alaw").write_bytes(uas)
            with self.assertRaisesRegex(ValueError, "fixture PCMA divergente para uac"):
                source_inventory(root, hashes, 0.04)


if __name__ == "__main__":
    unittest.main()
