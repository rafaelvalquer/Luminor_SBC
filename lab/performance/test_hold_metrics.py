import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from io import StringIO

from hold_metrics import main, SECOND, select_samples, summarize, worker_summary


def sample(n):
    return {
        # Simule uma distinção pequena entre tempo de parede e monotônico.
        "utc_ns": (1 + n) * SECOND + n * 100_000_000,
        "monotonic_ns": (11 + n) * SECOND,
        "clock_ticks_per_second": 100,
        "page_size_bytes": 4096,
        "cpus": {"cpu": [30 * n, 0, 10 * n, 55 * n, 0, 0, 0, 5 * n, 15 * n, 0],
                 "cpu0": [30 * n, 0, 10 * n, 55 * n, 0, 0, 0, 5 * n, 15 * n, 0]},
        "frequency_mhz": [2400 + n * 100],
        "cgroup": {
            "cpu.stat": f"usage_usec {n * 500_000}\nnr_periods {n * 10}\nnr_throttled {n}\nthrottled_usec {n * 20}\n",
            "cpu.max": "75000 100000",
            "cpuset.cpus.effective": "0\n",
            "memory.current": str(1024 + n),
            "memory.peak": "2048",
            "memory.events": f"oom 0\noom_kill 0\nhigh {n}\n",
            "memory.swap.current": "0",
            "io.stat": f"8:0 rbytes={n * 4096} wbytes=0 rios={n} wios=0\n",
        },
        "net_dev": [
            f" priv0: {n * 1000} {n * 100} 0 0 0 0 0 0 {n * 500} {n * 50} 0 0 0 0 0 0",
            f" lo: {n * 99999} {n * 999} 0 0 0 0 0 0 {n * 99999} {n * 999} 0 0 0 0 0 0",
        ],
        "udp": ["Udp: InDatagrams InErrors RcvbufErrors SndbufErrors",
                f"Udp: {n * 100} {n} 0 0"],
        "processes": [{"pid": 21, "start_ticks": 5, "comm": "rtpengine",
                       "utime_ticks": n * 10, "stime_ticks": n * 5, "rss_pages": 10 + n,
                       "ctx": {"voluntary_ctxt_switches": n * 2, "nonvoluntary_ctxt_switches": n}}],
    }


class HoldMetricsTest(unittest.TestCase):
    def setUp(self):
        self.rows = [sample(n) for n in range(4)]
        self.sip = {
            "window_start_ns": 1 * SECOND,
            "window_end_ns": 4 * SECOND + 300_000_000,
        }

    def test_rates_use_monotonic_time_and_report_cpu_limit(self):
        result = summarize(self.rows, self.sip)
        cpu = result["cgroup"]["cpu"]
        self.assertEqual(cpu["equivalentes_de_nucleo"], 0.5)
        self.assertAlmostEqual(cpu["uso_percentual_do_teto_local"], 200 / 3)
        self.assertEqual(cpu["limite"]["teto_local_em_nucleos"], .75)
        self.assertEqual(cpu["delta_cpu_stat"]["nr_throttled"], 3)
        self.assertEqual(result["cgroup"]["memoria"]["bytes"]["maximo_amostrado"], 1027)
        self.assertEqual(result["cgroup"]["memoria"]["pico_historico_cgroup_bytes"]["fim"], 2048)
        self.assertEqual(result["cgroup"]["memoria"]["delta_eventos"]["high"], 3)
        self.assertEqual(result["cgroup"]["io_delta"]["rbytes"], 12_288)
        self.assertEqual(result["sistema"]["total"]["execucao_pct"], 40)
        self.assertEqual(result["sistema"]["por_cpu"]["cpu0"]["steal_pct"], 5)
        self.assertEqual(result["sistema"]["frequencia_mediana_mhz"], 2550)
        self.assertEqual(result["rede"]["recepcao_pps"], 100)
        self.assertEqual(result["rede"]["udp_delta"]["InErrors"], 3)
        self.assertNotIn("priv0", json.dumps(result))
        proc = result["processos"]["processos"][0]
        self.assertEqual(proc["rss_maximo_amostrado_bytes"], 13 * 4096)
        self.assertEqual(proc["delta_trocas_contexto"]["voluntary_ctxt_switches"], 6)
        self.assertAlmostEqual(proc["equivalentes_de_nucleo_na_janela"], .15)

    def test_device_without_io_counters_preserves_other_metrics(self):
        self.rows[0]["cgroup"]["io.stat"] += "8:32\n"
        self.rows[1]["cgroup"]["io.stat"] += "8:32 rbytes=0 wbytes=9 rios=0 wios=1\n"
        summary = summarize(self.rows, self.sip)
        self.assertIsNone(summary["cgroup"]["io_delta"])
        self.assertEqual(summary["cgroup"]["cpu"]["equivalentes_de_nucleo"], 0.5)

    def test_missing_edges_gaps_and_clock_reverse_are_invalid(self):
        with self.assertRaisesRegex(ValueError, "bordas"):
            summarize(self.rows[2:], self.sip)
        far = sample(5)
        with self.assertRaisesRegex(ValueError, "hiato"):
            summarize([self.rows[0], far], dict(self.sip, window_end_ns=far["utc_ns"]))
        self.rows[1]["monotonic_ns"] = self.rows[0]["monotonic_ns"]
        with self.assertRaisesRegex(ValueError, "relógio"):
            summarize(self.rows, self.sip)

    def test_intermediate_counter_reset_is_not_hidden_by_positive_end_delta(self):
        self.rows[2]["cgroup"]["cpu.stat"] = "usage_usec 1\nnr_periods 20\nnr_throttled 2\nthrottled_usec 40\n"
        with self.assertRaisesRegex(ValueError, "reset"):
            summarize(self.rows, self.sip)

    def test_cpu_hotplug_and_quota_change_are_invalid(self):
        self.rows[1]["cpus"]["cpu1"] = self.rows[1]["cpus"]["cpu0"]
        with self.assertRaisesRegex(ValueError, "lista de CPUs"):
            summarize(self.rows, self.sip)
        del self.rows[1]["cpus"]["cpu1"]
        self.rows[2]["cgroup"]["cpu.max"] = "max 100000"
        with self.assertRaisesRegex(ValueError, "quota"):
            summarize(self.rows, self.sip)

    def test_pid_reuse_does_not_compare_counters_across_incarnations(self):
        for row in self.rows[2:]:
            proc = row["processes"][0]
            proc["start_ticks"] = 7
            proc["utime_ticks"] -= 20
            proc["stime_ticks"] -= 10
        processes = summarize(self.rows, self.sip)["processos"]["processos"]
        self.assertEqual([(p["pid"], p["start_ticks"]) for p in processes], [(21, 5), (21, 7)])
        self.assertEqual([p["cpu_s_observados"] for p in processes], [.15, .15])
        self.assertTrue(all(not p["observado_em_toda_a_janela"] for p in processes))

    def test_kernel_tables_are_kept_in_raw_samples_only(self):
        baseline = summarize(self.rows, self.sip)
        for row in self.rows:
            row["kernel_table"] = "kernel capture evidence" * 100_000
        selected, _ = select_samples(iter(self.rows), self.sip["window_start_ns"], self.sip["window_end_ns"])
        self.assertTrue(all("kernel_table" not in row for row in selected))
        self.assertTrue(all("kernel_table" in row for row in self.rows))
        self.assertEqual(summarize(iter(self.rows), self.sip), baseline)

    def test_cli_jsonl_and_sip(self):
        with TemporaryDirectory() as temporary:
            base = Path(temporary)
            samples = base / "samples.jsonl"
            sip = base / "sip.json"
            samples.write_text("\n".join(map(json.dumps, self.rows)), encoding="utf-8")
            sip.write_text(json.dumps(self.sip), encoding="utf-8")
            with patch("sys.argv", ["hold_metrics.py", str(samples), "--sip", str(sip)]), \
                 patch("sys.stdout", new_callable=StringIO) as stdout:
                main()
            self.assertEqual(json.loads(stdout.getvalue())["cobertura"]["amostras"], 4)


class WorkerSummaryTest(unittest.TestCase):
    def test_worker_deltas_keep_identity_and_report_migration(self):
        first = {"pid": 10, "tid": 11, "start_ticks": 90, "engine": "rtpengine",
                 "comm": "media", "cpu_ticks": 10, "last_cpu": 16}
        rows = [
            {"clock_ticks_per_second": 100, "workers": [first]},
            {"clock_ticks_per_second": 100, "workers": [
                dict(first, cpu_ticks=85, last_cpu=18),
                dict(first, tid=12, start_ticks=95, cpu_ticks=3),
            ]},
        ]
        result = worker_summary(rows, 1)
        self.assertEqual(result["threads_observadas"], 2)
        self.assertEqual(result["threads_cobertas"], 1)
        self.assertEqual(result["threads"][0]["nucleos_equivalentes"], .75)
        self.assertEqual(result["threads"][0]["cpus_amostradas"], [16, 18])
        rows[1]["workers"][0]["cpu_ticks"] = 8
        with self.assertRaisesRegex(ValueError, "regrediu"):
            worker_summary(rows, 1)


if __name__ == "__main__":
    unittest.main()
