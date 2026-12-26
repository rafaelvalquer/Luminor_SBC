#!/usr/bin/env bash
set -euo pipefail

here=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
build=$(mktemp -d)
trap 'rm -f -- "$build/"{observer.so,probe,summary.tsv,wrong.tsv,keep.tsv,link.tsv}; rmdir -- "$build"' EXIT
cc="${CC:-cc}"
"$cc" -std=c11 -O2 -Wall -Wextra -Werror -Wpedantic -shared -fPIC -pthread \
    "$here/epoll_observer.c" -ldl -o "$build/observer.so"
"$cc" -std=c11 -O2 -Wall -Wextra -Werror -Wpedantic -pthread \
    "$here/test_epoll_observer.c" -o "$build/probe"
probe=$(realpath "$build/probe")
"$probe"
env LD_PRELOAD="$build/observer.so" LUMINOR_EPOLL_OBSERVER_EXE=/bin/false \
    LUMINOR_EPOLL_OBSERVER_OUTPUT="$build/wrong.tsv" "$probe"
test ! -e "$build/wrong.tsv"

run_observed() {
    env LD_PRELOAD="$build/observer.so" LUMINOR_EPOLL_OBSERVER_EXE="$probe" \
        LUMINOR_EPOLL_OBSERVER_OUTPUT="$1" "$probe"
}

run_observed "$build/summary.tsv"
printf 'preserve\n' > "$build/keep.tsv"
run_observed "$build/keep.tsv"
test "$(cat "$build/keep.tsv")" = preserve
ln -s -- "$build/keep.tsv" "$build/link.tsv"
run_observed "$build/link.tsv"
test -L "$build/link.tsv"
test "$(cat "$build/keep.tsv")" = preserve

python3 -I -B - "$build/summary.tsv" <<'PY'
import csv
import stat
import sys
from pathlib import Path

path = Path(sys.argv[1])
assert stat.S_IMODE(path.stat().st_mode) == 0o600
lines = path.read_text().splitlines()
assert lines[0].startswith("schema\tepoll-wait-summary-v1\tpid\t")
assert lines[-1] == "end\treported\t4\tomitted\t1\tdropped\t0"
rows = list(csv.DictReader(lines[1:-1], delimiter="\t"))
keys = ("calls", "ready", "empty", "errors", "eintr", "events", "peak_events", "full",
        "requested_total", "min_request", "max_request", "invalid_size")
expected = {
    "p1-ep-main": (2, 0, 1, 1, 1, 0, 0, 0, 2, 1, 1, 0),
    "p1-ep-a": (5, 2, 1, 2, 0, 3, 2, 1, 10, 2, 4, 1),
    "p1-ep-b": (4, 1, 1, 2, 0, 3, 3, 0, 12, 4, 4, 1),
    "p1-ep-cancel": (1, 0, 1, 0, 0, 0, 0, 0, 1, 1, 1, 0),
}
assert len({row["tid"] for row in rows}) == len(rows) == len(expected)
assert {row["name"]: tuple(int(row[key]) for key in keys) for row in rows} == expected
for row in rows:
    req = list(map(int, row["requested_bins"].split(",")))
    ret = list(map(int, row["returned_bins"].split(",")))
    assert len(req) == len(ret) == 9
    assert sum(req) + int(row["invalid_size"]) == int(row["calls"])
    assert sum(ret) == int(row["ready"])
    assert int(row["timed"]) == int(row["calls"]) and int(row["untimed"]) == 0
    assert 0 < int(row["peak_wait_ns"]) <= int(row["wait_ns"])
by_name = {row["name"]: row for row in rows}
assert by_name["p1-ep-a"]["requested_bins"] == "0,3,1,0,0,0,0,0,0"
assert by_name["p1-ep-a"]["returned_bins"] == "1,1,0,0,0,0,0,0,0"
assert by_name["p1-ep-b"]["returned_bins"] == "0,0,1,0,0,0,0,0,0"
assert int(by_name["p1-ep-main"]["peak_wait_ns"]) > 1_000_000
print("PASS epoll_wait: retorno, errno, threads, lotes, tempo e relatório")
PY
