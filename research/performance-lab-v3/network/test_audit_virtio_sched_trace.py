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

    def test_exports_all_ready_intervals_for_selected_relay_only(self):
        meta = deepcopy(META)
        meta["tasks"][0].update(role="rtpengine", ng_port=22253)
        meta["tasks"][1].update(role="rtpengine", ng_port=22252)
        self.assertNotIn("ready_intervals", analyze(TRACE, meta, BRIDGE))
        report = analyze(TRACE, meta, BRIDGE, ready_intervals_ng_port=22253)
        self.assertEqual(report["ready_intervals"], {
            "ng_port": 22253,
            "by_host_tid": {"123": [(1_050_000_000, 1_080_000_000, 1, False),
                                    (1_200_000_000, 1_230_000_000, 0, False),
                                    (1_460_000_000, 1_500_000_000, 1, False)]},
        })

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


def occupancy_switch(at, previous, current, state="R"):
    names = {0: "swapper/0", 123: "poller", 124: "cpoller", 200: "untracked"}
    return (f"trace [000] d..2. {at}: sched:sched_switch: "
            f"prev_comm={names[previous]} prev_pid={previous} prev_prio=120 prev_state={state} ==> "
            f"next_comm={names[current]} next_pid={current} next_prio=120")


def softirq(at, edge, vector, cpu=0):
    return f"trace [00{cpu}] d..2. {at}: irq:softirq_{edge}: vec={vector} [action=NET_RX]"


OCCUPANCY_TRACE = [
    occupancy_switch("0.900000", 0, 123),
    softirq("1.020000", "exit", 9),
    occupancy_switch("1.100000", 123, 200, "S"),
    wake("1.200000", cpu=1),
    softirq("1.220000", "entry", 3),
    softirq("1.240000", "entry", 2),
    occupancy_switch("1.250000", 200, 124),
    softirq("1.270000", "exit", 2),
    softirq("1.320000", "exit", 3),
    occupancy_switch("1.350000", 124, 0),
    occupancy_switch("1.450000", 0, 123),
    softirq("1.510000", "entry", 9),
    occupancy_switch("1.600000", 123, 200),
]


class OccupancyTest(unittest.TestCase):
    def setUp(self):
        self.meta = deepcopy(META)
        self.meta["occupancy_cpus"] = [0]
        self.meta["tasks"][0].update(role="rtpengine", ng_port=22251, pinned_cpu=0)
        self.meta["tasks"][1]["role"] = "opensips"

    def test_audits_switch_chain_and_softirq_without_counting_nested_time_twice(self):
        occupancy = analyze(OCCUPANCY_TRACE, self.meta, BRIDGE)["cpu_occupancy"]
        cpu = occupancy["cpus"]["0"]
        self.assertEqual(cpu["scheduled_ns"], {
            "idle": 100_000_000, "opensips": 100_000_000, "rtpengine": 250_000_000,
            "untracked": 150_000_000, "unknown": 1_400_000_000,
        })
        self.assertEqual(cpu["softirq"], {
            "observed_ns": 100_000_000, "by_vector_ns": {"2": 30_000_000, "3": 100_000_000},
            "trace_unpaired_entries": 1, "trace_unpaired_exits": 1,
        })
        wait, = occupancy["poller_longest_waits"]
        self.assertEqual(wait["window_monotonic_ns"], (1_200_000_000, 1_450_000_000))
        self.assertEqual(wait["ng_port"], 22251)
        self.assertEqual(wait["scheduled_ns"], {
            "idle": 100_000_000, "opensips": 100_000_000, "rtpengine": 0,
            "untracked": 50_000_000, "unknown": 0,
        })
        self.assertEqual(wait["untracked_tid_scheduled_ns"], {"200": 50_000_000})
        self.assertEqual(wait["softirq"]["observed_ns"], 100_000_000)

    def test_does_not_attribute_wait_to_dispatch_cpu_without_pinned_cpu(self):
        del self.meta["tasks"][0]["pinned_cpu"]
        occupancy = analyze(OCCUPANCY_TRACE, self.meta, BRIDGE)["cpu_occupancy"]
        wait, = occupancy["poller_longest_waits"]
        self.assertEqual(wait["dispatch_cpu"], 0)
        self.assertIsNone(wait["pinned_cpu"])
        self.assertNotIn("scheduled_ns", wait)
        self.assertNotIn("untracked_tid_scheduled_ns", wait)

    def test_rejects_an_incomplete_switch_chain_and_events_outside_scope(self):
        incomplete = [line for line in OCCUPANCY_TRACE if "1.250000" not in line]
        with self.assertRaisesRegex(ValueError, "cadeia sched_switch descontínua"):
            analyze(incomplete, self.meta, BRIDGE)
        with self.assertRaisesRegex(ValueError, "softirq inválida ou fora do escopo"):
            analyze([*OCCUPANCY_TRACE, softirq("1.700000", "exit", 9, cpu=1)], self.meta, BRIDGE)
        with self.assertRaisesRegex(ValueError, "fora da identidade"):
            analyze([*OCCUPANCY_TRACE, occupancy_switch("1.700000", 0, 200).replace("[000]", "[001]")],
                    self.meta, BRIDGE)

    def test_rejects_inconsistent_softirq_and_pinned_cpu(self):
        wrong_vector = [line if "1.270000" not in line else softirq("1.270000", "exit", 3)
                        for line in OCCUPANCY_TRACE]
        with self.assertRaisesRegex(ValueError, "softirq sem pareamento"):
            analyze(wrong_vector, self.meta, BRIDGE)
        self.meta["tasks"][0]["pinned_cpu"] = 1
        with self.assertRaisesRegex(ValueError, "afinidade fixa diverge"):
            analyze(OCCUPANCY_TRACE, self.meta, BRIDGE)

    def test_rejects_unobserved_or_repeated_cpu(self):
        for scope in ([0, 0], [2]):
            with self.subTest(scope=scope), self.assertRaisesRegex(ValueError, "contadores de CPU"):
                analyze(OCCUPANCY_TRACE, {**self.meta, "occupancy_cpus": scope}, BRIDGE)


if __name__ == "__main__":
    unittest.main()
