from copy import deepcopy
from pathlib import Path
import unittest
from unittest.mock import patch

from audit_virtio_sched_trace import analyze, load_bridge_window


NS = 1_000_000_000
BRIDGE = {"host_window_start": 101, "host_window_end": 103}
META = {
    "tasks": [
        {"host_tid": 123, "local_tid": 9, "start_ticks": 42, "comm": "poller"},
        {"host_tid": 124, "local_tid": 10, "start_ticks": 43, "comm": "cpoller"},
    ],
    "anchors": [
        {"mono_start_ns": n - 1000, "mono_end_ns": n + 1000, "wall_ns": 100 * NS + n}
        for n in range(NS // 2, 4 * NS, NS // 2)
    ],
    "overruns": {
        cpu: {"overrun": 0, "commit_overrun": 0, "dropped_events": 0}
        for cpu in ("0", "cpu1")
    },
    "collector_cpu_ns": 30_000_000,
    "tracing_start_ns": 500_000_000,
    "tracing_end_ns": 3_500_000_000,
}


def switch(at, cpu, outgoing, state="R+"):
    poller = "poller prev_pid=123 prev_prio=120"
    other = "worker prev_pid=200 prev_prio=120"
    initial, next_ = (poller, other) if outgoing else (other, poller)
    return (f"poller-123 [00{cpu}] d..2. {at}: sched_switch: prev_comm={initial} "
            f"prev_state={state} ==> next_comm={next_.replace('prev_', 'next_')}")


def wake(at, cpu=1):
    return f"worker-200 [00{cpu}] d..2. {at}: sched_wakeup: comm=poller pid=123 prio=120 target_cpu=000"


TRACE = [
    "# tracer: nop",
    switch("1.050000", 0, True),
    switch("1.080000", 1, False),
    switch("1.150000", 1, True, "S"),
    wake("1.200000"),
    wake("1.205000"),
    switch("1.230000", 0, False),
    switch("1.300000", 0, True, "D"),
    switch("1.400000", 0, False),
    switch("1.460000", 0, True, "R"),
    switch("1.500000", 1, False),
]


class VirtioSchedTraceTest(unittest.TestCase):
    def test_classifies_closed_intervals_and_keeps_duplicate_wake_from_moving_start(self):
        report = analyze(iter(TRACE), META, BRIDGE)
        self.assertEqual(report["window_host_monotonic_ns"], (NS, 3 * NS))
        self.assertEqual(report["collector_cpu_pct_one_core"], 1.0)
        worker, idle = report["tasks"]
        self.assertEqual(worker["dispatches"], 4)
        self.assertEqual(worker["cpus_observed"], [0, 1])
        self.assertEqual(worker["cpu_changes_between_dispatches"], 2)
        self.assertEqual(worker["open_at_start"], 1)
        self.assertEqual(worker["open_at_end"], 1)
        for metric, count, total in (
            ("running", 3, 200),
            ("runnable_wait", 3, 100),
            ("resolved_blocked", 1, 50),
            ("indeterminate_wait", 1, 100),
        ):
            self.assertEqual(worker[metric]["intervals"], count)
            self.assertEqual(worker[metric]["total_ns"], total * 1_000_000)
        self.assertEqual(idle["events"], 0)
        self.assertIsNone(idle["runnable_wait"]["p99_ns"])

    def test_accepts_wake_to_dispatch_when_initial_sleep_start_is_unobserved(self):
        trace = [wake("1.100000"), switch("1.200000", 0, False), switch("1.300000", 0, True)]
        worker = analyze(trace, META, BRIDGE)["tasks"][0]
        self.assertEqual(worker["runnable_wait"]["total_ns"], 100_000_000)
        self.assertEqual(worker["resolved_blocked"]["intervals"], 0)
        self.assertEqual(worker["open_at_start"], 1)

    def test_rejects_overrun_and_missing_cpu_counters(self):
        for field in ("overrun", "commit_overrun", "dropped_events"):
            with self.subTest(field=field):
                meta = deepcopy(META)
                meta["overruns"]["cpu1"][field] = 1
                with self.assertRaisesRegex(ValueError, "perda de eventos"):
                    analyze(TRACE, meta, BRIDGE)
        with self.assertRaisesRegex(ValueError, "CPU ou timestamp"):
            analyze(TRACE, {**META, "overruns": {"0": META["overruns"]["0"]}}, BRIDGE)
        with self.assertRaisesRegex(ValueError, "marcador de perda"):
            analyze([*TRACE, "CPU:1 [LOST 15 EVENTS]"], META, BRIDGE)

    def test_rejects_clock_jump_and_short_trace(self):
        meta = deepcopy(META)
        for anchor in meta["anchors"][3:]:
            anchor["wall_ns"] += 100_000_000
        with self.assertRaisesRegex(ValueError, "descontinuidade"):
            analyze(TRACE, meta, BRIDGE)
        with self.assertRaisesRegex(ValueError, "trace monotônico não cobre"):
            analyze(TRACE, {**META, "tracing_end_ns": 2_900_000_000}, BRIDGE)
        with self.assertRaisesRegex(ValueError, "âncoras de relógio não cobrem"):
            analyze(TRACE, {**META, "anchors": META["anchors"][:-2]}, BRIDGE)

    def test_rejects_foreign_identity_and_inconsistent_switches(self):
        with self.assertRaisesRegex(ValueError, "fora da identidade"):
            analyze([TRACE[1].replace("prev_comm=poller", "prev_comm=foreign"), *TRACE[2:]], META, BRIDGE)
        with self.assertRaisesRegex(ValueError, "switch-out consecutivo"):
            analyze([TRACE[1], switch("1.070000", 0, True), *TRACE[2:]], META, BRIDGE)

    def test_clock_and_event_envelope_are_checked(self):
        with self.assertRaisesRegex(ValueError, "relógio monotônico comum"):
            analyze(TRACE, {**META, "clock": "local"}, BRIDGE)
        with self.assertRaisesRegex(ValueError, "timestamp fora do envelope"):
            analyze([switch("0.499998", 0, True), *TRACE], META, BRIDGE)

    def test_window_can_come_from_sip_if_bridge_audit_is_missing(self):
        root = Path("fixture")
        with patch.object(Path, "read_text", side_effect=FileNotFoundError), patch(
            "audit_virtio_bridge.verify_load", return_value=((101, 103), {}, {})
        ) as verify:
            self.assertEqual(load_bridge_window(root), (BRIDGE, "sip"))
        verify.assert_called_once_with(root, root / "host.pcap")


if __name__ == "__main__":
    unittest.main()
