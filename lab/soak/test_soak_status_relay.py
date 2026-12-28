from io import StringIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import soak_status_relay as relay


def stream(*records):
    return StringIO("".join(json.dumps(record) + "\n" for record in records))


class SoakStatusRelayTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)

    def test_generator_exit_is_published_last(self):
        files = dict(zip(relay.DETAILS, ("start\n", "end\n", "{}\n")))
        files[relay.EXIT] = "0\n"
        publish = relay.publish

        def checked(directory, name, content):
            self.assertFalse((directory / relay.EXIT).exists())
            if name == relay.EXIT:
                for detail in relay.DETAILS:
                    self.assertEqual((directory / detail).read_text(), files[detail])
            publish(directory, name, content)

        with patch.object(relay, "publish", side_effect=checked):
            relay.receive("generator", self.directory, stream(files))
        relay.receive("generator", self.directory, stream(files))
        self.assertEqual((self.directory / relay.EXIT).read_text(), "0\n")

    def test_conflicting_replay_leaves_existing_result(self):
        relay.receive("generator", self.directory, stream({relay.EXIT: "9\n"}))
        with self.assertRaisesRegex(ValueError, "conflicting"):
            relay.receive("generator", self.directory, stream({relay.EXIT: "8\n"}))
        self.assertEqual((self.directory / relay.EXIT).read_text(), "9\n")

    def test_truncation_and_incomplete_success_do_not_publish_exit(self):
        for record in (StringIO('{"run-exit-code.txt":"0"}'), stream({relay.EXIT: "0"})):
            with self.assertRaises(ValueError):
                relay.receive("generator", self.directory, record)
            self.assertEqual(list(self.directory.iterdir()), [])

    def test_write_failure_leaves_exit_unpublished_and_replay_recovers(self):
        files = {relay.EXIT: "9", relay.DETAILS[0]: "start", relay.DETAILS[1]: "end"}
        publish = relay.publish

        def interrupted(directory, name, content):
            if name == relay.DETAILS[1]:
                raise OSError("copy interrupted")
            publish(directory, name, content)

        with patch.object(relay, "publish", side_effect=interrupted):
            with self.assertRaises(OSError):
                relay.receive("generator", self.directory, stream(files))
        self.assertFalse((self.directory / relay.EXIT).exists())
        relay.receive("generator", self.directory, stream(files))
        self.assertEqual((self.directory / relay.EXIT).read_text(), "9")

    def test_failure_precedes_readiness_when_both_already_exist(self):
        (self.directory / relay.READY).touch()
        (self.directory / relay.FAILED).write_text("1\n")
        with patch.object(relay, "emit") as emit:
            relay.send("sbc", self.directory, 2)
        emit.assert_called_once_with({relay.FAILED: "1\n"})

    def test_ready_followed_by_failure_preserves_both_events(self):
        relay.receive("sbc", self.directory, stream({relay.READY: ""}, {relay.FAILED: "1\n"}))
        self.assertTrue((self.directory / relay.READY).is_file())
        self.assertEqual((self.directory / relay.FAILED).read_text(), "1\n")

    def test_sampler_success_does_not_preempt_launcher_failure(self):
        (self.directory / relay.READY).touch()
        (self.directory / "soak-result.json").write_text('{"passed": true}\n')

        def finish_launcher(seconds):
            (self.directory / relay.SBC_EXIT).write_text("124\n")

        with patch.object(relay.time, "sleep", side_effect=finish_launcher), patch.object(relay, "emit") as emit:
            relay.send("sbc", self.directory, 2)
        self.assertEqual([call.args[0] for call in emit.call_args_list], [{relay.READY: ""}, {relay.FAILED: "124\n"}])

    def test_disconnect_after_ready_does_not_invent_a_peer_exit(self):
        with self.assertRaisesRegex(ValueError, "ended without"):
            relay.receive("sbc", self.directory, stream({relay.READY: ""}))
        self.assertFalse((self.directory / relay.FAILED).exists())


if __name__ == "__main__":
    unittest.main()
