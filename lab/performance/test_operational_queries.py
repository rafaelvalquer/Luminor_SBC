import json
from datetime import datetime, timedelta
from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixed_operational_queries import LOGOUT, OperationalQueries


def sessions(count, *, limit=64):
    return {"sessions_cli": count, "sessions_cli_limit": limit, "sessions_cli_limit_reached": count == limit}


class OperationalQueriesTest(unittest.TestCase):
    def test_call_search_window_covers_the_complete_workload(self):
        for workload, expected in ((300, timedelta(minutes=25)), (1800, timedelta(minutes=40))):
            with self.subTest(workload=workload):
                operations = OperationalQueries(Path("/binaries"), Path("/state"), workload_seconds=workload)
                intervals = parse_qs(urlsplit(operations.path).query)
                start = datetime.fromisoformat(intervals["from"][0])
                end = datetime.fromisoformat(intervals["to"][0])
                self.assertEqual(end - start, expected)

    def test_read_proven_only_after_actual_activity_and_logout(self):
        operations = OperationalQueries(Path("/binaries"), Path("/state"))
        operations.token = "fixture"
        with (patch.object(operations, "read_calls", side_effect=(7, 17)),
              patch.object(operations, "read_sessions", side_effect=(sessions(64), sessions(0))),
              patch.object(operations, "request") as verify):
            operations.sample()
            result = operations.finish()
        self.assertEqual(result["active_samples"], [{"calls_api": 7, **sessions(64)}])
        self.assertEqual(result["after"], {"calls_api": 17, **sessions(0)})
        self.assertEqual(verify.call_args_list,
                         [call("POST", LOGOUT, 204, authenticate=True),
                          call("GET", operations.path, 401, authenticate=True)])
        self.assertIsNone(operations.token)

    def test_cli_listing_can_reach_the_reported_bound(self):
        operations = OperationalQueries(Path("/binaries"), Path("/state"))
        for count, limit, reached, valid in ((2, 2, True, True), (1, 2, False, True),
                                             (2, 2, False, False), (3, 2, True, False)):
            page = {"calls": [str(index) for index in range(count)], "limit": limit, "limit_reached": reached}
            with (self.subTest(count=count, limit=limit, reached=reached),
                  patch("mixed_operational_queries.subprocess.check_output", return_value=json.dumps(page))):
                if valid:
                    self.assertEqual(operations.read_sessions(), sessions(count, limit=limit))
                else:
                    with self.assertRaisesRegex(RuntimeError, "inconsistent media listing"):
                        operations.read_sessions()

    def test_query_case_with_no_active_cli_or_residual_session_is_invalid(self):
        operations = OperationalQueries(Path("/binaries"), Path("/state"))
        for starting, final in ((0, 0), (4, 2)):
            with (self.subTest(starting=starting, final=final),
                  patch.object(operations, "read_calls", side_effect=(7, 17)),
                  patch.object(operations, "read_sessions", side_effect=(sessions(starting), sessions(final)))):
                operations.samples.clear()
                operations.sample()
                with self.assertRaisesRegex(RuntimeError, "live sessions and drain"):
                    operations.finish()


if __name__ == "__main__":
    unittest.main()
