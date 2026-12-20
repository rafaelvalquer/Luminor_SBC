"""Export verified queued HEP datagrams as hex for the P7 capture oracle."""

import argparse
import base64
import hashlib
import json
from pathlib import Path


def export(directory):
    for entry in sorted(directory.glob("*.cdr")):
        raw = entry.read_bytes()
        if len(raw) > 65536 or hashlib.sha256(raw[32:]).digest() != raw[:32]:
            raise ValueError("invalid RTCP spool record")
        event = json.loads(raw[32:])
        packet = base64.b64decode(event["CDR"], validate=True)
        identity = event["Identity"]
        if event["Kind"] != "media.rtcp_hep" or identity["Boot"] != "hep-v3" or identity["Sequence"] != 1:
            raise ValueError("invalid RTCP spool envelope")
        if hashlib.sha256(packet).hexdigest() != identity["Call"]:
            raise ValueError("RTCP datagram digest does not match spool identity")
        print(packet.hex())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("queue", type=Path)
    export(parser.parse_args().queue)
