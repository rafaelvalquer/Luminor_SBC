"""Check the authenticated draft diagnostics against a new disposable database."""

from http.client import HTTPConnection
import json
from pathlib import Path
import sys


def request(method, path, expected, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    connection = HTTPConnection("127.0.0.1", 8080, timeout=6)
    try:
        connection.request(method, f"/api/v1/{path}",
                           json.dumps(payload).encode() if payload is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        if response.status != expected:
            raise RuntimeError(f"{method} {path}: HTTP {response.status}, expected {expected}")
        return json.loads(body) if body else None
    finally:
        connection.close()


def main():
    profile = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    token = sys.stdin.readline().rstrip("\r\n")
    if not token:
        raise SystemExit("Provide the laboratory session token on stdin.")
    draft = {"description": "Regressão de diagnósticos de rascunhos", "profile": profile}
    request("POST", "config/drafts", 401, draft)
    result = request("POST", "config/drafts", 422, {**draft, "profile": {**profile, "routes": []}}, token)
    error, = result["diagnostics"]
    assert error["field"] == "routes" and error["code"] == "invalid_routes"
    result = request("POST", "config/drafts", 422, {**draft, "profile": {}}, token)
    assert result == {"error": "profile rejected by compiler"}
    assert request("GET", "config/versions", 200, token=token) == []
    revision = request("POST", "config/drafts", 201, draft, token)
    stored = request("GET", f"config/versions/{revision['id']}", 200, token=token)
    golden = "6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870"
    assert revision["opensips_sha256"] == stored["opensips_sha256"] == golden
    assert len(request("GET", "config/versions", 200, token=token)) == 1
    print("PASS: draft field diagnostic, legacy fallback, isolated persistence and historical artifact")


if __name__ == "__main__":
    main()
