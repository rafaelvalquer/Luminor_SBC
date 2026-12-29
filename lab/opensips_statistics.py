"""Read a fixed set of OpenSIPS counters over the test's private Unix socket."""

import json
import os
import socket
import stat
import struct
from secrets import token_hex


STATISTICS = {
    "core:rcv_requests", "core:rcv_replies", "tm:UAS_transactions", "tm:UAC_transactions",
    "tm:received_replies", "tm:local_replies", "tm:inuse_transactions",
    *(f"tm:{code}xx_transactions" for code in range(2, 7)),
}


def request_mi(directory, method, params=None, *, max_response_bytes=4096):
    path = directory / "server.sock"
    server = path.lstat()
    if not stat.S_ISSOCK(server.st_mode) or stat.S_IMODE(server.st_mode) != 0o600 or server.st_uid != os.geteuid():
        raise RuntimeError("OpenSIPS MI socket is not private to the laboratory executor")
    identity = token_hex(8)
    request = {"jsonrpc": "2.0", "method": method, "id": identity}
    if params is not None:
        request["params"] = params
    # OpenSIPS replies from a different datagram socket. Check the kernel-supplied UID and JSON-RPC id.
    reply_path = directory / f"{identity[:6]}.sock"
    creds = struct.Struct("3i")
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as client:
        client.settimeout(1)
        client.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        client.bind(str(reply_path))
        try:
            client.sendto(json.dumps(request).encode("ascii"), str(path))
            data, ancillary, flags, _ = client.recvmsg(max_response_bytes, socket.CMSG_SPACE(creds.size))
        finally:
            reply_path.unlink(missing_ok=True)
    if flags & (socket.MSG_TRUNC | socket.MSG_CTRUNC):
        raise RuntimeError("OpenSIPS returned a truncated MI sample")
    senders = [creds.unpack(payload)[1] for level, kind, payload in ancillary
               if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(payload) == creds.size]
    if senders != [server.st_uid]:
        raise RuntimeError("OpenSIPS MI sample sender does not match the laboratory socket owner")
    response = json.loads(data)
    if response.get("jsonrpc") != "2.0" or response.get("id") != identity or "error" in response:
        raise RuntimeError("OpenSIPS did not return the requested MI sample")
    return response.get("result")


def sample_statistics(directory, metrics=STATISTICS):
    sample = request_mi(directory, "get_statistics", [[key.split(":", 1)[1] for key in sorted(metrics)]])
    if not isinstance(sample, dict) or set(sample) != metrics or any(
            type(value) is not int or value < 0 for value in sample.values()):
        raise RuntimeError("OpenSIPS returned incomplete or invalid statistics")
    return sample
