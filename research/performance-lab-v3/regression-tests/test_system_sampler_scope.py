"""Regressões offline do escopo de processos do sampler Linux."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

GENERATOR = Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"
sys.path.insert(0, str(GENERATOR))

import system_sampler as sampler


class ProcessScopeTest(unittest.TestCase):
    def setUp(self):
        temporary = self.enterContext(tempfile.TemporaryDirectory())
        self.proc = Path(temporary) / "proc"
        self.proc.mkdir()
        self.cgroups = Path(temporary) / "cgroup"
        self.enterContext(patch.object(sampler, "PROCFS", self.proc))
        self.enterContext(patch.object(sampler, "CGROUP_FS", self.cgroups))

    def add_process(self, pid, comm, parent, sid, start, group="/bench"):
        folder = self.proc / str(pid)
        folder.mkdir()
        tail = ["0"] * 20
        tail[0], tail[1], tail[3], tail[11], tail[19] = "S", str(parent), str(sid), "2", str(start)
        (folder / "stat").write_text(f"{pid} ({comm}) " + " ".join(tail))
        (folder / "comm").write_text(comm)
        (folder / "cmdline").write_bytes(f"{comm}\0--lab\0".encode())
        (folder / "status").write_text("VmRSS: 20 kB\nThreads: 1\nCpus_allowed_list: 2,4\n")
        (folder / "cgroup").write_text(f"0::{group}\n")
        (folder / "smaps_rollup").write_text(
            "Pss: 14 kB\nPrivate_Clean: 2 kB\nPrivate_Dirty: 7 kB\nShared_Clean: 8 kB\nShared_Dirty: 3 kB\n"
        )

    def test_filters_foreign_and_reused_roots_and_keeps_owned_children(self):
        self.add_process(20, "rtpengine", 1, 20, 200)
        self.add_process(30, "opensips", 1, 30, 300)
        self.add_process(31, "helper) worker", 30, 30, 310)
        self.add_process(32, "opensips", 31, 94, 320)
        self.add_process(33, "opensips", 1, 30, 330)
        self.add_process(50, "opensips", 1, 50, 500, "/other")
        self.add_process(51, "opensips", 50, 50, 510, "/other")
        self.add_process(80, "rtpengine", 1, 80, 800, "/other")

        self.assertEqual(sampler.process_start_ticks(30), 300)
        self.assertEqual(sampler.process_start_ticks(31), 310)
        self.assertIsNone(sampler.process_start_ticks(999))
        roots = {20: 200, 30: 300, 50: 400}
        processes = sampler.read_processes(roots)
        self.assertEqual({p["pid"]: p["scope_root_pid"] for p in processes},
                         {20: 20, 30: 30, 32: 30, 33: 30})
        self.assertEqual({p["scope_root_start_ticks"] for p in processes}, {200, 300})
        self.assertEqual({p["cpus_allowed_list"] for p in processes}, {"2,4"})
        self.assertTrue(all("pss_bytes" not in p for p in processes))
        self.assertEqual(sampler.read_processes({}), [])
        self.assertEqual({p["pid"] for p in sampler.read_processes()}, {20, 30, 32, 33, 50, 51, 80})

        original_start = sampler.process_start_ticks
        with patch.object(sampler, "process_start_ticks",
                          side_effect=lambda pid: 990 if pid == 30 else original_start(pid)):
            self.assertEqual([p["pid"] for p in sampler.read_processes(roots)], [20])

    def test_sipp_tasks_require_owned_process_and_stable_identity(self):
        self.add_process(20, "sipp", 1, 20, 200)
        self.add_process(30, "sipp", 1, 30, 300)
        task = self.proc / "20" / "task" / "20"
        task.mkdir(parents=True)
        (task / "stat").write_text((self.proc / "20" / "stat").read_text())
        (task / "schedstat").write_text("1000 200 3\n")
        (task / "status").write_text("Cpus_allowed_list:\t2,4\n")

        self.assertEqual(sampler._sipp_tasks(sampler.read_processes()), {})
        owned = sampler.read_processes({20: 200})
        self.assertEqual(sampler._sipp_tasks(owned), {
            "20-200": [{"tid": 20, "start_ticks": 200, "cpu_ticks": 2, "cpu_ns": 1000,
                        "run_queue_ns": 200, "cpus_allowed_list": "2,4"}],
        })
        with patch.object(sampler, "process_start_ticks", side_effect=[200, 301]):
            self.assertEqual(sampler._sipp_tasks(owned), {})

    def test_reads_scoped_memory_and_does_not_claim_foreign_cgroup(self):
        self.add_process(20, "rtpengine", 1, 20, 200)
        self.add_process(30, "opensips", 1, 30, 300)
        self.add_process(80, "rtpengine", 1, 80, 800, "/other")
        group = self.cgroups / "bench"
        group.mkdir(parents=True)
        for name, value in (
            ("cpu.max", "400000 100000\n"), ("cpuset.cpus.effective", "2,4\n"),
            ("memory.current", "16000\n"), ("memory.events", "high 1\noom 0\n"),
            ("cpu.stat", "usage_usec 2400\n"),
        ):
            (group / name).write_text(value)
        processes = sampler.read_processes({20: 200, 30: 300}, extended_memory=True)
        self.assertEqual([p["pss_bytes"] for p in processes], [14 * 1024] * 2)
        self.assertEqual([p["private_bytes"] for p in processes], [9 * 1024] * 2)
        self.assertEqual([p["shared_bytes"] for p in processes], [11 * 1024] * 2)
        snapshot = sampler._scoped_cgroups(processes)
        self.assertEqual(set(snapshot), {"/bench"})
        self.assertEqual(snapshot["/bench"], {
            "cpu_max": "400000 100000", "cpuset_cpus_effective": "2,4",
            "memory_current_bytes": 16000, "memory_events": {"high": 1, "oom": 0},
            "cpu_stat": {"usage_usec": 2400},
        })
        later_group = dict(snapshot["/bench"], memory_current_bytes=21000,
                           memory_events={"high": 3, "oom": 0})
        later_processes = [dict(proc, pss_bytes=16 * 1024) for proc in processes]
        scope = {"process_scope": "pid_start_ticks_tree_session", "process_memory_sampled": True}
        summary = sampler._scope_summary([
            dict(scope, processes=processes, cgroups=snapshot),
            dict(scope, processes=processes[:1], cgroups=snapshot),
            dict(scope, processes=later_processes, cgroups={"/bench": later_group}),
        ])
        self.assertEqual(summary["process_memory"]["sbc"]["pss_bytes"], {
            "samples": 2, "first": 28 * 1024, "last": 32 * 1024,
            "peak": 32 * 1024, "growth": 4 * 1024,
        })
        self.assertEqual(summary["cgroups"]["/bench"]["memory_current_peak_bytes"], 21000)
        self.assertEqual(summary["cgroups"]["/bench"]["memory_events_delta"], {"high": 2, "oom": 0})

    def test_reports_daemon_cpu_by_port_and_rejects_reused_pid(self):
        self.add_process(20, "rtpengine", 1, 20, 200)
        self.add_process(21, "rtpengine", 1, 21, 210)
        processes = sampler.read_processes({20: 200, 21: 210})
        path = self.proc.parent / "samples.jsonl"
        ports = {22250: (20, 200), 22251: (21, 210)}
        samples = []
        for index in range(3):
            samples.append({
                "ts_wall": index, "ts_mono": index,
                "cpu_selected": {"2": [100 * index, 0, 0, 100 * index, 0, 0, 0, 0]},
                "processes": [dict(proc, cpu_ticks=(proc["pid"] - 19) * 10 * index)
                              for proc in processes],
            })

        def read_summary():
            path.write_text("".join(json.dumps(row) + "\n" for row in samples))
            return sampler.summarize(path, [2], [4], rtpengine_instances=ports)

        result = read_summary()
        self.assertTrue(result["valid"])
        self.assertEqual(result["cpu"]["rtpengine_process_cpu_s"], 0.6)
        self.assertEqual(result["rtpengine_instances"]["ports"]["22250"]["cpu_core_avg_pct"], 10)
        self.assertEqual(result["rtpengine_instances"]["ports"]["22251"]["cpu_core_avg_pct"], 20)
        self.assertNotIn("rtpengine_instances", sampler.summarize(path, [2], [4]))

        samples[1]["processes"][1]["start_ticks"] = 211
        result = read_summary()
        self.assertFalse(result["valid"])
        self.assertEqual(result["rtpengine_instances"]["unexpected_processes"], [[21, 211]])
        self.assertEqual(result["rtpengine_instances"]["ports"]["22250"]["intervals"], 2)
        self.assertIsNone(result["rtpengine_instances"]["ports"]["22251"]["cpu_core_avg_pct"])

    def test_full_sbc_totals_include_services_when_requested(self):
        self.add_process(20, "rtpengine", 1, 20, 200)
        self.add_process(21, "cdr-spool", 1, 21, 210)
        processes = sampler.read_processes({20: 200, 21: 210})
        path = self.proc.parent / "services.jsonl"
        samples = [{
            "ts_wall": index, "ts_mono": index,
            "cpu_selected": {"2": [100 * index, 0, 0, 100 * index, 0, 0, 0, 0]},
            "processes": [dict(proc, cpu_ticks=(proc["pid"] - 19) * 10 * index) for proc in processes],
        } for index in range(3)]
        path.write_text("".join(json.dumps(sample) + "\n" for sample in samples))
        legacy = sampler.summarize(path, [2], [4])
        full = sampler.summarize(path, [2], [4], sbc_services=("cdr-spool",))
        self.assertEqual(full["sbc_services"]["cdr-spool"]["cpu_s"], 0.4)
        self.assertEqual(full["cpu"]["sbc_process_cpu_s"], 0.6)
        self.assertEqual(legacy["cpu"]["sbc_process_cpu_s"], 0.2)
        self.assertFalse(sampler.summarize(path, [2], [4], sbc_services=("node-agent",))["valid"])
        samples[1]["processes"] = [proc for proc in samples[1]["processes"] if proc["comm"] != "cdr-spool"]
        path.write_text("".join(json.dumps(sample) + "\n" for sample in samples))
        partial = sampler.summarize(path, [2], [4], sbc_services=("cdr-spool",))
        self.assertFalse(partial["valid"])
        self.assertEqual(partial["sbc_services"]["cdr-spool"]["intervals"], 0)

    def test_ng_aggregate_requires_each_daemon_and_each_counter(self):
        observations = {
            "22250": {"current": {"sessionsown": 32}, "total": {"relayedpackets": 140, "relayerrors": 0}},
            "22251": {"current": {"sessionsown": 32}, "total": {"relayedpackets": 120}},
        }
        self.assertEqual(sampler._aggregate_ng(observations), {
            "current": {"sessionsown": 64}, "total": {"relayedpackets": 260},
        })
        observations["22251"] = {"error": "prazo NG excedido"}
        self.assertIsNone(sampler._aggregate_ng(observations))


if __name__ == "__main__":
    unittest.main()
