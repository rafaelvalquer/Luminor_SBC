"""Gere tons sintéticos G.729 para um ensaio local de pass-through."""

import argparse
from ctypes import CDLL, POINTER, byref, c_int16, c_uint8, c_void_p
from hashlib import file_digest
import json
import math
from pathlib import Path

from rc2_runner import LIBRARY


SAMPLE_RATE = 8000
SAMPLES_PER_FRAME = 80
FRAME_COUNT = 400


def sha256(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def encode_tone(library, frequency):
    channel = library.initBcg729EncoderChannel(0)
    if not channel:
        raise RuntimeError("Não foi possível iniciar o encoder G.729")
    encoded = bytearray()
    radians_per_sample = math.tau * frequency / SAMPLE_RATE
    samples = (c_int16 * SAMPLES_PER_FRAME)()
    output = (c_uint8 * 10)()
    size = c_uint8()
    try:
        for frame in range(FRAME_COUNT):
            first_sample = frame * SAMPLES_PER_FRAME
            samples[:] = [
                round(4000 * math.sin(radians_per_sample * (first_sample + i)))
                for i in range(SAMPLES_PER_FRAME)
            ]
            library.bcg729Encoder(channel, samples, output, byref(size))
            if size.value != len(output):
                raise ValueError("Encoder G.729 retornou um quadro fora do perfil sem Annex B")
            encoded.extend(output)
    finally:
        library.closeBcg729EncoderChannel(channel)
    return encoded


def prepare(library_path, destination):
    library_path = library_path.resolve(strict=True)
    digest = sha256(library_path)
    if digest not in LIBRARY.values():
        raise ValueError("SHA-256 da biblioteca G.729 divergiu das variantes verificadas")
    library = CDLL(str(library_path))
    library.initBcg729EncoderChannel.argtypes = (c_uint8,)
    library.initBcg729EncoderChannel.restype = c_void_p
    library.bcg729Encoder.argtypes = (c_void_p, POINTER(c_int16), POINTER(c_uint8), POINTER(c_uint8))
    library.bcg729Encoder.restype = None
    library.closeBcg729EncoderChannel.argtypes = (c_void_p,)
    library.closeBcg729EncoderChannel.restype = None

    destination.mkdir(mode=0o700)
    fixtures = {}
    for name, frequency in (("uac.g729", 440), ("uas.g729", 880)):
        path = destination / name
        with path.open("xb") as output:
            output.write(encode_tone(library, frequency))
        fixtures[name] = sha256(path)
    if fixtures["uac.g729"] == fixtures["uas.g729"]:
        raise ValueError("O encoder retornou a mesma sequência para tons distintos")
    with (destination / "fixtures-g729.json").open("x", encoding="utf-8") as manifest:
        json.dump({"encoder_sha256": digest, "sha256": fixtures}, manifest, indent=2)
        manifest.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("biblioteca", type=Path)
    parser.add_argument("destino_novo", type=Path)
    args = parser.parse_args()
    prepare(args.biblioteca, args.destino_novo)


if __name__ == "__main__":
    main()

