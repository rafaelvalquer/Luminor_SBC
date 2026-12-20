import json
from datetime import datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import sys
import unittest
from unittest.mock import call, patch
from urllib.parse import parse_qs, urlsplit

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mixed_operational_queries import LOGOUT, OperationalQueries, browser_evidence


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

    def test_browser_legacy_proof_is_preserved_and_long_proof_is_required(self):
        legacy = {"calls_rendered": 32, "http_status": 200, "logout_status": 204, "samples": 5}
        with TemporaryDirectory() as directory:
            proof = Path(directory, "browser-result.json")
            proof.write_text(json.dumps(legacy))
            self.assertEqual(browser_evidence(proof), legacy)
            self.assertEqual(browser_evidence(proof, workload_seconds=300), legacy)
            with self.assertRaisesRegex(RuntimeError, "incomplete browser operational proof"):
                browser_evidence(proof, workload_seconds=1800)

    def test_long_browser_proof_requires_all_periodic_samples_in_order(self):
        elapsed = [250, 2050, 3850, 5650, 7450] + list(range(60_200, 1740_201, 60_000))
        valid = {"calls_rendered": 32, "http_status": 200, "logout_status": 204, "samples": 34,
                 "workload_seconds": 1800, "search_window_seconds": 2400, "sample_elapsed_ms": elapsed}
        with TemporaryDirectory() as directory:
            proof = Path(directory, "browser-result.json")
            proof.write_text(json.dumps(valid))
            self.assertEqual(browser_evidence(proof, workload_seconds=1800), valid)
            for modified in (
                {"samples": 33, "sample_elapsed_ms": elapsed[:-1]},
                {"sample_elapsed_ms": elapsed[:10] + [elapsed[9]] + elapsed[11:]},
                {"sample_elapsed_ms": elapsed[:-1] + [1720_000]},
                {"sample_elapsed_ms": elapsed[:-1] + [1756_000]},
                {"sample_elapsed_ms": [16_000, 17_000, 18_000, 19_000, 20_000] + elapsed[5:]},
                {"workload_seconds": 300},
                {"search_window_seconds": 1500},
            ):
                with self.subTest(modified=modified):
                    proof.write_text(json.dumps({**valid, **modified}))
                    with self.assertRaisesRegex(RuntimeError, "incomplete browser temporal coverage"):
                        browser_evidence(proof, workload_seconds=1800)

    def test_long_browser_proof_rounds_datetime_fields_to_whole_minutes(self):
        elapsed = [250, 2050, 3850, 5650, 7450] + list(range(60_200, 900_201, 60_000)) + [941_200]
        result = {"calls_rendered": 32, "http_status": 200, "logout_status": 204, "samples": len(elapsed),
                  "workload_seconds": 1001, "search_window_seconds": 1620, "sample_elapsed_ms": elapsed}
        with TemporaryDirectory() as directory:
            proof = Path(directory, "browser-result.json")
            proof.write_text(json.dumps(result))
            self.assertEqual(browser_evidence(proof, workload_seconds=1001), result)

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
