"""Compare a stock G.729 encoder with the archived RC.2 at the original tone levels."""
import argparse
from ctypes import byref, c_int16, c_uint8
from hashlib import sha256
import json
from pathlib import Path
from runpy import run_path
import struct
import sys


def digest(data):
    return sha256(data).hexdigest()


def encode(library, samples, frame_count):
    channel = library.initBcg729EncoderChannel(0)
    if not channel:
        raise RuntimeError("Encoder G.729 indisponível")
    frame = (c_int16 * 80)()
    output = (c_uint8 * 10)()
    size = c_uint8()
    encoded = bytearray()
    try:
        for start in range(0, frame_count * 80, 80):
            frame[:] = samples[start:start + 80]
            library.bcg729Encoder(channel, frame, output, byref(size))
            if size.value != 10:
                raise ValueError("Quadro G.729 fora do perfil sem Annex B")
            encoded.extend(output)
    finally:
        library.closeBcg729EncoderChannel(channel)
    return bytes(encoded)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("tones", type=Path)
    parser.add_argument("archived_level_control", type=Path)
    parser.add_argument("stock_library", type=Path)
    args = parser.parse_args()

    raw_archive = args.archived_level_control.read_bytes()
    if digest(raw_archive) != "531acefff6ab343e7e80de4c6ebd7d5c751b5d775524359da2d93c6c07d04ad1":
        raise ValueError("Relatório de nível RC.2 divergente")
    archive = json.loads(raw_archive)
    candidate = args.checkout / "research/performance-lab-v3/candidate"
    sys.path[:0] = [str(candidate), str(args.checkout / "benchmarks/capacity-cps10/generator")]
    from media import DECODE, _g729_encoder

    audit = run_path(str(candidate / "audit_codec_audio.py"))
    library = _g729_encoder(args.stock_library.resolve(strict=True))
    output = []
    for row in archive["results"]:
        if not row["original_capture_pcm_level"]:
            continue
        lane, frequency, count = row["lane"], row["frequency_hz"], row["g729_10ms_frames"]
        source = (args.tones / f"{2 * lane}-{frequency}.bin").read_bytes()
        prefix = source[:count * 80]
        samples = [DECODE["PCMA"][value] for value in prefix]
        pcm = struct.pack(f"<{len(samples)}h", *samples)
        if (digest(source) != row["source_pcma_file_sha256"]
                or digest(prefix) != row["source_pcma_prefix_sha256"]
                or digest(pcm) != row["source_pcm_sha256"]
                or len(samples) != count * 80):
            raise ValueError("Entrada PCMA não corresponde ao nível original RC.2")
        stream = encode(library, samples, count)
        decoded = audit["decode"]("G729", stream)
        windows, matches = audit["tones"](decoded, frequency)
        output.append({
            "frequency_hz": frequency,
            "frames_10ms": count,
            "pcma_prefix_sha256": digest(prefix),
            "stock_g729_sha256": digest(stream),
            "rc2_g729_sha256": row["capture_g729_payload_sha256"],
            "stock_matches_rc2_wire_payload": digest(stream) == row["capture_g729_payload_sha256"],
            "ffmpeg_windows_including_preroll": windows,
            "ffmpeg_windows_below_original_floor": windows - matches,
            "ffmpeg_pcm_clipped_samples": sum(sample in (-32768, 32767) for sample in decoded),
        })
    if {row["frequency_hz"] for row in output} != {800, 1040} or len(output) != 2:
        raise ValueError("Controle incompleto para 800 e 1.040 Hz")
    print(json.dumps({
        "scope": "offline_original_rc2_tone_levels_stock_encoder",
        "capacity_eligible": False,
        "archive_sha256": digest(raw_archive),
        "stock_library_sha256": digest(args.stock_library.read_bytes()),
        "rc2_library_sha256": archive["elf_sha256"],
        "frames": output,
    }, indent=2))


if __name__ == "__main__":
    main()
