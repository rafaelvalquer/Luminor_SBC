"""Send transient NG offers in the isolated P2 relay test namespace."""

import argparse
import json
import os
import time
import uuid

from rtpengine_ng import exchange, request


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("scenario", choices=("saturated", "expire"))
    args = parser.parse_args()
    if os.stat("/proc/self/ns/net").st_ino == os.stat("/proc/1/ns/net").st_ino:
        parser.exit(1, "Run the test only in an isolated net namespace\n")
    calls = request("list")["calls"]
    call_id = "luminor-test-" + uuid.uuid4().hex
    if args.scenario == "saturated" and len(calls) != 1:
        raise RuntimeError(f"expected exactly one SIP call before saturation, got {len(calls)}")
    if args.scenario == "expire" and calls:
        raise RuntimeError("relay did not release the earlier SIP session")
    response = exchange({
        "command": "offer", "call-id": call_id, "from-tag": "lab-offer", "supports": ["load limit"],
        "sdp": "v=0\r\no=lab 1 1 IN IP4 192.168.56.40\r\ns=P2\r\nc=IN IP4 192.168.56.40\r\n"
               "t=0 0\r\nm=audio 24000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n",
    })
    if args.scenario == "saturated":
        if response.get("result") != "load limit" or request("list")["calls"] != calls:
            raise RuntimeError(f"second session was not rejected with the original preserved: {response}")
        print(json.dumps({"case": "saturated", "result": response, "active": request("query", calls[0])}))
        return
    if response.get("result") != "ok" or request("list")["calls"] != [call_id]:
        raise RuntimeError("relay did not accept the new offer after BYE")
    start = time.monotonic()
    deadline = start + 20
    while time.monotonic() < deadline and request("list")["calls"] == [call_id]:
        time.sleep(0.25)
    if request("list")["calls"]:
        raise RuntimeError("unanswered offer did not expire")
    print(json.dumps({"case": "expired", "seconds": round(time.monotonic() - start, 2), "calls": []}))


if __name__ == "__main__":
    main()
