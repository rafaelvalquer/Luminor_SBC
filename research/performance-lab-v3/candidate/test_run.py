import argparse
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from run import generator_arguments, preserve_scratch_on_error, validate


def configuration(**overrides):
    values = dict(
        caps=4, window=30, settle=2, calls=16, sbc_cpus=(16, 18, 20, 22), gen_cpus=(24, 26), capture_cpu=14,
        instances=None, mode="bridge", pollers=None, poller_size=None, poller_per_thread=False,
        batch_evidence=None, rc2_lib=None, g729_lib=None, sipp_lib_dir=None, shards=None,
        runtime=Path("/runtime"), sipp=Path("/usr/bin/sipp"), machine="lab", out=Path("/evidence"),
    )
    values.update(overrides)
    return argparse.Namespace(**values)


@patch("run.os.sched_getaffinity", return_value=set(range(32)))
class CandidateTests(unittest.TestCase):
    def test_reference_and_p4_have_distinct_worker_controls(self, _):
        control = configuration()
        validate(control)
        argv = generator_arguments(control)
        self.assertEqual(argv[argv.index("--rtpengine-threads") + 1], "4")
        self.assertNotIn("--rtpengine-p6-recv-batch", argv)

        p4 = configuration(instances=2)
        validate(p4)
        argv = generator_arguments(p4)
        self.assertEqual(argv[argv.index("--p4-instances") + 1], "2")
        self.assertNotIn("--rtpengine-threads", argv)
        with self.assertRaisesRegex(ValueError, "topologia P4"):
            validate(configuration(instances=2, pollers=4))

    def test_bad_input_is_refused_before_benchmark(self, _):
        with self.assertRaisesRegex(ValueError, "CPUs lógicas distintas"):
            validate(configuration(capture_cpu=16))
        with self.assertRaises(ValueError):
            validate(configuration(window=5))
        with tempfile.TemporaryDirectory() as temp:
            library = Path(temp) / "libbcg729.so.0"
            library.write_bytes(b"unexpected library")
            with self.assertRaisesRegex(ValueError, "variante RC.2"):
                validate(configuration(mode="luminor", rc2_lib=library, g729_lib=library))
            cadence = Path(temp) / "cadence.json"
            cadence.write_text("{}")
            with self.assertRaisesRegex(ValueError, "perfil exato"):
                validate(configuration(batch_evidence=cadence))


class ArtifactTests(unittest.TestCase):
    def test_scratch_stays_available_after_archive_error(self):
        with tempfile.TemporaryDirectory() as temp, patch("run.tempfile.mkdtemp", return_value=temp):
            with self.assertRaisesRegex(OSError, "archive"):
                with preserve_scratch_on_error() as scratch:
                    (scratch / "result.json").write_text("{}")
                    raise OSError("archive")
            self.assertTrue((Path(temp) / "result.json").exists())
