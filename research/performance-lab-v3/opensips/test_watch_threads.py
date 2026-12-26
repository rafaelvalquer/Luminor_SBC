import json
from pathlib import Path
import tempfile
import unittest

from replay_stall import Process
from test_collect_threads import FixtureDirectory, put_stat, put_status
from watch_threads import InvalidSampler, SCOPE, SamplerTail, capture, target_processes, watch


ROOT = Process(20, 100)
OWNER_UID = 1001


def process(pid, start, owner=ROOT):
    return {
        "pid": pid,
        "start_ticks": start,
        "scope_root_pid": owner.pid,
        "scope_root_start_ticks": owner.start_ticks,
        "comm": "opensips",
        "cmdline": "confidencial",
    }


def sample_data(timestamp, *, scope=SCOPE):
    return {
        "ts_mono": timestamp,
        "process_scope": scope,
        "processes": [process(20, 100), process(22, 101), process(23, 110, Process(23, 110)),
                      process(24, 111, Process(20, 99))],
        "ng_secret": "dado-nao-publicado",
    }


def sample_line(timestamp, scope=SCOPE):
    return (json.dumps(sample_data(timestamp, scope=scope)) + "\n").encode()


class FakeClock:
    def __init__(self, ticks, file, writes):
        self.ticks = ticks
        self.file = file
        self.writes = iter(writes)
        self.next = next(self.writes, None)

    def monotonic(self):
        return self.ticks

    def sleep(self, interval):
        self.ticks += interval
        while self.next is not None and self.next[0] <= self.ticks + 1e-6:
            with self.file.open("ab") as trace:
                trace.write(self.next[1])
            self.next = next(self.writes, None)


class WatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.sampler = self.root / "sampler.jsonl"
        self.sampler.touch()
        self.tail = SamplerTail(self.sampler)
        self.addCleanup(self.tail.close)
        self.reads = []
        self.proc = FixtureDirectory(self.root, lambda file: self.reads.append(file.parent.name))
        for pid, start in ((20, 100), (22, 101), (23, 110), (24, 111)):
            proc = self.root / str(pid)
            task = proc / "task" / str(pid)
            task.mkdir(parents=True)
            for path in (proc, task):
                put_stat(path / "stat", pid, start, "opensips")
                put_status(path / "status", pid, pid, OWNER_UID)
            (task / "wchan").write_text("futex_wait\n", encoding="utf-8")
            (task / "stack").write_text("[<0>] futex_wait+0x1/0xaa\n", encoding="utf-8")

    def test_partial_is_ignored_and_appended_line_is_read(self):
        line = sample_line(101)
        self.sampler.write_bytes(sample_line(100) + line[:-1])
        self.assertEqual(self.tail.poll()[0], 100)
        with self.sampler.open("ab") as trace:
            trace.write(b"\n")
        self.assertEqual(self.tail.poll()[0], 101)

    def test_truncation_invalidates_latest(self):
        self.sampler.write_bytes(sample_line(100))
        self.assertEqual(self.tail.poll()[0], 100)
        self.sampler.write_bytes(b"")
        with self.assertRaises(InvalidSampler):
            self.tail.poll()

    def test_complete_out_of_order_timestamp_is_rejected(self):
        self.sampler.write_bytes(sample_line(100) + sample_line(99))
        with self.assertRaises(InvalidSampler):
            self.tail.poll()

    def test_owner_scope_excludes_foreign_roots_and_recycled_root_prefix(self):
        self.assertEqual(target_processes(sample_data(100), ROOT), [Process(20, 100), Process(22, 101)])
        self.assertIsNone(target_processes(sample_data(100, scope="global"), ROOT))
        missing = sample_data(100)
        missing["processes"].pop(0)
        self.assertIsNone(target_processes(missing, ROOT))

    def test_scheduled_window_uses_latest_complete_owned_sample(self):
        first = sample_line(101.2)
        fake = FakeClock(100, self.sampler, [
            (100.0, sample_line(100)),
            (101.2, first[:-1]),
            (101.4, b"\n"),
            (104.0, sample_line(104, scope="global")),
        ])
        reports = []
        missed = watch(self.tail, self.proc, ROOT, OWNER_UID, 100, [1, 4], 0.8, reports.append,
                       monotonic=fake.monotonic, sleep=fake.sleep)
        self.assertEqual(missed, 1)
        self.assertEqual(reports[0]["estado"], "coletado")
        self.assertAlmostEqual(reports[0]["offset_amostra_s"], 1.2)
        self.assertEqual([proc["pid"] for proc in reports[0]["tarefas"]["processos"]], [20, 22])
        self.assertEqual(reports[1]["motivo"], "escopo_sem_raiz_verificada")
        self.assertNotIn("23", self.reads)
        self.assertNotIn("24", self.reads)
        for secret in ("confidencial", "dado-nao-publicado"):
            self.assertNotIn(secret, json.dumps(reports))

    def test_late_watcher_does_not_replay_missed_offset(self):
        self.sampler.write_bytes(sample_line(100.2))
        fake = FakeClock(101, self.sampler, [])
        reports = []
        self.assertEqual(watch(self.tail, self.proc, ROOT, OWNER_UID, 100, [0], 0.8, reports.append,
                               monotonic=fake.monotonic, sleep=fake.sleep), 1)
        self.assertEqual(reports[0]["motivo"], "janela_expirada")
        self.assertEqual(self.reads, [])

    def test_root_recycled_during_child_read_discards_snapshot(self):
        def recycle(file):
            if file == self.root / "22/task/22/stack":
                put_stat(self.root / "20/stat", 20, 103, "opensips")
        proc = FixtureDirectory(self.root, recycle)
        result = capture(proc, ROOT, [ROOT, Process(22, 101)], OWNER_UID)
        self.assertEqual(result, {"estado": "indisponivel", "motivo": "raiz_divergente"})


    def test_live_recycled_root_rejected_before_opening_child(self):
        put_stat(self.root / "20/stat", 20, 103, "opensips")
        result = capture(self.proc, ROOT, [ROOT, Process(22, 101)], OWNER_UID)
        self.assertEqual(result, {"estado": "indisponivel", "motivo": "raiz_divergente"})
        self.assertEqual(self.reads, ["20"])


if __name__ == "__main__":
    unittest.main()
