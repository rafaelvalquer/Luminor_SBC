"""Assert P4 identity and diagnostic behavior without writing secrets to logs."""

import base64
import hashlib
import hmac
from http.client import HTTPConnection
import json
import os
import secrets
import signal
import subprocess
import time
from urllib.parse import parse_qs, urlsplit


def call(method, path, expected, payload=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    connection = HTTPConnection("127.0.0.1", 8080, timeout=8)
    try:
        connection.request(method, "/api/v1/" + path, json.dumps(payload) if payload is not None else None, headers)
        response = connection.getresponse()
        body = response.read()
        print(f"{method} {path.split('?')[0]} -> {response.status}", flush=True)
        if response.status != expected:
            raise RuntimeError(f"expected HTTP {expected} for {path}, received {response.status}")
        return json.loads(body) if body else None
    finally:
        connection.close()


def login(username, password, expected=200, otp=None):
    time.sleep(0.3)  # The API limits login starts to one every 250 ms.
    payload = {"username": username, "password": password}
    if otp is not None:
        payload["otp"] = otp
    result = call("POST", "auth/login", expected, payload)
    return result["access_token"] if expected == 200 else None


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def totp(secret, step):
    digest = hmac.digest(secret, step.to_bytes(8, "big"), "sha1")
    offset = digest[-1] & 15
    value = int.from_bytes(digest[offset:offset + 4], "big") & 0x7fffffff
    return f"{value % 1000000:06d}"


def verify_totp(password):
    token = login("labviewer", password)
    call("POST", "auth/totp/setup", 401, {"password": "invalid"}, token)
    enrollment = call("POST", "auth/totp/setup", 201, {"password": password}, token)
    uri = urlsplit(enrollment["enrollment_uri"])
    require((uri.scheme, uri.netloc) == ("otpauth", "totp"), "invalid enrollment URI")
    secret = base64.b32decode(parse_qs(uri.query)["secret"][0])
    while time.time() % 30 > 25:
        time.sleep(0.25)
    step = int(time.time()) // 30
    call("POST", "auth/totp/confirm", 204, {"otp": totp(secret, step - 1)}, token)
    call("GET", "system/health", 401, token=token)
    login("labviewer", password, 401)
    otp = totp(secret, step)
    token = login("labviewer", password, otp=otp)
    login("labviewer", password, 401, otp)
    call("POST", "auth/totp/setup", 409, {"password": password}, token)
    row = subprocess.check_output(["psql", "-XAt", "-v", "ON_ERROR_STOP=1", "-c",
                                  "SELECT octet_length(sealed_secret), enabled_at IS NOT NULL "
                                  "FROM luminor.user_totp"], text=True)
    require(row.strip() == "48|t", "expected an enabled account with a sealed TOTP secret")


def main():
    admin_password = os.environ["LUMINOR_LAB_ADMIN_PASSWORD"]
    viewer_password = secrets.token_urlsafe(24)
    call("GET", "system/health", 401)
    login("admin", viewer_password, 401)
    admin = login("admin", admin_password)
    report = call("GET", "system/health", 200, token=admin)
    require(report.get("healthy") is True, "expected real engine health")
    sessions = call("GET", "media/sessions", 200, token=admin)
    require(sessions.get("calls") == [], "isolated lab should start without calls")
    inputs = {"username": "labviewer", "password": viewer_password, "role": "viewer"}
    viewer_row = call("POST", "users", 201, inputs, admin)
    call("POST", "users", 409, inputs, admin)
    users = call("GET", "users?limit=1", 200, token=admin)
    more = call("GET", f"users?after={users['users'][0]['id']}", 200, token=admin)
    require(more["users"][0]["id"] == viewer_row["id"], "viewer missing from the next page")
    require("password" not in json.dumps({"users": users, "viewer": viewer_row}), "API returned a password field")
    call("GET", "roles", 200, token=admin)
    viewer = login("labviewer", viewer_password)
    call("GET", "system/health", 200, token=viewer)
    call("GET", "media/sessions", 403, token=viewer)
    call("GET", "users", 403, token=viewer)
    digest = hashlib.sha256(viewer.encode()).hexdigest()
    subprocess.run(["psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-v", f"digest={digest}"], check=True, text=True,
                   input="BEGIN;\nUPDATE luminor.users SET password_changed_at=now()-interval '3 min' "
                         "WHERE username='labviewer';\nUPDATE luminor.sessions SET created_at=now()-interval '2 min', "
                         "expires_at=now()-interval '1 min' WHERE token_hash=decode(:'digest','hex');\nCOMMIT;\n")
    call("GET", "system/health", 401, token=viewer)
    verify_totp(viewer_password)
    os.kill(int(os.environ["LUMINOR_LAB_AGENT_PID"]), signal.SIGTERM)
    time.sleep(0.3)
    report = call("GET", "system/health", 503, token=admin)
    require(report.get("error") == "engine status unavailable", "expected agent failure")
    call("POST", "auth/logout", 204, token=admin)
    call("GET", "system/health", 401, token=admin)


if __name__ == "__main__":
    main()
