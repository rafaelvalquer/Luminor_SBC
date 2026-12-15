"""Verify a Routing Trace collector downgrade and return in the disposable CDR suite."""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from intelligence_http_fixture import issue_tokens, read_api


LAB = Path(__file__).resolve().parent
CURSOR = ".evi-journal-cursor"
COUNTS = """
SELECT (SELECT count(*) FROM luminor.cdr_event),
       (SELECT count(*) FROM luminor.commercial_session),
       (SELECT count(*) FROM luminor.call_routing_attempt),
       (SELECT count(*) FROM luminor.routing_admission)
"""


def drained(state, journal):
    cursor = state / CURSOR
    if not cursor.is_file():
        return False
    position = json.loads(cursor.read_text())
    info = journal.stat()
    return ((position["Device"], position["Inode"], position["Offset"]) ==
            (info.st_dev, info.st_ino, info.st_size) and not any(state.glob("*.cdr")))


def wait_for_projection(expected, state, journals):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        summary = subprocess.check_output(["/usr/lib/postgresql/17/bin/psql", "-XAtq", "-c", COUNTS],
                                          text=True, timeout=2)
        actual = tuple(map(int, summary.strip().split("|")))
        if actual == expected and all(drained(directory, path) for directory, path in zip(state, journals, strict=True)):
            return actual
        time.sleep(.25)
    raise AssertionError(f"projection did not reach {expected}, last counts: {actual}")


def systemctl(*arguments):
    return subprocess.check_output(["systemctl", *arguments], text=True, timeout=15).strip()


def admissions(token, params):
    code, report = read_api("/api/v1/call-intelligence/routing-admissions", token, params)
    assert code == 200 and not report["truncated"], (code, report)
    rows = {(item["boot"], item["transaction_digest"]): item for item in report["decisions"]}
    assert len(rows) == len(report["decisions"])
    return rows


def digest(contents):
    return hashlib.sha256(contents).hexdigest()


def retained_rows():
    partitions = {}
    for table in ("cdr_event", "commercial_session", "call_routing_attempt"):
        data = subprocess.check_output(["/usr/lib/postgresql/17/bin/psql", "-XAtq", "-c",
                                       f"SELECT to_jsonb(entry)::text FROM luminor.{table} AS entry"], text=True, timeout=2)
        partitions[table] = set(data.splitlines())
    return partitions


def replace_once(text, previous, replacement):
    assert text.count(previous) == 1, previous
    return text.replace(previous, replacement, 1)


def call(config, group, output, engine, scenario):
    subprocess.run(["timeout", "--kill-after=5s", "45s", "bash", str(LAB / "verify-opensips-cdr-source.sh"),
                    str(config), group, str(output), engine, scenario], check=True)


def main(work, out, unit, commercial, mixed, group, engine, unmatched):
    match = re.fullmatch(r"cdr-lab-([A-Za-z0-9]{8})-spool\.service", unit)
    assert match and work == Path(f"/var/lib/luminor-cdr-lab.{match[1]}")
    namespace = Path(f"/run/netns/cdr-lab-{match[1]}")
    assert systemctl("show", "-p", "NetworkNamespacePath", "--value", unit) == str(namespace)
    assert namespace.stat().st_ino == Path("/proc/self/ns/net").stat().st_ino
    assert namespace.stat().st_ino != Path("/proc/1/ns/net").stat().st_ino
    fragment = Path("/run/systemd/system", unit)
    assert systemctl("show", "-p", "FragmentPath", "--value", unit) == str(fragment)
    assert commercial == work / "evi-journal/events" and mixed == Path(str(commercial) + ".routing")
    cdr_state = Path("/var/lib", unit.removesuffix(".service"))
    route_state = Path(str(cdr_state) + "-routing")
    state = (cdr_state, route_state)
    results = out / "routing-rollback"
    results.mkdir(mode=0o700)
    token, _ = issue_tokens()
    now = datetime.now(timezone.utc)
    params = {"from": (now - timedelta(minutes=10)).isoformat(),
              "to": (now + timedelta(minutes=10)).isoformat(), "node": "fixture-node"}
    admission_count = 8 if unmatched else 6
    before = wait_for_projection((37, 7, 8, admission_count), state, (commercial, mixed))
    before_rows = retained_rows()
    commercial_prefix = commercial.read_bytes()
    retained = admissions(token, params)
    assert len(retained) == admission_count
    original = mixed.read_bytes()
    assert sum(row.startswith(b"a1|") for row in original.splitlines()) == 6
    assert sum(row.startswith(b"r1|") for row in original.splitlines()) == 8
    assert sum(row.startswith(b"a2|") for row in original.splitlines()) == (4 if unmatched else 0)
    legacy = mixed.with_name("events.trace-r1")
    legacy_config = work / "opensips-trace-r1.cfg"
    config = (work / "opensips-evi.cfg").read_text()
    legacy_config.write_text(replace_once(config, f'flatstore:{mixed}"', f'flatstore:{legacy}"'))
    assert "E_LUMINOR_ROUTING_ADMISSION" not in legacy_config.read_text()
    legacy_config.chmod(0o644)
    info = mixed.stat()
    with legacy.open("xb") as handle:
        os.fchown(handle.fileno(), info.st_uid, info.st_gid)
        os.fchmod(handle.fileno(), 0o640)
    current_binary = work / "luminor-cdr-spool"
    old_binary = work / "luminor-cdr-spool-trace-rollback"
    versioned_unit = fragment.read_text()
    compatible_unit = replace_once(versioned_unit, f"ExecStart={current_binary} ", f"ExecStart={old_binary} ")
    compatible_unit = replace_once(compatible_unit, f"--routing-journal {mixed} ", f"--routing-journal {legacy} ")
    original_cursor = work / "trace-mixed.cursor"
    systemctl("stop", unit)
    (route_state / CURSOR).rename(original_cursor)
    saved_cursor = original_cursor.read_bytes()
    fragment.write_text(compatible_unit)
    systemctl("daemon-reload")
    systemctl("start", unit)
    pid = systemctl("show", "-p", "MainPID", "--value", unit)
    assert Path(f"/proc/{pid}/exe").resolve() == old_binary
    call(legacy_config, group, results / "legacy-call", engine, "failover")
    legacy_counts = wait_for_projection((44, 8, 10, admission_count), state, (commercial, legacy))
    legacy_rows = retained_rows()
    assert all(rows <= legacy_rows[table] for table, rows in before_rows.items())
    old_records = legacy.read_bytes().splitlines()
    assert len(old_records) == 2 and all(row.startswith(b"r1|") for row in old_records)
    assert mixed.read_bytes() == original
    legacy_commercial = commercial.read_bytes()
    assert legacy_commercial.startswith(commercial_prefix)
    assert admissions(token, params) == retained
    assert original_cursor.read_bytes() == saved_cursor
    systemctl("stop", unit)
    (route_state / CURSOR).rename(results / "r1.cursor.json")
    original_cursor.rename(route_state / CURSOR)
    fragment.write_text(versioned_unit)
    systemctl("daemon-reload")
    systemctl("start", unit)
    pid = systemctl("show", "-p", "MainPID", "--value", unit)
    assert Path(f"/proc/{pid}/exe").resolve() == current_binary
    call(work / "opensips-admission-group.cfg", group, results / "current-call", engine, "routing-admission")
    after = wait_for_projection((54, 10, 12, admission_count + 2), state, (commercial, mixed))
    current_rows = retained_rows()
    assert all(rows <= current_rows[table] for table, rows in legacy_rows.items())
    assert commercial.read_bytes().startswith(legacy_commercial)
    updated = admissions(token, params)
    assert len(updated) == admission_count + 2 and all(updated[key] == value for key, value in retained.items())
    assert mixed.read_bytes().startswith(original)
    assert legacy.read_bytes().splitlines() == old_records
    after_unmatched = None
    if unmatched:
        current_prefix = mixed.read_bytes()
        call(work / "opensips-unmatched.cfg", group, results / "current-unmatched", engine, "routing-unmatched")
        after_unmatched = wait_for_projection((54, 10, 12, admission_count + 4), state, (commercial, mixed))
        resumed = admissions(token, params)
        assert len(resumed) == admission_count + 4 and all(resumed[key] == value for key, value in updated.items())
        journal = mixed.read_bytes()
        assert journal.startswith(current_prefix)
        appended = [row.split(b"|") for row in journal[len(current_prefix):].splitlines()]
        assert len(appended) == 4 and all(row[0] == b"a2" for row in appended)
        fresh = {key for key in resumed if key not in updated}
        assert {key[1] for key in fresh} == {row[3].decode("ascii") for row in appended}
        assert all(resumed[key]["cause"] == "no_matching_route" and resumed[key]["sip_code"] == 404 for key in fresh)
        assert retained_rows() == current_rows and legacy.read_bytes().splitlines() == old_records
    report = {"count_order": ["cdr_events", "commercial_sessions", "routing_attempts", "admission_decisions"],
              "before": before, "legacy": legacy_counts, "after": after,
              "prior_decisions_preserved": len(retained), "legacy_r1_records": len(old_records),
              "mixed_before_sha256": digest(original), "legacy_sha256": digest(legacy.read_bytes()),
              "mixed_cursor_sha256": digest(saved_cursor)}
    if after_unmatched is not None:
        report["after_unmatched"] = after_unmatched
    (out / "routing-rollback.json").write_text(json.dumps(report, indent=2) + "\n")
    print("PASS: previous collector imported r1, commercial CDR continued and the updated collector resumed "
          + ("a1 and a2" if unmatched else "a1"))


if __name__ == "__main__":
    work, out, unit, commercial, mixed, group, engine, unmatched = sys.argv[1:]
    main(Path(work), Path(out), unit, Path(commercial), Path(mixed), group, engine, unmatched == "1")
