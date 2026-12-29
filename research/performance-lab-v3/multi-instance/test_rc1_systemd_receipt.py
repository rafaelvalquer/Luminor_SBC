import sys
import unittest
from unittest.mock import Mock, patch

if sys.platform == "win32":
    raise unittest.SkipTest("validação de recibo do controlador Linux")

from rc1_systemd import SystemdLab, ephemeral_ports, media_port_overlap


class SystemdReceiptTest(unittest.TestCase):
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
