"""Grave PCAP integral com writeback e liberação periódica do cache de arquivo."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns


MIB = 1024**2


def sync_range(fd, start_byte, end_byte):
    start = monotonic_ns()
    os.fdatasync(fd)
    os.posix_fadvise(fd, start_byte, end_byte-start_byte, os.POSIX_FADV_DONTNEED)
    return monotonic_ns() - start


def capture_sink(source, path, *, run_bytes=64*MIB):
    written = submitted = flushes = longest = 0
    pending = deque()
    with path.open("xb", buffering=MIB) as output, ThreadPoolExecutor(max_workers=1) as sync:
        while block := source.read(MIB):
            written += output.write(block)
            if written - submitted >= run_bytes:
                output.flush()
                pending.append(sync.submit(sync_range, output.fileno(), submitted, written))
                submitted = written
                flushes += 1
                # Limite a quantidade de dados aguardando sincronização.
                if len(pending) >= 8:
                    longest = max(longest, pending.popleft().result())
        output.flush()
        if written > submitted:
            pending.append(sync.submit(sync_range, output.fileno(), submitted, written))
            flushes += 1
        for result in pending:
            longest = max(longest, result.result())
    return {"bytes": written, "sincronizacoes": flushes, "maior_sincronizacao_ms": longest / 1_000_000}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    args = parser.parse_args()
    result = capture_sink(sys.stdin.buffer, args.capture)
    if result["bytes"] < 24:
        parser.exit(1, "PCAP sem cabeçalho completo\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
