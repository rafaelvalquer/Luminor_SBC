"""Prova os gates de identidade, ciclo de vida e operações de FD no strace."""

from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from audit_bridge_udp_lifecycle_trace import audit, bind_media


def syscall(time, call, hook=None, daemon=True):
    frames = []
    if hook:
        frames.append(f" > /tmp/bridge_udp_stage.so({hook}+0x6b) [0x1c2b]")
    if daemon:
        frames.append(" > /runtime/bin/rtpengine(control_ng_process+0x3db) [0x7288b]")
    return "\n".join([f"{time} {call}", *frames]) + "\n"


def bound(time, inode, port, host="127.0.0.1", hook="bind"):
    return syscall(time, f'bind(6<UDP:[{inode}]>, {{sa_family=AF_INET, sin_port=htons({port}), '
                   f'sin_addr=inet_addr("{host}")}}, 16) = 0', hook=hook)


class AuditLifecycleTraceTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.before = {"port": 30044, "fd": 6, "inode": 41}
        self.after = {"port": 30086, "fd": 6, "inode": 42}
        self.result = {
            "tracks_bound_ports": True,
            "lifecycle_batches": [{"sockets": [self.before]}, {"sockets": [self.before]},
                                  {"sockets": [self.after]}],
            "fd_recycles": [{"before": self.before, "after": self.after, "call_id": "new"}],
        }

    def write(self, *, first="", extra="", last="", end_time="1.300001"):
        calls = (
            (first or bound("1.100001", 41, 30044))
            + extra
            + syscall(end_time, "close(6<UDP:[41]>) = 0", hook="close")
            + bound("1.400001", 42, 30086)
            + (last or syscall("1.500001", "close(6<UDP:[42]>) = 0", hook="close"))
        )
        (self.root / "syscall.9").write_text(calls, encoding="utf-8")

    def test_joins_generations_and_ignores_supervisor_fds(self):
        self.write()
        (self.root / "syscall.10").write_text(
            syscall("1.200001", "close_range(3, 4294967295, 0) = 0", daemon=False)
            + syscall("1.200002", "fcntl(6, F_DUPFD_CLOEXEC, 0) = 7", daemon=False),
            encoding="utf-8",
        )
        report = audit(self.root, self.result)
        self.assertEqual(report["status"], "PASS")
        self.assertEqual(len(report["sockets"]), 2)
        self.assertEqual(report["sockets"][0]["bind"]["start_ns"], 1_100_001_000)
        self.assertEqual(report["sockets"][1]["close"]["tid"], 9)
        self.assertEqual(report["fd_recycles"][0]["after"], self.after)

    def test_matches_bind_split_between_unfinished_and_resumed(self):
        self.write(first=(
            '1.100001 bind(6<UDP:[41]>, {sa_family=AF_INET, sin_port=htons(30044), <unfinished ...>\n'
            + syscall("1.100004", '<... bind resumed>sin_addr=inet_addr("127.0.0.1")}, 16) = 0', hook="bind")
        ))
        bound_edge = audit(self.root, self.result)["sockets"][0]["bind"]
        self.assertEqual(bound_edge["start_ns"], 1_100_001_000)
        self.assertEqual(bound_edge["end_ns"], 1_100_004_000)

    def test_rejects_media_outside_observed_socket_lifetime(self):
        self.write()
        report = audit(self.root, self.result)
        for phase, label in zip(self.result["lifecycle_batches"], ("initial", "reoffer", "recycle"), strict=True):
            phase["label"] = label
        media = {"batches": [
            {"label": "initial", "first_ingress_realtime_ns": 1_150_000_000, "last_egress_realtime_ns": 1_200_000_000},
            {"label": "reoffer", "first_ingress_realtime_ns": 1_225_000_000, "last_egress_realtime_ns": 1_250_000_000},
            {"label": "recycle", "first_ingress_realtime_ns": 1_425_000_000, "last_egress_realtime_ns": 1_450_000_000},
        ]}
        self.assertEqual(len(bind_media(report, self.result, media)), 3)
        media["batches"][2]["first_ingress_realtime_ns"] = 1_375_000_000
        with self.assertRaisesRegex(ValueError, "fora do intervalo"):
            bind_media(report, self.result, media)

    def test_rejects_missing_hooks_when_reference_also_uses_preload(self):
        self.result["tracks_bound_ports"] = False
        self.result["instrument_sha256"] = "fixture"
        self.write(first=bound("1.100001", 41, 30044, hook=None))
        with self.assertRaisesRegex(ValueError, "sem o wrapper"):
            audit(self.root, self.result)

    def test_rejects_wrong_address_in_bind(self):
        self.write(first=bound("1.100001", 41, 30044, host="0.0.0.0"))
        with self.assertRaisesRegex(ValueError, "incompatível"):
            audit(self.root, self.result)

    def test_rejects_overlapping_fd_generations(self):
        self.write(end_time="1.450001")
        with self.assertRaisesRegex(ValueError, "sobrepostas"):
            audit(self.root, self.result)

    def test_rejects_missing_close_result(self):
        self.write(last="1.500001 close(6<UDP:[42]> <unfinished ...>\n")
        with self.assertRaisesRegex(ValueError, "close incompleto"):
            audit(self.root, self.result)

    def test_rejects_successful_replacement_or_uring(self):
        for call in (
            "close_range(3, 10, 0) = 0",
            "dup3(5<UDP:[900]>, 6, O_CLOEXEC) = 6",
            "fcntl(6<UDP:[41]>, F_DUPFD_CLOEXEC, 7) = 7",
            "io_uring_setup(64, {}) = 12",
        ):
            with self.subTest(call=call):
                self.write(extra=syscall("1.200001", call))
                with self.assertRaisesRegex(ValueError, "incompatível|altera o universo"):
                    audit(self.root, self.result)

    def test_accepts_unrelated_or_failed_descriptor_changes(self):
        self.write(extra=(
            syscall("1.200001", "close_range(20, ~0U, 0) = 0")
            + syscall("1.200002", "close_range(3, ~0U, CLOSE_RANGE_CLOEXEC) = 0")
            + syscall("1.200003", "dup3(5, 6, O_CLOEXEC) = -1 EBADF (Bad file descriptor)")
        ))
        self.assertEqual(audit(self.root, self.result)["status"], "PASS")


if __name__ == "__main__":
    unittest.main()
