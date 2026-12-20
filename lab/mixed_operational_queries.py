"""Read-only management and CLI queries during the private native benchmark."""

from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
import errno
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import signal
import stat
import time
import subprocess
import time
from urllib.parse import urlencode


DB_ROLE = "luminor_bench_api"
ACCESS_SQL = """
GRANT USAGE ON SCHEMA luminor TO luminor_bench_api;
GRANT SELECT ON luminor.users, luminor.roles, luminor.role_permissions,
    luminor.sessions, luminor.user_totp, luminor.cdr_milestone TO luminor_bench_api;
GRANT INSERT ON luminor.sessions, luminor.audit_events TO luminor_bench_api;
GRANT UPDATE (revoked_at) ON luminor.sessions TO luminor_bench_api;
GRANT UPDATE (last_step) ON luminor.user_totp TO luminor_bench_api;
"""
LOGIN = "/api/v1/auth/login"
LOGOUT = "/api/v1/auth/logout"


class OperationalQueries:
    def __init__(self, binaries, directory, *, workload_seconds=0):
        self.binaries = binaries
        self.directory = directory
        now = datetime.now(timezone.utc)
        forward_seconds = max(20 * 60, workload_seconds + 5 * 60)
        interval = {"from": (now - timedelta(minutes=5)).isoformat(timespec="seconds"),
                    "to": (now + timedelta(seconds=forward_seconds)).isoformat(timespec="seconds"),
                    "node": "fixture-node"}
        self.path = "/api/v1/call-intelligence/calls?" + urlencode(interval)
        self.token = None
        self.samples = []
        self.console = None

    def verify_console(self, web_root):
        result = {}
        index = (web_root / "index.html").read_bytes()
        entry, = re.findall(rb'\bsrc="(/assets/[A-Za-z0-9_-]+\.js)"', index)
        assets = (("/", index, ("text/html",)),
                  (entry.decode("ascii"), (web_root / entry.decode("ascii").lstrip("/")).read_bytes(),
                   ("application/javascript", "text/javascript")))
        for path, expected, types in assets:
            connection = http.client.HTTPConnection("127.0.0.1", 8080, timeout=3)
            try:
                connection.request("GET", path)
                response = connection.getresponse()
                actual = response.read(len(expected) + 1)
                if (response.status != 200 or not response.getheader("Content-Type", "").startswith(types)
                        or actual != expected):
                    raise RuntimeError("management API did not serve the pinned console asset")
                result[path] = {"status": 200, "sha256": sha256(actual).hexdigest(), "bytes": len(actual)}
            finally:
                connection.close()
        self.console = result

    def request(self, method, path, status, body=None, authenticate=False):
        headers = {"Content-Type": "application/json"} if body is not None else {}
        if authenticate:
            headers["Authorization"] = f"Bearer {self.token}"
        connection = http.client.HTTPConnection("127.0.0.1", 8080, timeout=3)
        try:
            connection.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
            response = connection.getresponse()
            value = response.read(1024**2 + 1)
            if response.status != status or len(value) > 1024**2:
                raise RuntimeError(f"unexpected private management API status {response.status}")
            return json.loads(value) if value else None
        finally:
            connection.close()

    def authenticate(self, process, password):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline and process.poll() is None:
            try:
                self.request("GET", self.path, 401)
                break
            except ConnectionRefusedError:
                time.sleep(.1)
        else:
            raise RuntimeError("management API did not become ready")
        sockets = subprocess.check_output(["ss", "-Hltn", "sport", "=", ":8080"], text=True, timeout=4)
        if [line.split()[3] for line in sockets.splitlines()] != ["127.0.0.1:8080"]:
            raise RuntimeError("management API is not bound exclusively to loopback")
        session = self.request("POST", LOGIN, 200, {"username": "lab-admin", "password": password})
        self.token = session.get("access_token")
        if not isinstance(self.token, str) or not self.token:
            raise RuntimeError("management API did not issue a session")

    def read_calls(self):
        result = self.request("GET", self.path, 200, authenticate=True)
        if not isinstance(result.get("calls"), list):
            raise RuntimeError("management API did not return a call page")
        return len(result["calls"])

    def read_sessions(self):
        response = subprocess.check_output([str(self.binaries / "luminorctl"), "--json", "media", "sessions"],
                                           stderr=subprocess.DEVNULL, timeout=8)
        page = json.loads(response)
        calls, limit, reached = page["calls"], page["limit"], page["limit_reached"]
        if (not isinstance(calls, list) or any(not isinstance(item, str) or not item for item in calls)
                or len(set(calls)) != len(calls) or type(limit) is not int or limit <= 0
                or len(calls) > limit or type(reached) is not bool or reached != (len(calls) == limit)):
            raise RuntimeError("private CLI returned inconsistent media listing metadata")
        return {"sessions_cli": len(calls), "sessions_cli_limit": limit, "sessions_cli_limit_reached": reached}

    def sample(self):
        self.samples.append({"calls_api": self.read_calls(), **self.read_sessions()})

    def finish(self, browser_result=None):
        final = {"calls_api": self.read_calls(), **self.read_sessions()}
        if (not self.samples or not any(item["calls_api"] > 0 for item in self.samples)
                or not any(item["sessions_cli"] > 0 for item in self.samples)
                or final["calls_api"] == 0 or final["sessions_cli"] != 0):
            raise RuntimeError("operational query proof did not observe live sessions and drain")
        self.request("POST", LOGOUT, 204, authenticate=True)
        self.request("GET", self.path, 401, authenticate=True)
        self.token = None
        return {"api": "GET /api/v1/call-intelligence/calls", "cli": "luminorctl --json media sessions",
                "listener": "127.0.0.1:8080", "unauthenticated_status": 401, "revoked_status": 401,
                "active_samples": self.samples, "after": final,
                **({"console_assets": self.console} if self.console is not None else {}),
                **({"browser": browser_result} if browser_result is not None else {})}


@contextmanager
def browser_access(private, password):
    relay = private / "console.sock"
    secret = private / "browser-password.fifo"
    ready = private / "browser.ready"
    os.mkfifo(secret, 0o600)
    with (private / "browser-proxy.log").open("xb") as log:
        proxy = subprocess.Popen(["socat", "-T", "8", f"UNIX-LISTEN:{relay},mode=0600,fork,max-children=8",
                                  "TCP4:127.0.0.1:8080"], stdout=log, stderr=subprocess.STDOUT,
                                 start_new_session=True)
        try:
            deadline = time.monotonic() + 45
            while proxy.poll() is None and time.monotonic() < deadline:
                try:
                    fd = os.open(secret, os.O_WRONLY | os.O_NONBLOCK)
                except OSError as error:
                    if error.errno != errno.ENXIO:
                        raise
                    time.sleep(.1)
                    continue
                with os.fdopen(fd, "w") as pipe:
                    pipe.write(password + "\n")
                password = None
                secret.unlink()
                break
            else:
                raise RuntimeError("browser did not open the private credential handoff")
            while not ready.is_file():
                if proxy.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("browser fixture did not become ready")
                time.sleep(.1)
            if not stat.S_ISSOCK(relay.stat().st_mode) or relay.stat().st_mode & 0o077:
                raise RuntimeError("private browser relay sockets must have owner-only access")
            yield private / "browser-result.json"
        finally:
            with suppress(ProcessLookupError):
                os.killpg(proxy.pid, signal.SIGTERM)
            try:
                proxy.wait(timeout=5)
            except subprocess.TimeoutExpired:
                with suppress(ProcessLookupError):
                    os.killpg(proxy.pid, signal.SIGKILL)
                proxy.wait(timeout=3)
            secret.unlink(missing_ok=True)
            relay.unlink(missing_ok=True)


def browser_evidence(path, *, workload_seconds=0):
    deadline = time.monotonic() + 10
    while not path.is_file():
        if time.monotonic() >= deadline:
            raise RuntimeError("the browser did not publish the operational proof")
        time.sleep(.1)
    if path.stat().st_size > 8192:
        raise RuntimeError("oversized browser proof")
    result = json.loads(path.read_bytes())
    keys = {"calls_rendered", "http_status", "logout_status", "samples"}
    long_window = workload_seconds > 300
    if long_window:
        keys.update(("workload_seconds", "search_window_seconds", "sample_elapsed_ms"))
    if (not isinstance(result, dict) or set(result) != keys
            or type(result["calls_rendered"]) is not int or not 1 <= result["calls_rendered"] <= 64
            or result["http_status"] != 200 or result["logout_status"] != 204
            or type(result["samples"]) is not int or result["samples"] < 2):
        raise RuntimeError("incomplete browser operational proof")
    if long_window:
        final_ms = (workload_seconds - 60) * 1000
        targets = [*range(60_000, final_ms, 60_000), final_ms]
        elapsed = result["sample_elapsed_ms"]
        forward_seconds = ((max(20 * 60, workload_seconds + 5 * 60) + 59) // 60) * 60
        if (type(result["workload_seconds"]) is not int or result["workload_seconds"] != workload_seconds
                or type(result["search_window_seconds"]) is not int
                or result["search_window_seconds"] != forward_seconds + 5 * 60
                or not isinstance(elapsed, list) or len(elapsed) != result["samples"]
                or len(elapsed) != 5 + len(targets)
                or any(type(sample) is not int or sample < 0 for sample in elapsed)
                or any(start >= end for start, end in zip(elapsed, elapsed[1:]))
                or elapsed[0] > 15_000 or elapsed[4] > 45_000
                or any(not target <= at <= target + 15_000
                       for target, at in zip(targets, elapsed[5:], strict=True))):
            raise RuntimeError("incomplete browser temporal coverage")
    return result


@contextmanager
def start_operational_queries(directory, binaries, collector, service, web_root=None, browser=False, agent=None,
                              *, workload_seconds=0):
    operator = OperationalQueries(binaries, directory, workload_seconds=workload_seconds)
    collector.query(ACCESS_SQL)
    private = directory / "operator"
    private.mkdir(mode=0o700)
    dsn = private / "db-url"
    key = private / "totp-key"
    password = secrets.token_urlsafe(24)
    env = {name: value for name, value in os.environ.items() if not name.startswith("PG")}
    env.update(PGHOST=str(collector.pg_socket), PGPORT="5432", PGDATABASE=collector.database,
               PGUSER="postgres", PGSSLMODE="disable")
    try:
        dsn.write_text(f"host={collector.pg_socket} dbname={collector.database} user={DB_ROLE} sslmode=disable\n")
        key.write_text(secrets.token_hex(32) + "\n")
        subprocess.run([str(binaries / "admin-bootstrap"), "--username", "lab-admin"], env=env,
                       input=(password + "\n").encode(), stdout=subprocess.DEVNULL, check=True, timeout=12)
        args = [str(binaries / "management-api"), "--db-url-file", str(dsn), "--totp-key-file", str(key),
                "--agent-socket", str(agent if agent is not None else private / "agent-not-enabled.sock")]
        if web_root is not None:
            args += ["--web-root", str(web_root)]
        api_env = {k: v for k, v in os.environ.items() if k not in ("CREDENTIALS_DIRECTORY", "LUMINOR_SBC_CDR_METRICS_SOCKET")}
        with service(args, private / "management-api.log", env=api_env) as process:
            operator.authenticate(process, password)
            key.unlink()
            dsn.unlink()
            try:
                if web_root is not None:
                    operator.verify_console(web_root)
                if browser:
                    with browser_access(private, password) as proof:
                        password = None
                        yield operator, process, proof
                else:
                    password = None
                    yield operator, process, None
            finally:
                if operator.token is not None and process.poll() is None:
                    with suppress(OSError, RuntimeError, http.client.HTTPException):
                        operator.request("POST", LOGOUT, 204, authenticate=True)
                    operator.token = None
    finally:
        key.unlink(missing_ok=True)
        dsn.unlink(missing_ok=True)
