from contextlib import contextmanager
import errno
import json
from pathlib import Path
import sys
import tempfile
import unittest

from collect_threads import ProcDirectory, collect
from replay_stall import Process


def put_stat(path, tid, start, comm):
    fields = ["0"] * 36
    fields[0] = "S"
    fields[11:13] = ["120", "31"]
    fields[19] = str(start)
    path.write_text(f"{tid} ({comm}) {' '.join(fields)}\n", encoding="utf-8")


def put_status(path, tid, tgid, uid):
    path.write_text(
        f"Name:\ttexto-privado\nPid:\t{tid}\nTgid:\t{tgid}\nUid:\t{uid} {uid} {uid} {uid}\n"
        "State:\tS (sleeping)\nCpus_allowed_list:\t0-1,4\nvoluntary_ctxt_switches:\t42\n"
        "nonvoluntary_ctxt_switches:\t7\n",
        encoding="utf-8",
    )


class FixtureDirectory:
    def __init__(self, path, before_read):
        self.path = path
        self.before_read = before_read

    @contextmanager
    def directory(self, name):
        path = self.path / name
        if not path.is_dir():
            raise FileNotFoundError(errno.ENOENT, "fixture")
        yield FixtureDirectory(path, self.before_read)

    def names(self):
        return [path.name for path in self.path.iterdir()]

    def text(self, name):
        file = self.path / name
        self.before_read(file)
        return file.read_text(encoding="utf-8")


class CollectTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.process = self.root / "20"
        self.worker = self.process / "task/21"
        self.worker.mkdir(parents=True)
        self.caller_uid = 1001
        self.reads = []

        put_stat(self.process / "stat", 20, 100, "opensips")
        put_status(self.process / "status", 20, 20, self.caller_uid)
        put_stat(self.worker / "stat", 21, 105, "worker) named")
        put_status(self.worker / "status", 21, 20, self.caller_uid)
        (self.worker / "wchan").write_text("futex_wait_queue\n", encoding="utf-8")
        (self.worker / "stack").write_text(
            "[<fffffffff1234567>] futex_wait+0x01/0xaa [internal_module]\n"
            "linha-invalida-segredo\n",
            encoding="utf-8",
        )

    def run_capture(self, callback=None, process=Process(20, 100)):
        def read(file):
            self.reads.append(file.relative_to(self.root).as_posix())
            if callback:
                callback(file)
        result = collect(FixtureDirectory(self.root, read), [process], self.caller_uid)
        payload = json.dumps(result)
        for private in ("texto-privado", "f1234567", "internal_module", "linha-invalida-segredo"):
            self.assertNotIn(private, payload)
        return result["processos"][0]

    def test_snapshot_with_allowlisted_fields(self):
        record = self.run_capture()
        task = record["tarefas"][0]
        self.assertEqual(task["tid"], 21)
        self.assertEqual(task["start_ticks"], 105)
        self.assertEqual(task["estado_tarefa"], "S")
        self.assertEqual(task["cpu_user_ticks"], 120)
        self.assertEqual(task["cpu_kernel_ticks"], 31)
        self.assertEqual(task["cpus_permitidas"], "0-1,4")
        self.assertEqual(task["trocas_voluntarias"], 42)
        self.assertEqual(task["wchan"], {"estado": "ok", "valor": "futex_wait_queue"})
        self.assertEqual(task["stack"], {"estado": "ok", "valor": ["futex_wait"]})

    def test_permission_and_exit_during_read(self):
        def access(file):
            if file.name == "stack":
                raise PermissionError(errno.EPERM, "não publique isto")
            if file.name == "wchan":
                raise ProcessLookupError(errno.ESRCH, "não publique isto")

        record = self.run_capture(access)
        task = record["tarefas"][0]
        self.assertEqual(task["stack"], {"estado": "indisponivel", "motivo": "permissao"})
        self.assertEqual(task["wchan"], {"estado": "indisponivel", "motivo": "ausente"})

    def test_foreign_uid_is_rejected_before_tasks(self):
        put_status(self.process / "status", 20, 20, self.caller_uid + 1)
        self.assertEqual(self.run_capture()["estado"], "rejeitado")
        self.assertEqual(self.reads, ["20/stat", "20/status"])

    def test_other_command_and_wrong_start_never_read_tasks(self):
        self.assertEqual(self.run_capture(process=Process(20, 99))["estado"], "rejeitado")
        put_stat(self.process / "stat", 20, 100, "rtpengine")
        self.assertEqual(self.run_capture()["estado"], "rejeitado")
        self.assertEqual(self.reads, ["20/stat", "20/stat"])

    def test_foreign_task_is_rejected_before_wait_information(self):
        put_status(self.worker / "status", 21, 22, self.caller_uid)
        self.assertEqual(self.run_capture()["tarefas"][0]["estado"], "rejeitado")
        self.assertFalse(any(path.endswith(("/stack", "/wchan")) for path in self.reads))

    def test_process_recycled_during_read_discards_tasks(self):
        def access(file):
            if file.name == "stack":
                put_stat(self.process / "stat", 20, 101, "opensips")

        self.assertEqual(self.run_capture(access), {
            "pid": 20, "start_ticks_esperado": 100, "estado": "rejeitado", "motivo": "identidade_divergente",
        })

    def test_thread_recycled_during_read_discards_only_that_thread(self):
        def access(file):
            if file.name == "stack":
                put_stat(self.worker / "stat", 21, 107, "worker completada")

        self.assertEqual(self.run_capture(access)["tarefas"], [
            {"tid": 21, "estado": "rejeitado", "motivo": "identidade_divergente"},
        ])

    @unittest.skipUnless(sys.platform == "linux", "descritores de /proc requerem Linux")
    def test_directory_file_descriptors_using_fake_proc(self):
        with ProcDirectory.open(self.root) as directory:
            record = collect(directory, [Process(20, 100)], self.caller_uid)
        self.assertEqual(record["processos"][0]["tarefas"][0]["estado"], "ok")


if __name__ == "__main__":
    unittest.main()
