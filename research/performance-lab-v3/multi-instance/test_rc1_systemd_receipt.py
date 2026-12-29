import sys
import unittest
from unittest.mock import patch

if sys.platform == "win32":
    raise unittest.SkipTest("validação de recibo do controlador Linux")

from rc1_systemd import SystemdLab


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
