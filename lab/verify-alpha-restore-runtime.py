#!/usr/bin/env python3
"""Compare a restored Alpha revision with the decision recorded before recovery."""

import base64
import hashlib
import json
from pathlib import Path
import runpy
from secrets import token_hex
import sys
import time
from urllib.parse import parse_qs, urlsplit

request = runpy.run_path(str(Path(__file__).with_name("verify-alpha-console.py")))["request"]


def login(payload, expected=200):
    time.sleep(0.3)  # The API spaces login starts by 250 ms.
    return request("/api/v1/auth/login", expected, payload)


def enroll_totp(password_path, client_path):
    admin_password = password_path.read_text().rstrip("\r\n")
    admin = login({"username": "admin", "password": admin_password})["access_token"]
    username = "restore-totp-" + token_hex(6)
    password = token_hex(24)
    try:
        request("/api/v1/users", 201, {"username": username, "password": password, "role": "viewer"}, token=admin)
    finally:
        request("/api/v1/auth/logout", 204, {}, token=admin)

    token = login({"username": username, "password": password})["access_token"]
    enrollment = request("/api/v1/auth/totp/setup", 201, {"password": password}, token)
    uri = urlsplit(enrollment["enrollment_uri"])
    if (uri.scheme, uri.netloc) != ("otpauth", "totp"):
        raise RuntimeError("Unexpected TOTP enrollment URI")
    secret = parse_qs(uri.query)["secret"][0]
    totp = runpy.run_path(str(Path(__file__).with_name("check-p4-identity.py")))["totp"]
    while time.time() % 30 > 20:
        time.sleep(0.25)
    step = int(time.time()) // 30
    otp = totp(base64.b32decode(secret), step)
    request("/api/v1/auth/totp/confirm", 204, {"otp": otp}, token)
    request("/api/v1/system/status", 401, token=token)
    client_path.write_text(json.dumps({"username": username, "password": password, "secret": secret, "step": step}))
    print("PASS: disposable TOTP enrollment confirmed and previous session revoked")


def verify_totp(client_path):
    client = json.loads(client_path.read_text())
    identity = {key: client[key] for key in ("username", "password")}
    secret = base64.b32decode(client["secret"])
    totp = runpy.run_path(str(Path(__file__).with_name("check-p4-identity.py")))["totp"]
    login(identity, 401)
    now = time.time()
    step = int(now) // 30
    if step not in (client["step"], client["step"] + 1) or (step == client["step"] + 1 and now % 30 >= 25):
        raise RuntimeError("Enrollment code is too close to expiry to verify replay protection")
    login({**identity, "otp": totp(secret, client["step"])}, 401)
    if abs(int(time.time()) // 30 - client["step"]) > 1:
        raise RuntimeError("Enrollment code expired during the replay check")
    # The fresh code is valid from the enrollment step through the next step.
    fresh_step = client["step"] + 1
    fresh = {**identity, "otp": totp(secret, fresh_step)}
    token = login(fresh)["access_token"]
    try:
        login(fresh, 401)
        if abs(int(time.time()) // 30 - fresh_step) > 1:
            raise RuntimeError("Restored code expired during the replay check")
        request("/api/v1/system/status", 200, token=token)
    finally:
        request("/api/v1/auth/logout", 204, {}, token=token)
        request("/api/v1/system/status", 401, token=token)
    print("PASS: restored TOTP enrollment, replay protection and session revocation")


def main():
    if sys.argv[1:2] == ["--enroll-totp"]:
        enroll_totp(*map(Path, sys.argv[2:]))
        return
    if sys.argv[1:2] == ["--verify-totp"]:
        verify_totp(Path(sys.argv[2]))
        return
    password_path, proof_path = map(Path, sys.argv[1:])
    proof = json.loads(proof_path.read_text())
    revision = proof["revision_id"]
    if not isinstance(revision, int) or revision < 1:
        raise ValueError("Expected a positive revision ID")
    password = password_path.read_text().rstrip("\r\n")
    token = login({"username": "admin", "password": password})["access_token"]
    try:
        restored = request(f"/api/v1/config/versions/{revision}", 200, token=token)
        hashes = (proof["profile_sha256"], proof["opensips_sha256"])
        if (restored["profile_sha256"], restored["opensips_sha256"]) != hashes:
            raise RuntimeError("Restored revision hashes differ from the recorded revision")
        if hashlib.sha256(restored["opensips_config"].encode()).hexdigest() != hashes[1]:
            raise RuntimeError("Restored OpenSIPS artifact differs from the recorded bytes")
        result = request("/api/v1/config/validate", 200, {"revision_id": revision}, token)
        if result["result"] != "approved":
            raise RuntimeError("The restored revision did not pass the Node Agent parser")
        result = request("/api/v1/routing/simulate-v2", 200, {
            "revision_id": revision,
            "inbound": proof["inbound"],
            "number_a": proof["number_a"],
            "number_b": proof["number_b"],
        }, token)
        decision = result["decision"]
        if result["revision_id"] != revision or (decision["profile_sha256"], decision["artifact_sha256"]) != hashes:
            raise RuntimeError("Restored simulator hashes differ from the recorded revision")
        attempts = [{key: attempt[key] for key in ("outbound", "a", "b")} for attempt in decision["attempts"]]
        if attempts != proof["attempts"]:
            raise RuntimeError("Restored routing decisions differ from the recorded attempts")
    finally:
        request("/api/v1/auth/logout", 204, {}, token)
        request("/api/v1/network/interfaces", 401, token=token)
    print(f"PASS: restored administrator, Node Agent validation and V2 decision for revision #{revision}")


if __name__ == "__main__":
    main()
