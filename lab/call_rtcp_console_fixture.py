"""Bridge the RTCP browser test to the disposable loopback API fixture."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import subprocess

from call_timeline_browser_fixture import ROOT, ROUTES, request

ROUTES["rtcp"] = "/api/v1/call-intelligence/calls/media/rtcp"


def prepare(captures):
    report = json.loads((captures / "correlation.json").read_text())
    call, = [call for call in report["calls"] if "rtcp_source_switch" in call["attempts"][1]]
    ref = call["call"]
    native = call["attempts"][1]
    windows = json.loads((captures / "attempts.json").read_text())
    end_us, = {item["end_us"] for item in windows if item["logical_call"] == ref["logical_call"]}
    identity = {"node": ref["node"], "boot": ref["generation"], "logical_call": ref["logical_call"]}
    assert identity["node"] == "fixture-node"
    assert re.fullmatch("[0-9a-f]{32}", identity["boot"]) and re.fullmatch("[0-9a-f]{64}", identity["logical_call"])
    fields, = [
        row for line in (captures / "media.mixed").read_text().splitlines()
        if (row := line.split("|"))[1:5] == [ref["node"], ref["generation"], ref["logical_call"], "2"]
    ]
    assert fields[0] == "m1" and fields[7] == call["ng_id_sha256"] and len(fields) == 21
    facts = {"attempt": native["attempt"], "observed_us": end_us, "ng_session_sha256": call["ng_id_sha256"]}
    for index, (leg, tag) in enumerate((("ingress", "from_tag"), ("egress", "to_tag"))):
        facts[leg] = {}
        for flow_index, flow in enumerate(("RTP", "RTCP")):
            start = 9 + 6 * index + 3 * flow_index
            counts = dict(zip(("packets", "bytes", "errors"), map(int, fields[start:start + 3]), strict=True))
            expected = native["legs"][tag]["streams"][flow]
            assert counts["packets"] == expected["packets"] and counts["bytes"] == expected["bytes"]
            facts[leg][flow.lower()] = counts

    token = secrets.token_urlsafe(32)
    digest = hashlib.sha256(token.encode()).hexdigest()
    sql = """
    UPDATE luminor.call_media_attempt SET facts=:'facts'::jsonb
      WHERE (node,boot,logical_call,attempt)=('fixture-node', :'boot', :'call', 2);
    INSERT INTO luminor.users(username,password_hash,role_name)
      VALUES ('fixture-rtcp-operator','$argon2id$fixture','operator');
    INSERT INTO luminor.sessions(token_hash,user_id,expires_at)
      SELECT decode(:'digest','hex'),id,now()+interval '20 minutes'
      FROM luminor.users WHERE username='fixture-rtcp-operator';
    """
    subprocess.run(
        ["runuser", "-u", "postgres", "--", "psql", "-Xq", "-v", "ON_ERROR_STOP=1", "-d", "timeline",
         "-h", "/tmp/rtcp-socket", "-v", f"facts={json.dumps(facts)}", "-v", f"boot={identity['boot']}",
         "-v", f"call={identity['logical_call']}", "-v", f"digest={digest}"],
        input=sql, text=True, check=True, timeout=10,
    )
    ROOT.mkdir(mode=0o700, exist_ok=True)
    (ROOT / "identity.json").write_text(json.dumps(identity))
    (ROOT / "operator.token").write_text(token, encoding="ascii")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["prepare", "detail", "media", "rtcp"])
    args = parser.parse_args()
    assert Path("/.dockerenv").is_file()
    assert {entry.name for entry in Path("/sys/class/net").iterdir()} == {"lo"}
    os.umask(0o077)
    if args.mode == "prepare":
        prepare(Path("/captures"))
        return
    identity = json.loads((ROOT / "identity.json").read_text())
    token = (ROOT / "operator.token").read_text(encoding="ascii")
    if args.mode == "rtcp":
        identity["attempt"] = "2"
    print(json.dumps(request(args.mode, identity, token)))


if __name__ == "__main__":
    main()
