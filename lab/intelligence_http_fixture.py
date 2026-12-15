"""Authentication and HTTP reads for the disposable intelligence suite."""

import hashlib
from http.client import HTTPConnection
import json
from pathlib import Path
import secrets
import subprocess
from urllib.parse import urlencode


def issue_tokens():
    if Path("/proc/self/ns/net").stat().st_ino == Path("/proc/1/ns/net").stat().st_ino:
        raise RuntimeError("Intelligence verifier requires the private suite namespace")
    operator, viewer = secrets.token_urlsafe(32), secrets.token_urlsafe(32)

    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    subprocess.run(["/usr/lib/postgresql/17/bin/psql", "-Xq", "-v", "ON_ERROR_STOP=1"], input=f"""
INSERT INTO luminor.users (username,password_hash,role_name) VALUES
    ('fixture-intelligence-operator','$argon2id$fixture','operator'),
    ('fixture-intelligence-viewer','$argon2id$fixture','viewer')
ON CONFLICT (username) DO NOTHING;
INSERT INTO luminor.sessions (token_hash,user_id,expires_at)
SELECT decode('{digest(operator)}','hex'),id,now()+interval '5 minutes'
FROM luminor.users WHERE username='fixture-intelligence-operator';
INSERT INTO luminor.sessions (token_hash,user_id,expires_at)
SELECT decode('{digest(viewer)}','hex'),id,now()+interval '5 minutes'
FROM luminor.users WHERE username='fixture-intelligence-viewer';
    """, text=True, check=True, timeout=10)
    return operator, viewer


def read_api(path, token="", params=None):
    if params:
        path += "?" + urlencode(params)
    connection = HTTPConnection("127.0.0.1", 8080, timeout=5)
    try:
        headers = {"Authorization": "Bearer " + token} if token else {}
        connection.request("GET", path, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read(131072))
    finally:
        connection.close()
