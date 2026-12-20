from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixed_operational_queries import LOGOUT, OperationalQueries


class OperationalQueriesTest(unittest.TestCase):
    def test_read_proven_only_after_actual_activity_and_logout(self):
        operations = OperationalQueries(Path("/binaries"), Path("/state"))
        operations.token = "fixture"
        with (patch.object(operations, "read_calls", side_effect=(7, 17)),
              patch.object(operations, "read_sessions", side_effect=(4, 0)),
              patch.object(operations, "request") as verify):
            operations.sample()
            result = operations.finish()
        self.assertEqual(result["active_samples"], [{"calls_api": 7, "sessions_cli": 4}])
        self.assertEqual(result["after"], {"calls_api": 17, "sessions_cli": 0})
        self.assertEqual(verify.call_args_list,
                         [call("POST", LOGOUT, 204, authenticate=True),
                          call("GET", operations.path, 401, authenticate=True)])
        self.assertIsNone(operations.token)

    def test_query_case_with_no_active_cli_or_residual_session_is_invalid(self):
        operations = OperationalQueries(Path("/binaries"), Path("/state"))
        for starting, final in ((0, 0), (4, 2)):
            with (self.subTest(starting=starting, final=final),
                  patch.object(operations, "read_calls", side_effect=(7, 17)),
                  patch.object(operations, "read_sessions", side_effect=(starting, final))):
                operations.samples.clear()
                operations.sample()
                with self.assertRaisesRegex(RuntimeError, "live sessions and drain"):
                    operations.finish()


if __name__ == "__main__":
    unittest.main()
