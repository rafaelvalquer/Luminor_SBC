"""Testa a fila com arquivos e processos descartáveis, sem tráfego ou serviços SBC."""

from copy import deepcopy
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import unittest
from unittest.mock import patch

from .queue import Queue, owner_alive


BUDGET = 100_000
LIMITS = {
    "ryzen": {
        "cores": {"0:0": [0, 16], "0:1": [1, 17], "0:2": [2, 18]},
        "memory_bytes": BUDGET,
        "disk_free_bytes": {"ryzen-ssd": BUDGET, "ryzen-ssd2": BUDGET},
    },
    "hostinger": {
        "cores": {"0:0": [4], "0:1": [5]},
        "memory_bytes": BUDGET,
        "disk_free_bytes": {"hostinger-ssd": BUDGET},
    },
}
OFFLINE = """from orchestration.queue import Queue
import json
from pathlib import Path
import subprocess
import sys

state, limits, child = sys.argv[1:]
queue = Queue(state)
lease = queue.claim_next(json.loads(limits), lambda _: True)
if not lease:
    raise SystemExit(2)
lease.transition("RUNNING")
if child == "normal":
    print(lease.job["id"], flush=True)
    sys.stdin.readline()
    lease.transition("PASS")
    lease.close()
else:
    subprocess.Popen([sys.executable, "-c", child, state], pass_fds=lease.pass_fds,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
"""
HOLD_CHILD = """from pathlib import Path
import sys
import time

root = Path(sys.argv[1])
(root / "child-ready").touch()
for _ in range(200):
    if (root / "release-child").exists():
        break
    time.sleep(0.025)
"""


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.queue = Queue(self.directory / "state")
        self.limits = deepcopy(LIMITS)

    def spec(self, job_id, *, machine="ryzen", core=0, job_class="B", **changes):
        host = self.limits[machine]
        core = f"0:{core}"
        volume = next(iter(host["disk_free_bytes"]))
        job = {
            "id": job_id, "agent": "auditor", "machine": machine, "class": job_class, "priority": 10,
            "cpu_cores": [core], "cpus": host["cores"][core], "memory_bytes": 1000,
            "evidence_dir": str(self.directory / f"result-{job_id}"), "network": [],
            "storage": [], "disk_bytes": 0, "heavy_io": False,
        }
        if job_class in {"A", "C"}:
            job.update(network=[f"{machine}-wire-{job_id}"], storage=[volume], disk_bytes=1000)
        return {**job, **changes}

    def claim(self, preflight=lambda _: True):
        return self.queue.claim_next(self.limits, preflight)

    def state(self, job_id):
        return next(job["state"] for job in self.queue.snapshot() if job["id"] == job_id)

    def test_priority_and_dependencies_gate_official_load(self):
        self.queue.enqueue(self.spec("official-low", job_class="A", priority=5))
        self.queue.enqueue(self.spec("official-next", job_class="A", priority=20))
        self.queue.enqueue(self.spec("dependent", job_class="A", priority=25, depends_on=["official-next"]))
        with self.claim() as lease:
            self.assertEqual(lease.job["id"], "official-next")
            self.assertEqual(lease.job["preflight"], "PASS")
            lease.transition("RUNNING")
            with self.assertRaisesRegex(ValueError, "exige auditoria"):
                lease.transition("PASS")
            lease.transition("AUDITING")
            self.assertIsNone(self.claim())
            lease.transition("PASS")
        with self.claim() as lease:
            self.assertEqual(lease.job["id"], "dependent")
            lease.transition("CANCELLED")
        self.assertEqual(self.state("official-low"), "QUEUED")

    def test_preflight_keeps_reservation_but_does_not_hold_state_lock(self):
        self.queue.enqueue(self.spec("blocked", job_class="A"))
        self.queue.enqueue(self.spec("dependent", job_class="A", depends_on=["blocked"]))

        def preflight(job):
            self.assertEqual(job["state"], "PREPARING")
            self.assertEqual(self.state(job["id"]), "PREPARING")
            self.assertTrue(owner_alive(job["owner"]))
            self.assertIsNone(self.claim())
            return False

        self.assertIsNone(self.claim(preflight))
        self.assertIsNone(self.claim())
        self.assertEqual(self.state("blocked"), "BLOCKED")
        self.assertEqual(self.state("dependent"), "BLOCKED")

    def test_official_heavy_replay_conflicts_on_disk_and_offline_can_proceed(self):
        self.queue.enqueue(self.spec("load", job_class="A", priority=20))
        self.queue.enqueue(self.spec("pcap", core=1, storage=["ryzen-ssd"], disk_bytes=1000, phase="AUDITING"))
        self.queue.enqueue(self.spec("offline", core=2))
        with self.claim() as load:
            load.transition("RUNNING")
            with self.claim() as offline:
                self.assertEqual(offline.job["id"], "offline")
                offline.transition("RUNNING")
                offline.transition("PASS")
            load.transition("AUDITING")
            self.assertIsNone(self.claim())
            load.transition("PASS")
        with self.claim() as pcap:
            self.assertEqual(pcap.job["id"], "pcap")
            pcap.transition("AUDITING")
            pcap.transition("PASS")

    def test_reserved_memory_disk_and_smt_reject_second_job(self):
        self.queue.enqueue(self.spec("big", storage=["ryzen-ssd"], disk_bytes=70_000, memory_bytes=70_000))
        self.queue.enqueue(self.spec("underdeclared-smt", core=1, cpus=[1]))
        self.queue.enqueue(self.spec("disk", core=1, storage=["ryzen-ssd"], disk_bytes=40_000))
        self.queue.enqueue(self.spec("memory", core=2, memory_bytes=40_000))
        with self.claim() as lease:
            lease.transition("RUNNING")
            self.assertIsNone(self.claim())
            lease.transition("PASS")
        with self.claim() as lease:
            self.assertEqual(lease.job["id"], "disk")
            lease.transition("CANCELLED")

    def test_durable_occupancy_blocks_recovery_after_all_inherited_fds_close(self):
        self.queue.enqueue(self.spec("owner"))
        self.queue.enqueue(self.spec("other"))
        group = self.directory / "cgroup"
        group.mkdir()
        event_path = group / "cgroup.events"
        event_path.write_text("populated 0\nfrozen 0\n", encoding="ascii")
        with self.claim() as lease:
            lease.attach_cgroup(group)
            self.assertEqual(lease.job["state"], "PREPARING")
            lease.transition("RUNNING")
            event_path.write_text("populated 1\nfrozen 0\n", encoding="ascii")
        # Não há descritor herdado. O cgroup continua ocupado após a morte simulada do coordenador.
        with patch("orchestration.queue.owner_alive", return_value=False):
            self.assertEqual(self.queue.recover(), [])
            self.assertIsNone(self.claim())
            event_path.write_text("campo corrompido\n", encoding="ascii")
            self.assertEqual(self.queue.recover(), [])
            event_path.unlink()
            self.assertEqual(self.queue.recover(), [])  # Falta o arquivo, mas o cgroup persiste.
            group.rmdir()
            self.assertEqual(self.queue.recover()[0]["state"], "INVALID")
        with self.claim() as other:
            self.assertEqual(other.job["id"], "other")
            other.transition("CANCELLED")

    def test_occupied_terminal_job_and_old_boot_are_treated_differently(self):
        self.queue.enqueue(self.spec("owner"))
        self.queue.enqueue(self.spec("other"))
        group = self.directory / "cgroup"
        group.mkdir()
        event_path = group / "cgroup.events"
        event_path.write_text("populated 0\n", encoding="ascii")
        with self.claim() as lease:
            lease.attach_cgroup(group)
            lease.transition("RUNNING")
            event_path.write_text("populated 1\n", encoding="ascii")
            lease.transition("INVALID")
        self.assertIsNone(self.claim())
        with patch("orchestration.queue._boot_id", return_value="boot-posterior"):
            with self.claim() as other:
                self.assertEqual(other.job["id"], "other")
                other.transition("CANCELLED")

    def test_legacy_busy_blocks_official_independent_and_heavy_but_not_light(self):
        self.limits["ryzen"]["legacy_busy"] = True
        self.queue.enqueue(self.spec("official", job_class="A", priority=30))
        independent = self.spec("independent", core=1, job_class="C", isolation_group="dedicado", priority=25)
        self.limits["ryzen"]["isolations"] = {"dedicado": {
            "qualified": True, "cpu_cores": independent["cpu_cores"], "network": independent["network"],
            "storage": independent["storage"],
        }}
        self.queue.enqueue(independent)
        self.queue.enqueue(self.spec("audit", core=1, storage=["ryzen-ssd"], phase="AUDITING", priority=20))
        self.queue.enqueue(self.spec("light", core=2))
        with self.claim() as light:
            self.assertEqual(light.job["id"], "light")
            self.assertIsNone(self.claim())
            light.transition("CANCELLED")
        self.limits["ryzen"]["legacy_busy"] = False
        with self.claim() as official:
            self.assertEqual(official.job["id"], "official")
            official.transition("CANCELLED")

    def test_disjoint_jobs_share_aggregate_cpu_quota(self):
        self.limits["ryzen"]["cpu_quota"] = 1.5
        self.queue.enqueue(self.spec("first", execution_cpus=[0]))
        self.queue.enqueue(self.spec("second", core=1, execution_cpus=[1]))
        with self.claim() as first:
            self.assertIsNone(self.claim())
            first.transition("CANCELLED")
        with self.claim() as second:
            self.assertEqual(second.job["id"], "second")
            second.transition("CANCELLED")

    def test_execution_cpus_must_be_in_the_smt_reservation(self):
        with self.assertRaisesRegex(ValueError, "reserva SMT"):
            self.queue.enqueue(self.spec("invalid", execution_cpus=[0, 17]))
        self.assertEqual(self.queue.enqueue(self.spec("default"))["execution_cpus"], [0, 16])
        self.queue.enqueue(self.spec("single", execution_cpus=[0], priority=20))
        with self.claim() as lease:
            self.assertEqual(lease.job["execution_cpus"], [0])
            self.assertEqual(lease.job["cpus"], [0, 16])
            self.assertIsNone(self.claim())
            lease.transition("CANCELLED")

    def test_class_c_requires_qualified_independent_resources(self):
        self.queue.enqueue(self.spec("unqualified", job_class="C", isolation_group="not-qualified"))
        qualified = self.spec("independent", machine="hostinger", job_class="C", isolation_group="physical")
        self.limits["hostinger"]["isolations"] = {"physical": {
            "qualified": True, "cpu_cores": qualified["cpu_cores"], "network": qualified["network"],
            "storage": qualified["storage"],
        }}
        self.queue.enqueue(self.spec("ryzen", job_class="A", priority=20))
        self.queue.enqueue(qualified)
        with self.claim() as ryzen:
            ryzen.transition("RUNNING")
            with self.claim() as hostinger:
                self.assertEqual(hostinger.job["id"], "independent")
                hostinger.transition("RUNNING")
                hostinger.transition("AUDITING")
                hostinger.transition("PASS")
            ryzen.transition("AUDITING")
            ryzen.transition("PASS")
        self.assertIsNone(self.claim())
        self.assertEqual(self.state("unqualified"), "QUEUED")

    def test_state_dirs_and_manifests_must_have_private_write_permissions(self):
        public = self.directory / "public-queue"
        public.mkdir()
        public.chmod(0o777)
        with self.assertRaisesRegex(ValueError, "permissões privadas"):
            Queue(public)
        alias = self.directory / "alias-queue"
        alias.symlink_to(self.queue.root)
        with self.assertRaisesRegex(ValueError, "sem symlinks"):
            Queue(alias)
        self.queue.enqueue(self.spec("valid"))
        manifest = self.queue.manifests / "valid.json"
        manifest.chmod(0o666)
        with self.assertRaisesRegex(ValueError, "permissões privadas"):
            self.claim()
        manifest.chmod(0o600)
        self.queue.locks.chmod(0o777)
        with self.assertRaisesRegex(ValueError, "permissões privadas"):
            self.claim()
        self.queue.locks.chmod(0o700)
        self.queue.manifests.chmod(0o777)
        with self.assertRaisesRegex(ValueError, "permissões privadas"):
            self.claim()

    def test_invalid_evidence_and_commands_are_refused(self):
        first = self.spec("one", argv=["sipp"], audit_argv=["/usr/bin/python3"], verdict_file="output/verdict.json")
        self.queue.enqueue(first)
        for mutation in (
            {"evidence_dir": first["evidence_dir"]},
            {"verdict_file": "../other.json"},
            {"argv": ["./relativo"]},
            {"audit_argv": ["", "sipp"]},
            {"evidence_dir": str(self.directory)},
        ):
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                self.queue.enqueue(self.spec("two", **mutation))
        Path(first["evidence_dir"]).mkdir()
        self.assertIsNone(self.claim())
        self.assertEqual(self.state("one"), "BLOCKED")

    def test_two_process_claims_cannot_share_physical_core(self):
        self.queue.enqueue(self.spec("one"))
        self.queue.enqueue(self.spec("two"))
        first = subprocess.Popen(
            [sys.executable, "-B", "-c", OFFLINE, str(self.queue.root), json.dumps(self.limits), "normal"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
        )
        try:
            for _ in range(100):
                if self.state("one") == "RUNNING":
                    break
                time.sleep(0.02)
            self.assertEqual(self.state("one"), "RUNNING")
            self.assertIsNone(self.claim())
            out, err = first.communicate("\n", timeout=4)
            self.assertEqual(first.returncode, 0, err)
            self.assertEqual(out.strip(), "one")
        finally:
            if first.poll() is None:
                first.kill()
                first.communicate(timeout=4)
        with self.claim() as two:
            self.assertEqual(two.job["id"], "two")
            two.transition("CANCELLED")

    def test_recovery_waits_for_inherited_lease_and_preserves_evidence(self):
        spec = self.spec("owner")
        self.queue.enqueue(spec)
        self.queue.enqueue(self.spec("other"))
        subprocess.run(
            [sys.executable, "-B", "-c", OFFLINE, str(self.queue.root), json.dumps(self.limits), HOLD_CHILD],
            check=True, timeout=4,
        )
        release = self.queue.root / "release-child"
        self.addCleanup(release.touch)
        self.assertEqual(self.state("owner"), "RUNNING")
        self.assertEqual(self.queue.recover(), [])
        self.assertIsNone(self.claim())
        evidence = Path(spec["evidence_dir"])
        evidence.mkdir()
        (evidence / "raw.json").write_text("{}", encoding="utf-8")
        release.touch()
        for _ in range(100):
            recovered = self.queue.recover()
            if recovered:
                break
            time.sleep(0.02)
        self.assertEqual(self.state("owner"), "INVALID")
        self.assertTrue((evidence / "raw.json").exists())
        self.assertEqual([entry["state"] for entry in recovered[0]["history"]],
                         ["QUEUED", "PREPARING", "PREPARING", "RUNNING", "INVALID"])
        with self.claim() as other:
            self.assertEqual(other.job["id"], "other")
            other.transition("CANCELLED")


if __name__ == "__main__":
    unittest.main()
