"""Prepara quatro pares RC.2 de voz sintética distintos sem alterar a duração."""
import argparse
import ctypes as c
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys


def digest(content):
    return sha256(content).hexdigest()


def encode(library, signal):
    state = library.initBcg729EncoderChannel(0)
    if not state:
        raise RuntimeError("Encoder G.729 não inicializou")
    packet = (c.c_uint8 * 10)()
    size = c.c_uint8()
    encoded = bytearray()
    try:
        for offset in range(0, len(signal), 80):
            frame = (c.c_int16 * 80)(*signal[offset:offset+80])
            library.bcg729Encoder(state, frame, packet, c.byref(size))
            if size.value != 10:
                raise RuntimeError("Fixture G.729 fora do perfil sem Annex B")
            encoded.extend(packet)
    finally:
        library.closeBcg729EncoderChannel(state)
    return bytes(encoded)


def decode_to_alaw(library, encoded):
    state = library.initBcg729DecoderChannel()
    if not state:
        raise RuntimeError("Decoder G.729 não inicializou")
    samples = (c.c_int16 * 80)()
    pcm = bytearray()
    try:
        for offset in range(0, len(encoded), 10):
            packet = (c.c_uint8 * 10).from_buffer_copy(encoded[offset:offset+10])
            library.bcg729Decoder(state, packet, 10, 0, 0, 0, samples)
            pcm.extend(struct.pack("<80h", *samples))
    finally:
        library.closeBcg729DecoderChannel(state)
    return subprocess.run([
        "ffmpeg", "-v", "error", "-f", "s16le", "-ar", "8000", "-ac", "1",
        "-i", "pipe:0", "-c:a", "pcm_alaw", "-f", "alaw", "pipe:1",
    ], input=pcm, capture_output=True, check=True).stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path)
    parser.add_argument("source_pcma", type=Path)
    parser.add_argument("reference_library", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.checkout / "benchmarks/capacity-cps10/generator"))
    from media import _g729_encoder, decode_alaw

    source = args.source_pcma.read_bytes()
    source_hash = "4db27cc7bf08fe4067d9f44040c53da2e14362e41abf4b240f4dfdd329f7f72c"
    reference_hash = "d710246a5350d00055d171c01b7446c2151b074d24f85cb87d0082fa3de08d8d"
    if len(source) != 71040 or digest(source) != source_hash or digest(args.reference_library.read_bytes()) != reference_hash:
        raise ValueError("Insumo de voz ou biblioteca Reference divergente")
    library = _g729_encoder(args.reference_library)
    library.initBcg729DecoderChannel.argtypes = ()
    library.initBcg729DecoderChannel.restype = c.c_void_p
    library.bcg729Decoder.argtypes = (
        c.c_void_p, c.POINTER(c.c_uint8), c.c_uint8, c.c_uint8, c.c_uint8, c.c_uint8, c.POINTER(c.c_int16),
    )
    library.bcg729Decoder.restype = None
    library.closeBcg729DecoderChannel.argtypes = (c.c_void_p,)
    library.closeBcg729DecoderChannel.restype = None

    def offset_voice(frames):
        offset = frames * 160
        return source[offset:] + source[:offset]

    args.out.mkdir(mode=0o700)
    tracks = []
    for lane in range(4):
        tx_pcma = offset_voice(lane * 37)
        reverse_pcm = offset_voice(13 + lane * 61)
        tx_g729 = encode(library, [decode_alaw(value) for value in reverse_pcm])
        expected_pcma = decode_to_alaw(library, tx_g729)
        expected_g729 = encode(library, [decode_alaw(value) for value in tx_pcma])
        if len(expected_pcma) != 71040 or len(expected_g729) != 8880:
            raise ValueError("Controle offline com duração diferente do áudio transmitido")
        for suffix, payload, received in (("alaw", tx_pcma, expected_pcma), ("g729", tx_g729, expected_g729)):
            name = f"lane-{lane}.{suffix}"
            (args.out / name).write_bytes(payload)
            tracks.append({"path": name, "tx_sha256": digest(payload), "rx_sha256": digest(received)})
    for side in range(2):
        for key in ("tx_sha256", "rx_sha256"):
            if len({row[key] for row in tracks[side::2]}) != 4:
                raise ValueError("O conteúdo precisa ser distinto em todas as chamadas")
    (args.out / "speech-matrix.json").write_text(
        json.dumps({"version": 1, "frames_per_phase": 444, "source_pcma_sha256": source_hash,
                    "reference_library_sha256": reference_hash, "tracks": tracks}, indent=2) + "\n",
        encoding="utf8")


if __name__ == "__main__":
    main()
