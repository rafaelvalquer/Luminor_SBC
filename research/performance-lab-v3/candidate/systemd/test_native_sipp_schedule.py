"""Verifica a rampa comum entre shards e a interrupção pela guarda."""
import unittest
from unittest.mock import patch

from native_sipp_canary import launch_scheduled


class SippScheduleTest(unittest.TestCase):
    def setUp(self):
        self.entries = [{"label": f"uac_{shard}", "offset_s": shard / 10} for shard in range(4)]
        self.clock = 0
        self.started = []

    def sleep(self, seconds):
        self.clock += seconds

    def start(self, endpoint):
        self.started.append(endpoint["label"])
        self.clock += 0.07
        return {"unit": endpoint["label"]}

    def test_ramp_preserves_origin_despite_service_start_time(self):
        with (patch("native_sipp_canary.time.monotonic", side_effect=lambda: self.clock),
              patch("native_sipp_canary.time.sleep", side_effect=self.sleep)):
            _, units, launches = launch_scheduled(self.entries, self.start, lambda: None)
        self.assertEqual(list(units), [entry["label"] for entry in self.entries])
        self.assertEqual([row["actual_offset_s"] for row in launches], [0, 0.1, 0.2, 0.3])

    def test_guard_prevents_further_originators(self):
        def observe():
            if self.started:
                raise RuntimeError("bancada ocupada")

        with (patch("native_sipp_canary.time.monotonic", side_effect=lambda: self.clock),
              patch("native_sipp_canary.time.sleep", side_effect=self.sleep)):
            with self.assertRaisesRegex(RuntimeError, "ocupada"):
                launch_scheduled(self.entries, self.start, observe)
        self.assertEqual(self.started, ["uac_0"])

    def test_rejects_disordered_offsets(self):
        with self.assertRaisesRegex(ValueError, "ordem"):
            launch_scheduled(self.entries[::-1], self.start, lambda: None)
        self.assertEqual(self.started, [])


if __name__ == "__main__":
    unittest.main()
