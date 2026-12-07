#!/usr/bin/env python3
"""Compare a restored Alpha revision with the decision recorded before recovery."""

import hashlib
import json
from pathlib import Path
import runpy
import sys

request = runpy.run_path(str(Path(__file__).with_name("verify-alpha-console.py")))["request"]


def main():
    password_path, proof_path = map(Path, sys.argv[1:])
    proof = json.loads(proof_path.read_text())
    revision = proof["revision_id"]
    if not isinstance(revision, int) or revision < 1:
        raise ValueError("Expected a positive revision ID")
    password = password_path.read_text().rstrip("\r\n")
    login = request("/api/v1/auth/login", 200, {"username": "admin", "password": password})
    token = login["access_token"]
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
