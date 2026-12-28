"""Observe mixed SIP load and verify a fresh post-load NG drain."""

import argparse
from collections import Counter
from datetime import datetime
import json
from pathlib import Path
import time

from rtpengine_ng import request


def cgroup(name):
    return {key: int(value) for key, value in
            (line.split() for line in (Path("/sys/fs/cgroup") / name).read_text().splitlines())}


def memory_current():
    return int(Path("/sys/fs/cgroup/memory.current").read_text())


def probe_ng(read=request):
    try:
        result = read("list")
        return {"sessions": len(result["calls"]), "ng_list_capped": result["limit_reached"]}
    except (OSError, ValueError) as error:
        result = {"sessions": None, "ng_error": type(error).__name__}
        try:
            read("ping")
            result["ng_ping"] = "pong"
        except (OSError, ValueError) as ping_error:
            result["ng_ping"] = type(ping_error).__name__
        return result


def process_states(pids):
    states = {}
    for name, pid in pids.items():
        path = Path("/proc") / str(pid)
        try:
            status = (path / "status").read_text().splitlines()
            states[name] = {
                "status": [line for line in status if line.startswith(("State:", "Threads:"))],
                "wchan": (path / "wchan").read_text().strip(),
            }
        except OSError:
            states[name] = {"status": "unavailable"}
    return states


def traffic_duration(results):
    try:
        began = datetime.fromisoformat((results / "started-utc.txt").read_text().strip())
        ended = datetime.fromisoformat((results / "ended-utc.txt").read_text().strip())
    except (OSError, ValueError):
        return None
    if began.utcoffset() is None or ended.utcoffset() is None or ended < began:
        return None
    return (ended - began).total_seconds()


def complete_call_summary(calls, duration):
    """Check the four generator legs before accepting a clean drain."""
    if not isinstance(calls, dict):
        return False
    expected_calls = duration * 4
    for scenario in ("bridge", "transcode"):
        legs = calls.get(scenario)
        if not isinstance(legs, dict):
            return False
        for name in ("uac", "uas"):
            leg = legs.get(name)
            if not isinstance(leg, dict):
                return False
            completed = leg.get("completed")
            failed = leg.get("failed")
            retransmissions = leg.get("retransmissions")
            if (type(completed) is not int or completed != expected_calls
                    or type(failed) is not int or failed != 0
                    or type(retransmissions) is not int or retransmissions < 0):
                return False
    return True


def observe(duration, results, pids, *, probe=probe_ng, clock=time.monotonic, sleep=time.sleep,
            resources=cgroup, read_memory=memory_current, record=print):
    first = clock()
    drain_started = None
    peak_memory = peak_sessions = samples = consecutive = 0
    errors = Counter()
    code = None
    elapsed = None
    calls = None
    summary_error = None
    outcome = results / "run-exit-code.txt"
    while True:
        if code is None and outcome.is_file():
            code = int(outcome.read_text())
            drain_started = clock()
            elapsed = traffic_duration(results)
            if code == 0 and elapsed is not None:
                try:
                    summary = json.loads((results / "summary.json").read_text())
                except (OSError, ValueError):
                    summary_error = "generator_summary_unavailable"
                else:
                    if complete_call_summary(summary, duration):
                        calls = summary
                    else:
                        summary_error = "generator_summary_invalid"

        ng = probe()
        memory = read_memory()
        events = resources("memory.events")
        current = {"epoch": time.time(), "memory": memory, "memory_events": events,
                   "cpu": resources("cpu.stat"), **ng}
        sessions = ng["sessions"]
        if sessions is None:
            consecutive += 1
            errors[ng["ng_error"]] += 1
            current["processes"] = process_states(pids)
        else:
            consecutive = 0
            peak_sessions = max(peak_sessions, sessions)
        record(json.dumps(current), flush=True)
        peak_memory = max(peak_memory, memory)
        samples += 1

        reason = None
        if code is not None and code != 0:
            reason = "generator_failed"
        elif code == 0 and elapsed is None:
            reason = "generator_timing_unavailable"
        elif summary_error:
            reason = summary_error
        elif code == 0 and sessions == 0:
            reason = "drained" if elapsed >= duration and clock() - first >= duration else "short_run"
        elif code == 0 and clock() - drain_started >= 60:
            reason = "drain_timeout"
        elif code is None and consecutive >= 3:
            reason = "ng_unavailable"
        elif code is None and clock() - first >= duration + 120:
            reason = "generator_result_missing"
        if reason:
            return {"passed": reason == "drained" and events["oom"] == 0 and events["oom_kill"] == 0,
                    "reason": reason, "generator_exit_code": code, "traffic_seconds": elapsed,
                    "sessions_after": sessions if code is not None else None,
                    "peak_sessions_sampled": peak_sessions, "peak_memory_bytes_sampled": peak_memory,
                    "samples": samples, "ng_errors": dict(errors), "calls": calls}
        sleep(2 if code is not None else 30)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("duration", type=int, choices=(60, 259200))
    parser.add_argument("sip_pid", type=int)
    parser.add_argument("media_pid", type=int)
    args = parser.parse_args()
    result = observe(args.duration, Path("/generator-results"),
                     {"opensips": args.sip_pid, "rtpengine": args.media_pid})
    temporary = Path("soak-result.json.tmp")
    temporary.write_text(json.dumps(result, indent=2) + "\n")
    temporary.replace("soak-result.json")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
