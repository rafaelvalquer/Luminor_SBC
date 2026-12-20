"""Run observable engines in real, separately named units inside the native lab slice."""

from contextlib import contextmanager, suppress
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
import time


from mixed_workload_budget import EXTENDED_ANALYSIS_S, MAX_DURATION_S


UNITS = ("luminor-sbc-signaling.service", "luminor-sbc-media.service")
REASONS = ("sip_metrics_ok", "ng_pong")
SYSTEMCTL = "/usr/bin/systemctl"
PROPERTY = "--property=LoadState,ActiveState,SubState,MainPID,InvocationID,StatusText"
HEALTH_PATH = "/api/v1/system/health/history"
PREFIX = re.compile(r"luminor_p8_[A-Za-z0-9]{8}_[1-6]")
# Long windows can use the browser allowance and extended post-run analysis.
MAX_RUNTIME_S = MAX_DURATION_S + 45 + 105 + EXTENDED_ANALYSIS_S


def process_cgroup(pid):
    for line in Path(f"/proc/{pid}/cgroup").read_text().splitlines():
        if line.startswith("0::/"):
            return line[3:]
    raise RuntimeError("Health benchmark needs unified cgroups")


def unit_properties(name):
    result = subprocess.check_output([SYSTEMCTL, "show", "--no-pager", PROPERTY, "--", name], text=True, timeout=5)
    return dict(line.split("=", 1) for line in result.splitlines() if "=" in line)


def observation_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def verified_health(snapshot, units):
    if snapshot["stale"] or not snapshot["storage_available"]:
        raise RuntimeError("Health history is stale or could not be persisted")
    ops = snapshot.get("operations")
    if not ops or ops["node"] != "fixture-node" or not ops["storage_available"]:
        raise RuntimeError("Health Intelligence could not persist operations for the fixture node")
    expected = {unit: (reason, units[name]["InvocationID"])
                for unit, reason, name in zip(UNITS, REASONS, ("sip", "media"), strict=True)}
    observed = {item["unit"]: (item["reason"], item["invocation_id"]) for item in snapshot["components"]
                if item["process"] == "running" and item["functional"] == "healthy"}
    if len(snapshot["components"]) != 2 or observed != expected:
        raise RuntimeError("Health history does not describe the two healthy lab units")
    coverage = [item for item in ops["availability"] if item["unit"] in UNITS]
    if len(coverage) != 2 or {item["unit"] for item in coverage} != set(UNITS):
        raise RuntimeError("Health history coverage is missing an engine")
    return {"observed_at": snapshot["observed_at"], "components": snapshot["components"],
            "node": ops["node"], "availability": coverage, "history_events": len(snapshot["history"])}


class HealthUnits:
    def __init__(self, name, runtime_s):
        if not PREFIX.fullmatch(name) or not 100 <= runtime_s <= MAX_RUNTIME_S:
            raise ValueError("unexpected Health benchmark unit prefix")
        self.name = name
        self.runtime_s = runtime_s
        self.slice = name + ".slice"
        self.parent = name + "_bench.service"
        self.netns = Path(f"/proc/{os.getpid()}/ns/net")
        self.identities = {}
        actual = process_cgroup(os.getpid())
        if actual != f"/{self.slice}/{self.parent}" or self.netns.stat().st_ino == Path("/proc/1/ns/net").stat().st_ino:
            raise RuntimeError("Health verifier must be in its declared slice and private network namespace")
        self.cgroup = Path("/sys/fs/cgroup") / self.slice

    def unit(self, suffix):
        return f"{self.name}_{suffix}.service"

    @contextmanager
    def service(self, suffix, command, log, executable, options=()):
        name = self.unit(suffix)
        args = ["systemd-run", "--quiet", "--pipe", "--wait", "--collect", "--unit", name,
                "--slice", self.slice, "--property=Type=exec", "--property=AllowedCPUs=0,1",
                "--property=TimeoutStopSec=10s", f"--property=RuntimeMaxSec={self.runtime_s}s",
                f"--property=NetworkNamespacePath={self.netns}", f"--property=PartOf={self.parent}",
                f"--setenv=LD_LIBRARY_PATH={os.environ.get('LD_LIBRARY_PATH', '')}", *options, "--", *command]
        expected = Path(executable).resolve(strict=True)
        with log.open("xb") as out:
            process = subprocess.Popen(args, stdout=out, stderr=subprocess.STDOUT)
        try:
            deadline = time.monotonic() + 8
            while process.poll() is None and time.monotonic() < deadline:
                properties = unit_properties(name)
                pid = int(properties.get("MainPID", "0"))
                try:
                    running = pid > 0 and Path(f"/proc/{pid}/exe").resolve(strict=True) == expected
                except FileNotFoundError:
                    running = False
                if running:
                    if (Path(f"/proc/{pid}/ns/net").stat().st_ino != self.netns.stat().st_ino
                            or process_cgroup(pid) != f"/{self.slice}/{name}"
                            or not re.fullmatch(r"[a-f0-9]{32}", properties.get("InvocationID", ""))):
                        raise RuntimeError("engine PID, namespace or slice does not match the Health fixture")
                    self.identities[suffix] = {"unit": name, "pid": pid, "executable": expected.name,
                                              "InvocationID": properties["InvocationID"]}
                    yield process
                    return
                time.sleep(.1)
            raise RuntimeError(f"Health fixture unit {suffix} did not start")
        finally:
            try:
                stopped = subprocess.run([SYSTEMCTL, "stop", "--", name], timeout=15,
                                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                if stopped.returncode != 0:
                    properties = unit_properties(name)
                    if (properties.get("ActiveState") not in {"inactive", "failed"}
                            or properties.get("MainPID", "0") != "0"):
                        raise RuntimeError(f"could not stop owned Health unit {name}")
            finally:
                try:
                    process.wait(timeout=12)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait(timeout=4)
                    raise

    @contextmanager
    def agent(self, directory, binary):
        import pwd

        target = directory / "health-agent"
        target.mkdir(mode=0o711)
        target.chmod(0o711)
        executable = target / "node-agent"
        manager = target / "systemctl-real"
        adapter = target / "systemctl-lab"
        runtime = target / "runtime"
        state = target / "state"
        account = pwd.getpwnam("nobody")
        for folder in (runtime, state):
            folder.mkdir(mode=0o700)
            os.chown(folder, account.pw_uid, account.pw_gid)
        shutil.copyfile(binary.resolve(strict=True), executable)
        shutil.copyfile(SYSTEMCTL, manager)
        adapter.write_text(
            '#!/bin/bash\n[[ $# == 5 && $1 == show && $2 == --no-pager && $3 == ' + shlex.quote(PROPERTY) +
            ' && $4 == -- ]] || exit 2\ncase "$5" in\n'
            + UNITS[0] + ') target=' + shlex.quote(self.unit("sip")) + ' ;;\n'
            + UNITS[1] + ') target=' + shlex.quote(self.unit("media")) + ' ;;\n'
            + '*) exit 2 ;;\nesac\nexec ' + shlex.quote(str(manager)) + ' "$1" "$2" "$3" "$4" "$target"\n',
            encoding="utf8")
        for path in (executable, manager, adapter):
            path.chmod(0o755)
        endpoint = runtime / "node.sock"
        options = ["--property=User=nobody", "--property=Group=nogroup", "--property=NoNewPrivileges=yes",
                   f"--property=BindReadOnlyPaths={adapter}:{SYSTEMCTL}",
                   f"--setenv=LUMINOR_SBC_HEALTH_STATE_DIR={state}", "--setenv=LUMINOR_SBC_SIP_METRICS=1",
                   "--setenv=LUMINOR_SBC_HEALTH_NODE=fixture-node"]
        with self.service("agent", [str(executable), "--socket", str(endpoint)],
                          directory / "health-agent.log", executable, options) as process:
            deadline = time.monotonic() + 15
            while process.poll() is None and time.monotonic() < deadline:
                probe = subprocess.run(["curl", "-fsS", "--max-time", "2", "--unix-socket", str(endpoint),
                                        "http://localhost/v1/health/history"], capture_output=True, timeout=3)
                if probe.returncode == 0:
                    snapshot = json.loads(probe.stdout)
                    if not snapshot["stale"] and snapshot["storage_available"]:
                        yield process, endpoint, verified_health(snapshot, self.identities)
                        return
                time.sleep(.15)
        raise RuntimeError("private Node Agent did not provide persisted Health history")

    def active_sample(self, queries, baseline, observed_since, active_probe_at):
        snapshot = queries.request("GET", HEALTH_PATH, 200, authenticate=True)
        sample = verified_health(snapshot, self.identities)
        at = observation_time(sample["observed_at"])
        if at <= observation_time(baseline["observed_at"]) or at < observed_since:
            return None
        if at > active_probe_at:
            return None
        if not all(item["available_ms"] > 0 and observation_time(item["through"]) > observation_time(item["from"]) for item in sample["availability"]):
            raise RuntimeError("Health Intelligence did not record healthy coverage under load")
        return sample
