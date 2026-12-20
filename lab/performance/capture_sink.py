"""Grave PCAP integral com writeback e liberação periódica do cache de arquivo."""
import argparse
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from time import monotonic_ns
import zlib


MIB = 1024**2
LIGHTSAIL_BATCH_MIB = 8


def sync_range(fd, start_byte, end_byte):
    start = monotonic_ns()
    os.fdatasync(fd)
    os.posix_fadvise(fd, start_byte, end_byte-start_byte, os.POSIX_FADV_DONTNEED)
    return monotonic_ns() - start


def capture_sink(source, path, *, run_bytes=64*MIB, queue_batches=8, gzip_mode=False, raw_limit=None):
    if queue_batches not in (8, 16):
        raise ValueError("A fila de gravação admite oito ou dezesseis lotes")
    incoming = written = submitted = flushes = longest = peak_queue = wait_ns = 0
    pending = deque()
    encoder = zlib.compressobj(level=1, wbits=31) if gzip_mode else None
    raw_digest = sha256() if encoder is not None else None
    with path.open("xb", buffering=MIB) as output, ThreadPoolExecutor(max_workers=1) as sync:
        while block := source.read(MIB):
            incoming += len(block)
            if raw_limit is not None and incoming > raw_limit:
                raise OSError("Captura original excedeu o teto de bytes da unidade")
            if encoder is not None:
                raw_digest.update(block)
                block = encoder.compress(block)
            written += output.write(block)
            if written - submitted >= run_bytes:
                output.flush()
                pending.append(sync.submit(sync_range, output.fileno(), submitted, written))
                submitted = written
                flushes += 1
                # Limite a quantidade de dados aguardando sincronização.
                peak_queue = max(peak_queue, len(pending))
                if len(pending) >= queue_batches:
                    start = monotonic_ns()
                    longest = max(longest, pending.popleft().result())
                    wait_ns = max(wait_ns, monotonic_ns() - start)
        if encoder is not None:
            written += output.write(encoder.flush())
        output.flush()
        if written > submitted:
            pending.append(sync.submit(sync_range, output.fileno(), submitted, written))
            flushes += 1
        peak_queue = max(peak_queue, len(pending))
        for result in pending:
            longest = max(longest, result.result())
    if encoder is None and incoming != written:
        raise OSError("Contagem gravada divergiu dos bytes recebidos")
    return {"bytes": written, "bytes_recebidos": incoming, "bytes_por_lote": run_bytes,
            "sincronizacoes": flushes, "maior_sincronizacao_ms": longest / 1_000_000,
            "limite_lotes_pendentes": queue_batches, "pico_fila_lotes": peak_queue,
            "maior_espera_fila_ms": wait_ns / 1_000_000,
            **({"pcap_sha256": raw_digest.hexdigest()} if raw_digest is not None else {})}


def valid_lightsail_capture(stats, pcap_bytes, *, decoded=None):
    """Confirme a gravação integral e o orçamento da fila nativa."""
    return (isinstance(stats, dict) and type(pcap_bytes) is int and pcap_bytes >= 24
            and stats.get("bytes") == pcap_bytes
            and (stats.get("bytes_recebidos") == pcap_bytes if decoded is None else
                 stats.get("bytes_recebidos") == decoded.get("pcap_bytes")
                 and type(stats.get("bytes_recebidos")) is int and stats["bytes_recebidos"] >= 24
                 and type(stats.get("pcap_sha256")) is str and len(stats["pcap_sha256"]) == 64
                 and stats["pcap_sha256"] == decoded.get("pcap_sha256"))
            and stats.get("bytes_por_lote") == LIGHTSAIL_BATCH_MIB * MIB
            and stats.get("limite_lotes_pendentes") == 8
            and type(stats.get("pico_fila_lotes")) is int and 1 <= stats["pico_fila_lotes"] <= 8)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("--queue-batches", type=int, choices=(8, 16), default=8)
    parser.add_argument("--batch-mib", type=int, choices=(LIGHTSAIL_BATCH_MIB, 64), default=64)
    parser.add_argument("--gzip", action="store_true")
    parser.add_argument("--raw-limit", type=int)
    args = parser.parse_args()
    raw_limit = None
    if args.gzip:
        from resource import RLIMIT_FSIZE, getrlimit

        stored_limit = getrlimit(RLIMIT_FSIZE)[0]
        raw_limit = args.raw_limit if args.raw_limit is not None else stored_limit
        if stored_limit < 24 or raw_limit < 24:
            parser.error("Capture gzip exige limites de bytes positivos")
    elif args.raw_limit is not None:
        parser.error("--raw-limit exige --gzip")
    result = capture_sink(sys.stdin.buffer, args.capture, queue_batches=args.queue_batches,
                          run_bytes=args.batch_mib * MIB, gzip_mode=args.gzip, raw_limit=raw_limit)
    if result["bytes_recebidos"] < 24:
        parser.exit(1, "PCAP sem cabeçalho completo\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
