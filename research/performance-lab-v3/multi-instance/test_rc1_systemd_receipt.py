from copy import deepcopy
from dataclasses import asdict
from hashlib import sha256
import json
import os
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

if sys.platform == "win32":
    raise unittest.SkipTest("validação de recibo do controlador Linux")

from capacity_config import capacity_layout
from rc1_systemd import SystemdLab, ephemeral_ports, evi_listener_inode, media_port_overlap, startup_spool, validate_media_rows
from rc1_systemd import launch, media_argv, sip_argv


class SystemdReceiptTest(unittest.TestCase):
    def test_launch_uses_native_args_on_all_expanded_instances_and_preserves_rollback(self):
        base = Path("/fixture")
        expanded = capacity_layout([0, 1, 2, 3], 4, 1640, shards=4, rc1_ports=True)
        rows = [asdict(row) for row in expanded.daemons]
        legacy = [{**rows[0], "port_max": 31503, "cpus": [0, 1, 2, 3]}]
        sip = ["/opt/luminor-rc1/runtime/bin/opensips", "-m", "128", "-F",
               "-P", "/run/luminor-rc1-lab-sip/opensips.pid", "-f", "/fixture/opensips.cfg"]
        self.assertEqual(sip_argv(base, legacy), sip)
        sip[2] = "2048"
        self.assertEqual(sip_argv(base, rows), sip)
        timeouts = ["--offer-timeout=60", "--silent-timeout=1113", "--timeout=1173"]
        self.assertEqual(media_argv(legacy[0], legacy), [
            "/opt/luminor-rc1/runtime/bin/rtpengine", "--config-file=none", "--foreground",
            "--log-stderr", "--delete-delay=0", "--table=-1", "--interface=192.168.56.20",
            "--listen-ng=127.0.0.1:22250", "--num-threads=4", "--port-min=24000",
            "--port-max=31503",
        ])
        backend = Mock()
        backend.validate.return_value = base, rows
        with (patch("rc1_systemd.assert_start_ports"),
              patch("rc1_systemd.os.sched_setaffinity") as affinity,
              patch("rc1_systemd.os.execv") as execv):
            launch(backend, "sip", None)
            execv.assert_called_once_with(sip[0], sip)
            for row in rows:
                with self.subTest(set_id=row["set_id"]):
                    args = media_argv(row, rows)
                    self.assertEqual(args[-3:], timeouts)
                    launch(backend, "media", row["set_id"])
                    affinity.assert_called_with(0, row["cpus"])
                    execv.assert_called_with(args[0], args)
        runtime = SystemdLab()
        with (patch.object(runtime, "assert_unit_stopped"),
              patch("rc1_systemd.unit_status", return_value=("active", 1, "same", None)),
              patch("rc1_systemd.ng.ping", return_value=True),
              patch("rc1_systemd.ng.statistics", return_value={"currentstatistics": {"sessionstotal": 0}}),
              patch("rc1_systemd.ng.list_calls", return_value={"count": 0}),
              patch("rc1_systemd.process_identity") as identity):
            runtime.ready(base, rows)
            ready_calls = identity.call_args_list
            self.assertEqual(ready_calls[0].args, ("luminor-rc1-lab-sip.service", sip))
            identity.reset_mock()
            runtime.stopped_sip_proof(rows)
            self.assertEqual(identity.call_args_list, ready_calls[1:])

    def test_terminal_receipt_requires_same_revision_and_live_invocations(self):
        old, new = "a" * 64, "b" * 64
        identity = {"sip": {"pid": 7, "invocation": "original"}, "media": {}}
        event = {"effect": "open", "generation": new, "confirmed": True,
                 "proof": {"admission": "open", "identity": identity}}
        journal = {"previous": old, "target": new, "status": "applied", "events": [event]}
        backend = SystemdLab()
        with (patch.object(backend, "validate", return_value=(None, [])),
              patch.object(backend, "selected", return_value=new),
              patch.object(backend, "ready", return_value=identity) as ready,
              patch.object(backend, "mi", return_value=1) as mi):
            backend.verify_terminal(journal, old, new)
            with self.assertRaisesRegex(RuntimeError, "gerações autorizadas"):
                backend.verify_terminal(journal, new, old)
            mi.return_value = 0
            with self.assertRaisesRegex(RuntimeError, "invocações ativas"):
                backend.verify_terminal(journal, old, new)
            mi.return_value = 1
            ready.side_effect = [identity, {"sip": {"pid": 8, "invocation": "other"}, "media": {}}]
            with self.assertRaisesRegex(RuntimeError, "invocações ativas"):
                backend.verify_terminal(journal, old, new)


    def test_preflight_compares_target_and_preserves_prior_generation(self):
        old, new = "a" * 64, "b" * 64
        identity = {"sip": {"pid": 7, "invocation": "original"}, "media": {}}
        rows = {
            old: [{"port_min": 24000, "port_max": 31499}],
            new: [{"port_min": 30156, "port_max": 32207}],
        }
        backend = SystemdLab()
        available = Mock()
        with (patch.object(backend, "validate", side_effect=lambda generation: (None, rows[generation])),
              patch.object(backend, "selected", return_value=old),
              patch.object(backend, "ready", return_value=identity),
              patch.object(backend, "mi", return_value=1),
              patch("rc1_systemd.EPHEMERAL_PORTS", available)):
            available.read_text.return_value = "31504 60999"
            proof = backend.preflight(old, new)
            self.assertEqual(proof["ephemeral_ports"], [31504, 60999])
            self.assertEqual(proof["conflicts"], [[30156, 32207]])
            self.assertIsNone(backend.preflight(new, old))
            journal = {"previous": old, "target": new, "status": "rejected", "events": [], "preflight": proof}
            available.read_text.return_value = "32768 60999"
            backend.verify_terminal(journal, old, new)
            for wrong in ({"conflicts": [[24000, 31499]]}, {"ephemeral_ports": [32768, 60999]},
                          {"identity": {"sip": {"pid": 9, "invocation": "other"}}}):
                with self.assertRaisesRegex(RuntimeError, "geração anterior intacta"):
                    backend.verify_terminal({**journal, "preflight": {**proof, **wrong}}, old, new)
            journal["events"] = [{"effect": "quiesce"}]
            with self.assertRaisesRegex(RuntimeError, "geração anterior intacta"):
                backend.verify_terminal(journal, old, new)

    def test_ephemeral_range_boundaries_and_malformed_input(self):
        rows = [{"port_min": 24000, "port_max": 31503}]
        with patch("rc1_systemd.EPHEMERAL_PORTS") as source:
            for span in ("31503 60999", "20000 24000"):
                source.read_text.return_value = span
                self.assertTrue(media_port_overlap(rows, ephemeral_ports()))
            for span in ("31504 60999", "20000 23999"):
                source.read_text.return_value = span
                self.assertFalse(media_port_overlap(rows, ephemeral_ports()))
            for span in ("31503", "0 60000", "65535 31503", "32768 65536", "not a range"):
                source.read_text.return_value = span
                with self.assertRaises(ValueError):
                    media_port_overlap(rows, ephemeral_ports())

    def test_collision_refuses_start_and_open_before_systemd_or_mi(self):
        backend = SystemdLab()
        rows = [{"port_min": 24000, "port_max": 31503}]
        with (patch.object(backend, "validate", return_value=(None, rows)),
              patch.object(backend, "ready", return_value={}),
              patch.object(backend, "selected", return_value="a" * 64),
              patch.object(backend, "mi", return_value=0) as mi,
              patch("rc1_systemd.systemctl") as systemctl,
              patch("rc1_systemd.EPHEMERAL_PORTS") as source):
            source.read_text.return_value = "31503 60999"
            for action in (backend.start_closed, backend.open):
                with self.assertRaisesRegex(RuntimeError, "faixa efêmera"):
                    action("a" * 64)
            mi.assert_called_once_with("read")
            systemctl.assert_not_called()


    def test_expanded_plan_requires_exact_integer_rows_trunks_and_priority(self):
        plan = capacity_layout([0, 1, 2, 3], 4, 1640, shards=4, rc1_ports=True)
        media = json.loads(json.dumps({"capacity_calls": 1640, "cdr_nice": 5,
                                       "daemons": [asdict(row) for row in plan.daemons],
                                       "trunk_sets": plan.trunk_sets}))
        self.assertEqual(validate_media_rows(media), media["daemons"])
        for field, value in (("capacity_calls", 1640.0), ("capacity_calls", 1644), ("cdr_nice", 0), ("cdr_nice", 5.0)):
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                validate_media_rows({**media, field: value})
        with self.assertRaisesRegex(ValueError, "pool ou socket"):
            validate_media_rows({key: value for key, value in media.items() if key != "capacity_calls"})
        for index, field, value in ((0, "port_max", 26049), (3, "port_max", 32209),
                                    (0, "ng_port", 22350), (1, "cpus", [True]), (1, "cpus", [0])):
            changed = deepcopy(media)
            changed["daemons"][index][field] = value
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "quatro pools"):
                validate_media_rows(changed)
        with self.assertRaisesRegex(ValueError, "quatro pools"):
            validate_media_rows({**media, "trunk_sets": {**plan.trunk_sets, "pbx_2": 50}})

    def test_expanded_descriptor_requires_opt_in_marker(self):
        plan = capacity_layout([0, 1, 2, 3], 4, 1640, shards=4, rc1_ports=True)
        media = {"capacity_calls": 1640, "cdr_nice": 5,
                 "daemons": [asdict(row) for row in plan.daemons], "trunk_sets": plan.trunk_sets}
        with TemporaryDirectory() as temp:
            state = Path(temp)
            contents = {"opensips.cfg": b"effective", "opensips.rc1.cfg": b"sealed",
                        "rc1-revision.json": json.dumps({"media": media}).encode()}
            receipt = json.dumps({name: sha256(raw).hexdigest() for name, raw in contents.items()},
                                 sort_keys=True).encode()
            revision = sha256(receipt).hexdigest()
            dest = state / "generations" / revision
            dest.mkdir(parents=True)
            for name, raw in {**contents, "generation.json": receipt}.items():
                (dest / name).write_bytes(raw)
            with (patch("rc1_systemd.STATE", state),
                  patch("rc1_systemd.EXPAND_G729", state / "missing-marker"),
                  self.assertRaisesRegex(ValueError, "opt-in")):
                SystemdLab().validate(revision)

    def test_expanded_start_checks_spool_before_starting_any_unit(self):
        backend = SystemdLab()
        rows = [{"port_min": 30156, "port_max": 32207}]
        with (patch.object(backend, "validate", return_value=(None, rows)),
              patch("rc1_systemd.assert_start_ports"),
              patch("rc1_systemd.startup_spool", side_effect=RuntimeError("spool ausente")),
              patch("rc1_systemd.systemctl") as systemctl):
            with self.assertRaisesRegex(RuntimeError, "spool ausente"):
                backend.start_closed("a" * 64)
            systemctl.assert_not_called()

    def test_expanded_open_refuses_changed_spool_before_opening_mi(self):
        backend = SystemdLab()
        backend.closed_spool = {"invocation": "started"}
        rows = [{"port_min": 30156, "port_max": 32207}]
        revision = "a" * 64
        with (patch.object(backend, "validate", return_value=(None, rows)),
              patch.object(backend, "selected", return_value=revision),
              patch.object(backend, "mi", return_value=0) as mi,
              patch.object(backend, "startup_ready", return_value={"cdr_spool": {"invocation": "restarted"}})):
            with self.assertRaisesRegex(RuntimeError, "spool esperado"):
                backend.open(revision)
            mi.assert_called_once_with("read")

    def test_expanded_open_requires_same_spool_after_opening_mi(self):
        backend = SystemdLab()
        backend.closed_spool = {"invocation": "started"}
        revision = "a" * 64
        rows = [{"port_min": 30156, "port_max": 32207}]
        with (patch.object(backend, "validate", return_value=(None, rows)),
              patch.object(backend, "selected", return_value=revision),
              patch.object(backend, "mi", side_effect=[0, 1]),
              patch("rc1_systemd.assert_start_ports"),
              patch.object(backend, "startup_ready", side_effect=[
                  {"cdr_spool": backend.closed_spool}, {"cdr_spool": {"invocation": "restarted"}}
              ])):
            with self.assertRaisesRegex(RuntimeError, "abertura na mesma geração"):
                backend.open(revision)

    def test_startup_spool_requires_runtime_hash_but_legacy_does_not_read_it(self):
        expanded = [{"port_min": 30156, "port_max": 32207}]
        legacy = [{"port_min": 24000, "port_max": 31499}]
        identity = {"sha256": "a" * 64, "pid": 25}
        with (patch("pathlib.Path.read_bytes", return_value=json.dumps({"cdr-spool": "a" * 64}).encode()) as read,
              patch("rc1_systemd.cdr_spool_priority", return_value={"identity": identity}) as probe):
            self.assertIsNone(startup_spool(Path("/legacy"), legacy))
            read.assert_not_called()
            probe.assert_not_called()
            self.assertEqual(startup_spool(Path("/target"), expanded), identity)
            identity["sha256"] = "b" * 64
            with self.assertRaisesRegex(RuntimeError, "binário selado"):
                startup_spool(Path("/target"), expanded)

    def test_expanded_receipt_binds_historical_spool_and_allows_qualified_restart(self):
        backend = SystemdLab()
        old, new = "a" * 64, "b" * 64
        historical = {"invocation": "first", "sha256": "c" * 64}
        current = {"invocation": "second", "sha256": "c" * 64}
        identity = {"sip": {"invocation": "original"}, "media": {}}
        ready = {**identity, "cdr_spool": historical}
        events = [{"effect": "start_closed", "generation": new, "confirmed": True, "proof": ready},
                  {"effect": "open", "generation": new, "confirmed": True,
                   "proof": {"admission": "open", "identity": ready}}]
        journal = {"previous": old, "target": new, "status": "applied", "events": events}
        with (patch.object(backend, "validate", return_value=(None, [])),
              patch.object(backend, "selected", return_value=new),
              patch.object(backend, "ready", return_value=identity),
              patch.object(backend, "mi", return_value=1),
              patch("rc1_systemd.startup_spool", return_value=current)):
            backend.verify_terminal(journal, old, new)
            events[0]["proof"] = {**ready, "cdr_spool": current}
            with self.assertRaisesRegex(RuntimeError, "partida e à abertura"):
                backend.verify_terminal(journal, old, new)


    def test_evi_listener_must_be_held_by_the_spool_process(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "evi.sock"
            with patch("rc1_systemd.CDR_EVI", path):
                with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as listener:
                    listener.bind(str(path))
                    fd = Path(f"/proc/self/fd/{listener.fileno()}").readlink().name
                    self.assertEqual(f"socket:[{evi_listener_inode(os.getpid())}]", fd)
                with self.assertRaisesRegex(RuntimeError, "listener datagrama"):
                    evi_listener_inode(os.getpid())
