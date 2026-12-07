#!/usr/bin/env python3
"""Verify Prometheus TSDB block retention in a loopback-only Linux namespace."""

import argparse
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
import signal
import subprocess
import time
from urllib.parse import urlencode


PORT = 19091
SERIES = "luminor_retention_probe"
ENV = {**os.environ, "GOMAXPROCS": "1", "GOMEMLIMIT": "64MiB"}


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def worker_request(path):
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=1)
    try:
        connection.request("GET", path)
        response = connection.getresponse()
        body = response.read(1 << 20)
        require(response.status == 200, f"{path} returned HTTP {response.status}")
        return body
    finally:
        connection.close()


def api(path):
    response = json.loads(worker_request("/api/v1/" + path))
    require(response["status"] == "success", f"Prometheus API failed for {path}")
    return response["data"]


def query(timestamp):
    result = api("query?" + urlencode({"query": SERIES, "time": timestamp}))
    require(result["resultType"] == "vector", "unexpected query response type")
    return [item["value"][1] for item in result["result"]]


def block_inventory(data):
    result = {}
    for metadata in data.glob("*/meta.json"):
        contents = json.loads(metadata.read_text())
        size = sum(item.stat().st_size for item in metadata.parent.rglob("*") if item.is_file())
        result[metadata.parent.name] = {"bytes": size, "max_time_ms": contents["maxTime"]}
    return result


@contextmanager
def instance(binary, case, data, label, retention_time, retention_bytes=0):
    config = case / "prometheus.yml"
    config.write_text("scrape_configs: []\n")
    args = [
        str(binary),
        f"--config.file={config}",
        f"--web.listen-address=127.0.0.1:{PORT}",
        f"--storage.tsdb.path={data}",
        f"--storage.tsdb.retention.time={retention_time}",
        f"--storage.tsdb.retention.size={retention_bytes}B",
    ]
    with (case / f"{label}.log").open("w") as log:
        process = subprocess.Popen(args, env=ENV, stdout=log, stderr=subprocess.STDOUT)
        try:
            until = time.monotonic() + 15
            while True:
                require(process.poll() is None, f"Prometheus exited during {label}")
                try:
                    worker_request("/-/ready")
                except (OSError, RuntimeError):
                    require(time.monotonic() < until, f"Prometheus startup timed out during {label}")
                    time.sleep(0.1)
                else:
                    break
            require(api("status/flags")["storage.tsdb.path"] == str(data), "unexpected Prometheus listener")
            yield
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=3)


def retention_counts():
    result = {}
    exposition = worker_request("/metrics").decode("utf-8")
    for reason in ("time", "size"):
        name = f"prometheus_tsdb_{reason}_retentions_total"
        sample = next(line for line in exposition.splitlines() if line.startswith(name + " "))
        result[reason] = int(sample.split()[1])
    return result


def verify_case(binary, promtool, case, oldest, latest, reason):
    case.mkdir()
    data = case / "data"
    data.mkdir()
    source = case / "fixture.openmetrics"
    source.write_text(f"# TYPE {SERIES} gauge\n{SERIES} 11 {oldest}\n{SERIES} 22 {latest}\n# EOF\n")
    with (case / "backfill.log").open("w") as log:
        subprocess.run([str(promtool), "tsdb", "create-blocks-from", "openmetrics", str(source), str(data)],
                       check=True, env=ENV, stdout=log, stderr=subprocess.STDOUT, timeout=20)

    before = block_inventory(data)
    require(len(before) == 2, "backfill did not create two blocks")
    older, newer = sorted(before, key=lambda block: before[block]["max_time_ms"])
    with instance(binary, case, data, "baseline", "90d"):
        require(query(oldest) == ["11"] and query(latest) == ["22"], "both samples must exist before retention")
        require(retention_counts() == {"time": 0, "size": 0}, "unexpected retention in the baseline")

    boundary = "24h" if reason == "time" else "90d"
    head_bytes = sum(item.stat().st_size for name in ("wal", "chunks_head")
                     for item in (data / name).rglob("*") if item.is_file())
    limit = head_bytes + before[newer]["bytes"] + before[older]["bytes"] // 2 if reason == "size" else 0
    with instance(binary, case, data, "retention", boundary, limit):
        until = time.monotonic() + 15
        while (data / older).exists():
            require(time.monotonic() < until, f"{reason} retention did not remove the older block")
            time.sleep(0.1)
        after = block_inventory(data)
        require(set(after) == {newer}, f"{reason} retention did not preserve the newer block")
        older_values, newer_values = query(oldest), query(latest)
        require(older_values == [] and newer_values == ["22"], "queryable samples did not follow block retention")
        counts = retention_counts()
        other = "size" if reason == "time" else "time"
        require(counts[reason] > 0 and counts[other] == 0, f"retention did not attribute deletion to {reason}")

    evidence = {"reason": reason, "time_limit": boundary, "size_limit_bytes": limit,
                "before": before, "after": after, "retention_counts": counts,
                "timestamps": {"older": oldest, "newer": latest},
                "query": {"older": older_values, "newer": newer_values}}
    (case / "result.json").write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n")
    print(f"PASS {reason}: two queryable blocks became one, the newer sample survived", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("prometheus", type=Path)
    parser.add_argument("promtool", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    interfaces = {row.rsplit(":", 1)[0].strip() for row in Path("/proc/net/dev").read_text().splitlines()[2:]}
    require(interfaces == {"lo"},
            "run this test in a network namespace with only loopback")
    os.umask(0o077)
    binary, promtool = args.prometheus.resolve(strict=True), args.promtool.resolve(strict=True)
    out = args.evidence.resolve()
    out.mkdir()
    with (out / "versions.txt").open("w") as versions:
        for command in (binary, promtool):
            subprocess.run([str(command), "--version"], check=True, env=ENV, timeout=10,
                           stdout=versions, stderr=subprocess.STDOUT)
    latest = int(time.time()) - 60
    oldest = latest - 48 * 3600
    for reason in ("time", "size"):
        verify_case(binary, promtool, out / reason, oldest, latest, reason)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, lambda _signum, _frame: signal.raise_signal(signal.SIGINT))
    main()
