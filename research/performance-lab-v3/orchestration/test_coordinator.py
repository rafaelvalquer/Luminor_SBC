import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from .coordinator import bench_lock_available, limits_for, preflight, reported_verdict
from .queue import owner_alive


class CoordinatorTest(unittest.TestCase):
    def test_verified_terminal_artifact_and_changed_bytes(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "audit.txt").write_bytes(b"verified")
            verdict = {
                "job_id": "benchmark-one",
                "status": "PASS",
                "sha256": {"audit.txt": hashlib.sha256(b"verified").hexdigest()},
            }
            (root / "verdict.json").write_text(json.dumps(verdict))
            job = {"id": "benchmark-one", "evidence_dir": tmp, "verdict_file": "verdict.json"}
            self.assertEqual(reported_verdict(job), "PASS")
            (root / "audit.txt").write_bytes(b"changed after the audit")
            with self.assertRaisesRegex(ValueError, "hash divergente"):
                reported_verdict(job)
            with self.assertRaisesRegex(ValueError, "caminho relativo"):
                reported_verdict({**job, "verdict_file": "../verdict.json"})

    def test_guest_cannot_claim_independent_physical_isolation(self):
        with TemporaryDirectory() as tmp:
            topology = {
                "physical_verified": False,
                "available_memory_bytes": 8000,
                "memory_limit_bytes": 5000,
                "cores": [
                    {"package": 0, "core": 0, "threads": [0, 1], "eligible": True},
                    {"package": 0, "core": 1, "threads": [2, 3], "eligible": False},
                ],
            }
            settings = {"machine": "ryzen", "storage": {"volume": [tmp]},
                        "isolations": {"external": {"qualified": True}}}
            result = limits_for(settings, topology)["ryzen"]
            self.assertEqual(result["cores"], {"0:0": [0, 1]})
            self.assertEqual(result["memory_bytes"], 5000)
            self.assertEqual(result["isolations"], {})

    def test_offline_work_cannot_use_reserved_benchmark_core(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            job = {"id": "offline", "agent": "cpu-kernel", "class": "B", "argv": ["/bin/true"],
                   "evidence_dir": str(root / "new"), "cpu_cores": ["0:0"], "cpus": [0, 1]}
            settings = {"evidence_root": str(root), "official_cores": {"sbc": ["0:0"]}}
            with patch("orchestration.coordinator.resources.reserve_cpus", return_value=(0, 1)):
                with self.assertRaisesRegex(ValueError, "núcleos reservados"):
                    preflight(job, settings, {})

    def test_native_flock_coordination(self):
        import fcntl

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "native.lock"
            with path.open("wb") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX)
                self.assertFalse(bench_lock_available(path))
            self.assertTrue(bench_lock_available(path))

    def test_owner_is_bound_to_pid_start_and_boot(self):
        boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
        row = Path("/proc/self/stat").read_text().rsplit(")", 1)[1].split()
        owner = {"pid": os.getpid(), "boot_id": boot, "starttime": int(row[19])}
        self.assertTrue(owner_alive(owner))
        self.assertFalse(owner_alive({**owner, "starttime": owner["starttime"] + 1}))
