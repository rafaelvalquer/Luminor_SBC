"""Relay immutable soak status files over two independent streams."""

import argparse
import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile
import time


READY = "sbc-ready"
FAILED = "sbc-failed.exit"
SBC_EXIT = "sbc-run-exit-code.txt"
EXIT = "run-exit-code.txt"
DETAILS = ("started-utc.txt", "ended-utc.txt", "summary.json")
MAX_FRAME = 16384


def emit(files):
    frame = json.dumps(files)
    if len(frame) >= MAX_FRAME:
        raise ValueError("soak status frame exceeds limit")
    print(frame, flush=True)


def send(peer, evidence, timeout):
    deadline = time.monotonic() + timeout
    ready_sent = False
    while time.monotonic() < deadline:
        if peer == "generator" and (evidence / EXIT).is_file():
            emit({name: (evidence / name).read_text() for name in (*DETAILS, EXIT)
                  if (evidence / name).is_file()})
            return
        if peer == "sbc":
            if (evidence / FAILED).is_file():
                emit({FAILED: (evidence / FAILED).read_text()})
                return
            if not ready_sent and (evidence / READY).is_file():
                emit({READY: ""})
                ready_sent = True
            terminal = evidence / SBC_EXIT
            if terminal.is_file():
                content = terminal.read_text()
                emit({FAILED: content} if exit_code(content) else {})
                return
        time.sleep(min(1, max(0, deadline - time.monotonic())))
    raise TimeoutError(f"{peer} status deadline expired")


def publish(directory, name, content):
    destination = directory / name
    if destination.exists():
        if destination.read_text() != content:
            raise ValueError(f"conflicting soak status file: {name}")
        return
    temporary = NamedTemporaryFile(mode="w", dir=directory, delete=False)
    staging = Path(temporary.name)
    try:
        with temporary:
            temporary.write(content)
        staging.replace(destination)
    finally:
        staging.unlink(missing_ok=True)


def exit_code(content):
    code = int(content)
    if not 0 <= code <= 255:
        raise ValueError("soak exit code outside 0-255")
    return code


def receive(peer, directory, stream):
    while True:
        frame = stream.readline(MAX_FRAME)
        if not frame.endswith("\n"):
            raise ValueError(f"{peer} stream ended without a complete status frame")
        files = json.loads(frame)
        if not isinstance(files, dict) or any(not isinstance(value, str) for value in files.values()):
            raise ValueError("invalid soak status frame")
        if peer == "generator":
            order = (*DETAILS, EXIT)
            if EXIT not in files or files.keys() - set(order):
                raise ValueError("unexpected generator status files")
            if exit_code(files[EXIT]) == 0 and not all(files.get(name) for name in DETAILS):
                raise ValueError("successful generator status lacks timing or summary")
            for name in order:
                existing = directory / name
                if existing.exists() and existing.read_text() != files.get(name):
                    raise ValueError(f"conflicting soak status file: {name}")
            for name in order:
                if name in files:
                    publish(directory, name, files[name])
            return
        if files == {READY: ""}:
            publish(directory, READY, "")
        elif files.keys() == {FAILED} and exit_code(files[FAILED]) != 0:
            publish(directory, FAILED, files[FAILED])
            return
        elif not files and (directory / READY).is_file():
            return
        else:
            raise ValueError("unexpected SBC status files")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("send", "receive"))
    parser.add_argument("peer", choices=("sbc", "generator"), help="owner of the status files")
    parser.add_argument("directory", type=Path)
    parser.add_argument("--timeout", type=int, default=240, help="send deadline in seconds")
    args = parser.parse_args()
    try:
        if not args.directory.is_dir() or args.timeout <= 0:
            raise ValueError("existing status directory and positive send timeout required")
        if args.action == "send":
            send(args.peer, args.directory, args.timeout)
        else:
            receive(args.peer, args.directory, sys.stdin)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
