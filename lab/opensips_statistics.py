"""Read a fixed set of OpenSIPS counters over the test's private Unix socket."""

import json
import os
import socket
import stat
from secrets import token_hex


STATISTICS = {
    "core:rcv_requests", "core:rcv_replies", "tm:UAS_transactions", "tm:UAC_transactions",
    "tm:received_replies", "tm:local_replies", "tm:inuse_transactions",
    *(f"tm:{code}xx_transactions" for code in range(2, 7)),
}


def sample_statistics(directory):
    path = directory / "server.sock"
    server = path.lstat()
    if not stat.S_ISSOCK(server.st_mode) or stat.S_IMODE(server.st_mode) != 0o600 or server.st_uid != os.geteuid():
        raise RuntimeError("OpenSIPS MI socket is not private to the laboratory executor")
    identity = token_hex(8)
    request = {"jsonrpc": "2.0", "method": "get_statistics", "id": identity,
               "params": [[key.split(":", 1)[1] for key in sorted(STATISTICS)]]}
    # The private directory contains both socket paths. A connected client only receives the engine's replies.
    reply_path = directory / "client.sock"
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
            client.settimeout(1)
            client.bind(str(reply_path))
            client.connect(str(path))
            client.send(json.dumps(request).encode("ascii"))
            data, _, flags, _ = client.recvmsg(4096)
    finally:
        reply_path.unlink(missing_ok=True)
    if flags & socket.MSG_TRUNC:
        raise RuntimeError("OpenSIPS returned a truncated MI sample")
    response = json.loads(data)
    if response.get("jsonrpc") != "2.0" or response.get("id") != identity or "error" in response:
        raise RuntimeError("OpenSIPS did not return the requested MI sample")
    sample = response.get("result")
    if not isinstance(sample, dict) or set(sample) != STATISTICS or any(
            type(value) is not int or value < 0 for value in sample.values()):
        raise RuntimeError("OpenSIPS returned incomplete or invalid statistics")
    return sample
