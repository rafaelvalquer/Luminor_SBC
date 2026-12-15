"""Sample UDP sockets of the private SIPp generator namespace."""

import json
import socket
import time


ENDPOINTS = {"192.168.57.10", "192.168.57.11", "192.168.57.30", "192.168.57.31"}


def address(field):
    ip, port = field.split(":")
    return socket.inet_ntoa(bytes.fromhex(ip)[::-1]), int(port, 16)


def sample():
    records = []
    with open("/proc/net/udp") as table:
        next(table)
        for row in table:
            columns = row.split()
            local, peer = address(columns[1]), address(columns[2])
            if local[0] in ENDPOINTS | {"0.0.0.0"} and 31000 <= local[1] <= 34999:
                records.append([*local, *peer])
    return {"epoch_ns": time.time_ns(), "sockets": records}


if __name__ == "__main__":
    while True:
        print(json.dumps(sample(), separators=(",", ":")), flush=True)
        time.sleep(.1)
