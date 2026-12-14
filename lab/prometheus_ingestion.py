"""Exercise Luminor scrape jobs in the systemd suite's private network."""

from contextlib import contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from urllib.parse import urlencode


PORT = 19090
JOBS = {"luminor-media": ("media", "metrics-token"), "luminor-linux": ("system", "system-metrics-token")}
SIP_JOB = "luminor-sip"
COLLECTION_JOB = "luminor-collection"
COLLECTION_ATTEMPTS = "luminor_sbc_collection_attempts_total"
COLLECTION_FAILURES = "luminor_sbc_collection_failures_total"
SIP_TRANSACTIONS = "luminor_sbc_sip_tm_transactions_2xx_total"
SIP_REQUESTS = "luminor_sbc_sip_core_requests_received_total"
SESSIONS = "luminor_sbc_rtpengine_sessions"
PACKETS = "luminor_sbc_rtpengine_relayed_packets_total"
MEMORY = "luminor_sbc_linux_memory_total_bytes"
LO_RX = 'luminor_sbc_linux_network_bytes_total{interface="lo",direction="receive"}'


def prom_query(expression):
    connection = HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        connection.request("GET", "/api/v1/query?" + urlencode({"query": expression}))
        response = connection.getresponse()
        if response.status == 503:
            raise ConnectionError("Prometheus query API is not ready")
        payload = json.loads(response.read(128 * 1024))
        if response.status != 200 or payload["status"] != "success":
            raise RuntimeError(f"Prometheus query failed with HTTP {response.status}")
        return payload["data"]["result"]
    finally:
        connection.close()


def wait_for_query(process, expression, condition):
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"Prometheus exited with status {process.returncode}")
        try:
            result = prom_query(expression)
            if condition(result):
                return result
        except OSError:
            pass
        time.sleep(.25)
    raise RuntimeError(f"Prometheus samples did not satisfy {expression}")


@contextmanager
def prometheus(binary, config, data, log):
    with log.open("w") as output:
        process = subprocess.Popen([
            str(binary), f"--config.file={config}", f"--storage.tsdb.path={data}",
            f"--web.listen-address=127.0.0.1:{PORT}", "--storage.tsdb.retention.time=7d",
            "--storage.tsdb.retention.size=256MB", "--query.max-concurrency=2",
        ], env={**os.environ, "GOMAXPROCS": "1", "GOMEMLIMIT": "64MiB"}, stdout=output, stderr=subprocess.STDOUT)
        try:
            yield process
            if process.poll() is not None:
                raise RuntimeError(f"Prometheus exited unexpectedly with status {process.returncode}")
        finally:
            if process.poll() is None:
                failed = sys.exc_info()[0] is not None
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=5)
                    if not failed:
                        raise
                if process.returncode != 0 and not failed:
                    raise RuntimeError(f"Prometheus shutdown returned {process.returncode}")


def single_sample(series, job):
    sample, = series
    assert sample["metric"]["job"] == job, sample
    return sample


def call_completed(series):
    if len(series) != 1:
        return False
    values = [value for _, value in series[0]["values"]]
    return bool(values and values[0] == values[-1] == "0" and "1" in values)


def observe_sip_collection(process, available, after=None):
    expression = (f'up or {COLLECTION_ATTEMPTS}{{source="sip"}} '
                  f'or on (__name__, job, instance, source) {COLLECTION_FAILURES}{{source="sip"}}')

    def decode(rows):
        jobs = {row["metric"]["job"]: int(row["value"][1]) for row in rows
                if row["metric"]["__name__"] == "up"}
        counters = {row["metric"]["__name__"]: int(row["value"][1]) for row in rows
                    if row["metric"]["job"] == COLLECTION_JOB and row["metric"].get("source") == "sip"}
        return jobs, counters

    def ready(rows):
        jobs, counters = decode(rows)
        if jobs != {"luminor-media": 1, "luminor-linux": 1, COLLECTION_JOB: 1, SIP_JOB: int(available)}:
            return False
        if counters.keys() != {COLLECTION_ATTEMPTS, COLLECTION_FAILURES}:
            return False
        if after is None:
            return True
        return (counters[COLLECTION_ATTEMPTS] > after["attempts"]
                and counters[COLLECTION_FAILURES] == after["failures"] + int(not available))

    rows = wait_for_query(process, expression, ready)
    jobs, counters = decode(rows)
    return {"up": jobs, "attempts": counters[COLLECTION_ATTEMPTS], "failures": counters[COLLECTION_FAILURES],
            "samples": rows}


@contextmanager
def verify_prometheus_ingestion(binaries, work, out, *, sip=False, sip_intake=False, collection=False,
                                sip_recovery=None):
    jobs = dict(JOBS)
    sip_counters = ()
    if sip:
        jobs[SIP_JOB] = ("sip", "sip-metrics-token")
        sip_counters = (SIP_TRANSACTIONS, SIP_REQUESTS) if sip_intake else (SIP_TRANSACTIONS,)
    collection_queries = []
    if collection:
        jobs[COLLECTION_JOB] = ("system/collection", "collection-metrics-token")
        sources = ("media", "linux", "sip") if sip else ("media", "linux")
        collection_queries = [
            f'{metric}{{source="{source}"}}'
            for source in sources
            for metric in (COLLECTION_ATTEMPTS, COLLECTION_FAILURES)
        ]
    config = work / "prometheus.json"
    data = work / "prometheus-tsdb"
    config.write_text(json.dumps({"global": {"scrape_interval": "2s", "scrape_timeout": "1s"}, "scrape_configs": [
        {"job_name": name, "metrics_path": f"/api/v1/{scope}/metrics", "follow_redirects": False,
         "authorization": {"type": "Bearer", "credentials_file": str(work / filename)},
         "static_configs": [{"targets": ["127.0.0.1:8080"]}]}
        for name, (scope, filename) in jobs.items()
    ]}))
    subprocess.run([str(binaries / "promtool"), "check", "config", str(config)], check=True, timeout=10)
    with prometheus(binaries / "prometheus", config, data, out / "prometheus-ingestion.log") as process:
        up = wait_for_query(process, "up",
                            lambda series: {row["metric"]["job"] for row in series if row["value"][1] == "1"} == jobs.keys())
        idle = single_sample(wait_for_query(process, SESSIONS, lambda rows: bool(rows)), "luminor-media")
        assert idle["value"][1] == "0", idle
        packets_before = single_sample(prom_query(PACKETS), "luminor-media")
        memory = single_sample(prom_query(MEMORY), "luminor-linux")
        rx_before = single_sample(prom_query(LO_RX), "luminor-linux")
        sip_before = {metric: single_sample(prom_query(metric), SIP_JOB) for metric in sip_counters}
        collection_before = {query: single_sample(prom_query(query), COLLECTION_JOB)
                             for query in collection_queries}
        assert float(memory["value"][1]) > 0, memory
        yield
        sessions = wait_for_query(process, SESSIONS + "[2m]", call_completed)
        single_sample(sessions, "luminor-media")
        packets_after = single_sample(prom_query(PACKETS), "luminor-media")
        rx_after = single_sample(prom_query(LO_RX), "luminor-linux")
        packet_delta = float(packets_after["value"][1]) - float(packets_before["value"][1])
        byte_delta = float(rx_after["value"][1]) - float(rx_before["value"][1])
        assert packet_delta > 0, packets_after
        assert byte_delta > 0, rx_after
        sip_after = {}
        for metric, sample in sip_before.items():
            previous = float(sample["value"][1])
            rows = wait_for_query(process, metric + "[2m]",
                                  lambda rows: len(rows) == 1 and float(rows[0]["values"][-1][1]) > previous)
            sip_after[metric] = single_sample(rows, SIP_JOB)

        collection_after = {}
        for query, sample in collection_before.items():
            def advanced(rows):
                return (len(rows) == 1
                        and rows[0]["values"][-1][0] > sample["value"][0]
                        and float(rows[0]["values"][-1][1]) >= float(sample["value"][1]))

            rows = wait_for_query(process, query + "[2m]", advanced)
            collection_after[query] = single_sample(rows, COLLECTION_JOB)
        for source in {sample["metric"]["source"] for sample in collection_before.values()}:
            label = f'{{source="{source}"}}'
            attempts = collection_after[COLLECTION_ATTEMPTS + label]["values"][-1][1]
            failures = collection_after[COLLECTION_FAILURES + label]["values"][-1][1]
            assert 0 <= int(failures) <= int(attempts), (source, attempts, failures)
        if collection:
            media_query = f'{COLLECTION_ATTEMPTS}{{source="media"}}'
            assert (int(collection_after[media_query]["values"][-1][1])
                    > int(collection_before[media_query]["value"][1]))

        if sip_recovery is not None:
            def observe(available, after=None):
                return observe_sip_collection(process, available, after)

            sip_recovery(observe)

    assert any((data / "wal").iterdir()), "Prometheus did not write a WAL"
    assert not list(data.glob("*/meta.json")), "Prometheus compacted the samples before the WAL check"
    config.write_text('{"scrape_configs": []}\n')
    with prometheus(binaries / "prometheus", config, data, out / "prometheus-restart.log") as process:
        restored = wait_for_query(process, SESSIONS + "[2m]", call_completed)
        assert restored[0]["metric"] == sessions[0]["metric"], restored
        assert restored[0]["values"][:len(sessions[0]["values"])] == sessions[0]["values"], restored
        recovered_memory = single_sample(prom_query(MEMORY), "luminor-linux")
        assert recovered_memory["value"][1] == memory["value"][1], recovered_memory
        sip_restored = {metric: single_sample(prom_query(metric + "[2m]"), SIP_JOB) for metric in sip_after}
        for metric, sample in sip_after.items():
            recovered = sip_restored[metric]
            assert recovered["metric"] == sample["metric"], recovered
            assert recovered["values"][:len(sample["values"])] == sample["values"], recovered
        collection_restored = {query: single_sample(prom_query(query + "[2m]"), COLLECTION_JOB)
                               for query in collection_after}
        for query, sample in collection_after.items():
            assert collection_restored[query]["metric"] == sample["metric"], collection_restored[query]
            assert collection_restored[query]["values"][:len(sample["values"])] == sample["values"]
    (out / "prometheus-ingestion.json").write_text(json.dumps({
        "up": up, "sessions": sessions, "restored_sessions": restored, "memory": memory,
        "packet_delta": int(packet_delta), "loopback_receive_byte_delta": int(byte_delta),
        "sip_before": sip_before, "sip_after": sip_after, "sip_restored": sip_restored,
        "collection_before": collection_before, "collection_after": collection_after,
        "collection_restored": collection_restored,
    }, indent=2) + "\n")
    print(f"PASS: Prometheus scraped {', '.join(jobs)}, persisted call samples and recovered the WAL without scrapes", flush=True)
