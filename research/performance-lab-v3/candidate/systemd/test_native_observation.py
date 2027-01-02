"""Exercita as recusas que impedem a execução em bancada indeterminada."""
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from native_observation import Observation


class NativeObservationTest(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.observation = Observation(Path(directory.name))
        clock = patch("native_observation.time.time", return_value=100)
        clock.start()
        self.addCleanup(clock.stop)

    def write(self, times, status="quiet"):
        for path, marker in zip(self.observation.logs, ("", "\twindows+other-wsl"), strict=True):
            path.write_text("".join(
                f"{datetime.fromtimestamp(epoch, timezone.utc).isoformat()}\t{status}\t{marker}\n"
                for epoch in times
            ))

    def test_accepts_bracketed_window(self):
        self.write((85, 90, 95, 99))
        proof = self.observation.cover(90.1, 98.1)
        self.assertEqual(proof["coverage"]["external.tsv"], {"samples": 4, "max_gap_s": 5})

    def test_rejects_contender_or_unknown(self):
        for status in ("busy", "unknown"):
            with self.subTest(status=status):
                self.write((98, 99), status)
                with self.assertRaisesRegex(RuntimeError, "concorrência"):
                    self.observation.check(force=True)

    def test_rejects_stale_and_future(self):
        for times in ((80, 82), (99, 101)):
            with self.subTest(times=times):
                self.write(times)
                with self.assertRaisesRegex(RuntimeError, "vencida"):
                    self.observation.check(force=True)

    def test_rejects_missing_or_unordered_samples(self):
        for times in ((70, 90, 99), (90, 89, 99)):
            with self.subTest(times=times):
                self.write(times)
                with self.assertRaisesRegex(RuntimeError, "cadência"):
                    self.observation.check(force=True)

    def test_rejects_uncovered_start(self):
        self.write((92, 99))
        with self.assertRaisesRegex(RuntimeError, "começou depois"):
            self.observation.cover(90, 96)


if __name__ == "__main__":
    unittest.main()
