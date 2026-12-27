from pathlib import Path
import unittest
from unittest.mock import patch

from audit_clock_lifecycle import media_replay


class ClockLifecycleTest(unittest.TestCase):
    def test_media_anchors_use_exact_bye_frames_when_sip_timestamps_tie(self):
        frames = (b"begin", b"offer", b"answer", b"bye-1", b"bye-other-shard", b"bye-2",
                  b"delete", b"delete-reply", b"bye-reply-1", b"bye-reply-other-shard", b"bye-reply-2", b"end")
        ticks = (1000, 1100, 1200, 1300, 1300, 1400, 1500, 1600, 1700, 1700, 1800, 2000)
        wall = (1_000_000_000, 1_100_000_000, 1_200_000_000, 1_300_000_000, 1_350_000_000,
                1_400_000_000, 1_500_000_000, 1_600_000_000, 1_900_000_000, 1_950_000_000,
                1_800_000_000, 2_000_000_000)
        result = {"window": {"start_epoch": 1, "end_epoch": 2}, "schedule": {}}
        session = {"ng_port": 22250, "caller": ("192.168.56.10", 10000), "callee": ("192.168.56.30", 10002),
                   "offer": ("192.168.56.20", 32000), "answer": ("192.168.56.20", 32002),
                   "offered": 100e-9, "answered": 200e-9, "delete_request": 500e-9, "deleted": 600e-9,
                   "bye_frames": (4, 6), "bye_reply_frames": (9, 11)}
        with (patch("audit_clock_lifecycle.pcap_records", return_value=list(zip(wall, frames))),
              patch("audit_clock_lifecycle.reconcile", return_value={"differences": []}),
              patch("audit_clock_lifecycle.recorder_evidence", return_value=(2, {}, (1, 2), Path("rtp.pcap"))),
              patch("audit_clock_lifecycle.audit_headers",
                    return_value={"status": "PASS", "recorder_marker_epochs": [1.0, 2.0]}) as audit):
            result = media_replay(Path("run"), result, Path("clock"), list(zip(ticks, frames)), 1000, [session], "PCMA")
        projected = audit.call_args.args[1][22250, 1.6]
        self.assertEqual(projected["first_bye"], 1.3)
        self.assertEqual(projected["closed"], 2.15)
        self.assertEqual(result["status"], "PASS")
