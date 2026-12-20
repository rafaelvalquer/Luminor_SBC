import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from evi_native_export import digest, ORDER, summarize


class NativeEviExportTests(unittest.TestCase):
    def setUp(self):
        private = tempfile.TemporaryDirectory()
        self.addCleanup(private.cleanup)
        self.root = Path(private.name).resolve()
        (self.root / "host.before").write_bytes(b"loopback fixture")
        self.blocks = []
        for number, mode in enumerate(ORDER, 1):
            case = self.root / f"{number}-{mode}"
            state = case / "state"
            state.mkdir(parents=True)
            (case / "generator").mkdir()
            (case / "generator/capture.log").write_text("0 packets dropped by kernel\n")
            profile = b'{"observability":{"level":"standard"}}'
            config = f'journal="{state}/cdr"\n'.encode()
            (state / "trunks.json").write_bytes(profile)
            (state / "opensips.cfg").write_bytes(config)
            raw = {"profile_sha256": digest(profile), "opensips_config_sha256": digest(config),
                   "cdr_format": "v1", "evi_batch": mode == "batch", "media_sessions_remaining": 0,
                   "postgres_wal_bytes": number * 100, "cdr_journal_bytes": 400,
                   "routing_journal_bytes": 500}
            (case / "result.json").write_text(json.dumps(raw))
            self.blocks.append({"block": number, "evi": mode, "cpu_usage_usec": number * 1000,
                                "peak_memory_bytes": number * 3000, "evi_backpressure_reports": number})

    def analyze(self, blocks=None):
        with patch("evi_native_export.runpy.run_path", return_value={
            "summarize": lambda _root: {"blocks": self.blocks if blocks is None else blocks},
        }):
            return summarize(self.root)

    def test_normalizes_only_each_case_state_path(self):
        result = self.analyze()
        self.assertEqual(result["perfil"]["cdr_format"], "v1")
        self.assertEqual(result["medias_por_modo"]["batch"]["postgres_wal_bytes"], 250)
        self.assertEqual(result["blocks"][3]["descartes_captura_kernel"], 0)

    def test_rejects_incomplete_comparison(self):
        with self.assertRaisesRegex(ValueError, "quatro blocos"):
            self.analyze(self.blocks[:3])

    def test_rejects_changed_config_even_with_updated_hash(self):
        case = self.root / "3-batch"
        new_config = (case / "state/opensips.cfg").read_bytes() + b'loadmodule "tracer.so"'
        (case / "state/opensips.cfg").write_bytes(new_config)
        report = case / "result.json"
        content = json.loads(report.read_text())
        content["opensips_config_sha256"] = digest(new_config)
        report.write_text(json.dumps(content))
        with self.assertRaisesRegex(ValueError, "Condi"):
            self.analyze()

    def test_rejects_capture_drops(self):
        drop = self.root / "2-batch/generator/capture.log"
        drop.write_text("1 packets dropped by kernel\n")
        with self.assertRaisesRegex(ValueError, "zero descartes"):
            self.analyze()

