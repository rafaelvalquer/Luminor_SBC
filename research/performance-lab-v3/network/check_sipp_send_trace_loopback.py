import errno
import json
import os
import queue
import socket
import sys
import threading
import time
from contextlib import ExitStack
from pathlib import Path

from sipp_send_trace import record

with ExitStack() as stack:
    receiver, left, right, excluded = [stack.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM)) for _ in range(4)]
    receiver.bind(("127.0.0.1", 0))
    for sender in (left, right, excluded):
        sender.connect(receiver.getsockname())
    receiver.settimeout(1)
    trigger = threading.Event()
    done = threading.Event()
    queue_out = queue.Queue()

    def send(sender, tag, try_error=False):
        while not trigger.wait(0.02):
            if done.is_set():
                return
        results = [sender.send(bytes([tag]) * 32) for _ in range(6)]
        error_code = None
        if try_error:
            try:
                sender.send(bytes(65508))
            except OSError as error:
                error_code = error.errno
        queue_out.put((threading.get_native_id(), sender.fileno(), results, error_code))
        done.wait(3)

    threads = [threading.Thread(target=send, args=(sock, tag, tag == 1)) for tag, sock in enumerate((left, right), 1)]
    for worker in threads:
        worker.start()
    path = Path(sys.argv[1])
    try:
        target_ns = time.monotonic_ns() + 500_000_000
        ports = [s.getsockname()[1] for s in (left, right)]
        with record(Path("/sys/kernel/tracing"), os.getpid(), ports, path, sys.argv[2], start_ns=target_ns):
            trigger.set()
            excluded.send(bytes([3]) * 32)
            controls = [queue_out.get(timeout=2) for _ in range(2)]
        result = json.loads(path.read_bytes())
        assert 0 <= result["tracing_on_ns"] - target_ns <= 5_000_000
        assert result["calibration_pause_ns"] == 0
        mapping = result["local_to_host_tid"]
        assert len(result["events"]) == 13 and {x["tid"] for x in result["events"]} == {mapping[str(x[0])] for x in controls}
        for tid, fd, expected, error_code in controls:
            actual = [x for x in result["events"] if x["tid"] == mapping[str(tid)]]
            assert {x["fd"] for x in actual} == {fd}
            assert [x["result"] for x in actual] == expected + ([-errno.EMSGSIZE] if error_code is not None else [])
        assert sorted(receiver.recv(100)[0] for _ in range(13)) == [1] * 6 + [2] * 6 + [3]
        print(json.dumps({"sent_ok": 12, "recorded_error": "EMSGSIZE", "excluded_datagrams": 1,
                          "two_native_tids_confirmed": True, "clock": result["clock"], "discarded_events": 0}))
    finally:
        done.set()
        for worker in threads:
            worker.join()
