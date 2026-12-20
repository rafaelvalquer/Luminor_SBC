"""The legacy backup shares maintenance locks without adopting new streams."""

from contextlib import nullcontext
from pathlib import Path
import runpy
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


capture = runpy.run_path(str(Path(__file__).with_name("capture-unified-observability.py")))


class ObservabilityCaptureContractTest(unittest.TestCase):
    def test_format_one_locks_legacy_queues_and_rejects_w2(self):
        with TemporaryDirectory() as root, patch("pwd.getpwnam", return_value=SimpleNamespace(pw_uid=100)), \
                patch("grp.getgrnam", return_value=SimpleNamespace(gr_gid=101)):
            directory = Path(root)
            states = {name: directory / name for name in ("cdr", "routing", "rtcp-window")}
            states["cdr"].mkdir()
            states["routing"].mkdir()
            contract = {"LUMINOR_OBSERVABILITY_NODE": "fixture"}
            locks = []

            def locked_state(path, owner, *, require_drained):
                self.assertEqual(owner, 100)
                self.assertFalse(require_drained)
                locks.append(path)
                return nullcontext()

            tools = {
                "rotation": SimpleNamespace(identity=lambda info: (info.st_dev, info.st_ino),
                                            pinned_directory=lambda path, _: nullcontext(path)),
                "BASE": directory,
                "DEPLOY_LOCK": directory / "deploy.lock",
                "WRITER_LOCK": directory / "writer.lock",
                "STATES": states,
                "locked_file": lambda *_, **__: nullcontext(),
                "locked_state": locked_state,
                "canonical_directory": Path.stat,
                "require_stopped": lambda: None,
                "unit_status": lambda _: {"LoadState": "loaded", "ActiveState": "inactive",
                                          "MainPID": "0", "ControlPID": "0"},
                "settings": lambda _: contract,
            }
            with capture["quiescent_observability"](tools) as (_, queues, _, _):
                self.assertEqual(queues, {name: states[name] for name in ("cdr", "routing")})
            self.assertEqual(locks, [states["cdr"], states["routing"]])

            for discovery in ("compiler contract", "capture configuration"):
                with self.subTest(discovery=discovery):
                    locks.clear()
                    if discovery == "compiler contract":
                        contract["LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL"] = "/lab/rtcp-window/events.log"
                    else:
                        contract.pop("LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL")
                        (directory / "rtcp-w2.env").touch()
                    with self.assertRaisesRegex(RuntimeError, "snapshot format 1 does not cover"):
                        with capture["quiescent_observability"](tools):
                            self.fail("legacy snapshot accepted W2")
                    self.assertEqual(locks, [])


if __name__ == "__main__":
    unittest.main()
