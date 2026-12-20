from ctypes import CDLL, POINTER, byref, c_int, c_int16, c_ubyte, c_void_p
from math import ceil, pi, sin
from pathlib import Path
import struct
import subprocess

from rc2_routed_media import MIN_TONE_FRACTION, TONE_WINDOW, tone_is_present

PT = 96
SAMPLES = 960
BYTES = 80  # CBR de 32 kbit/s em 20 ms.
CLOCK = 48_000
VERSION = "libopus.so.0"


def library():
    opus = CDLL(VERSION)
    opus.opus_encoder_create.argtypes = (c_int, c_int, c_int, POINTER(c_int))
    opus.opus_encoder_create.restype = c_void_p
    opus.opus_encoder_ctl.argtypes = (c_void_p, c_int)
    opus.opus_encoder_ctl.restype = c_int
    opus.opus_encode.argtypes = (c_void_p, POINTER(c_int16), c_int, POINTER(c_ubyte), c_int)
    opus.opus_encode.restype = c_int
    opus.opus_encoder_destroy.argtypes = (c_void_p,)
    opus.opus_encoder_destroy.restype = None
    opus.opus_decoder_create.argtypes = (c_int, c_int, POINTER(c_int))
    opus.opus_decoder_create.restype = c_void_p
    opus.opus_decode.argtypes = (c_void_p, POINTER(c_ubyte), c_int, POINTER(c_int16), c_int, c_int)
    opus.opus_decode.restype = c_int
    opus.opus_decoder_destroy.argtypes = (c_void_p,)
    opus.opus_decoder_destroy.restype = None
    return opus


def source(frequency, count):
    opus = library()
    error = c_int()
    encoder = opus.opus_encoder_create(CLOCK, 1, 2049, byref(error))  # OPUS_APPLICATION_AUDIO
    if not encoder or error.value:
        raise ValueError(f"Falha ao iniciar encoder Opus: {error.value}")
    try:
        for request, value in ((4002, 32_000), (4006, 0), (4016, 0)):  # Bitrate, VBR, DTX.
            if status := opus.opus_encoder_ctl(encoder, request, c_int(value)):
                raise ValueError(f"Falha ao configurar encoder Opus: {status}")
        # Ambos os tons completam um número inteiro de ciclos a cada 100 ms.
        samples = [round(8000 * sin(2*pi*frequency*i/CLOCK)) for i in range(5*SAMPLES)]
        blocks = [(c_int16*SAMPLES)(*samples[i:i + SAMPLES]) for i in range(0, len(samples), SAMPLES)]
        packet = (c_ubyte * BYTES)()
        for index in range(count):
            size = opus.opus_encode(encoder, blocks[index % len(blocks)], SAMPLES, packet, BYTES)
            if size != BYTES:
                raise ValueError(f"Encoder Opus produziu {size} bytes, esperados {BYTES}")
            yield bytes(packet)
    finally:
        opus.opus_encoder_destroy(encoder)


def prepare_source(directory, endpoint, frequency, count, *, initial_timestamp=0):
    records = list(source(frequency, count))
    (directory / f"{endpoint}.opus").write_bytes(b"".join(records))
    port = 21000 if endpoint == "uac" else 22000
    ssrc = 1 if endpoint == "uac" else 2
    text = []
    for index, payload in enumerate(records):
        timestamp = (initial_timestamp + SAMPLES * index) % (1 << 32)
        header = struct.pack("!BBHII", 0x80, PT | (0x80 if index == 0 else 0), index, timestamp, ssrc)
        seconds, milliseconds = divmod(index * 20, 1000)
        text.append(f"{seconds}.{milliseconds:03d}000\n000000 {(header + payload).hex(' ')}\n")
    subprocess.run(["text2pcap", "-q", "-F", "pcap", "-t", "%s.%f", "-u", f"{port},20000",
                    "-", str(directory / f"{endpoint}-rtp.pcap")],
                   input="\n".join(text).encode("ascii"), check=True, timeout=10)


def verify_opus_audio(path, leg, count):
    opus = library()
    error = c_int()
    decoder = opus.opus_decoder_create(8000, 1, byref(error))
    if not decoder or error.value:
        raise ValueError(f"Falha ao iniciar decoder Opus: {error.value}")
    try:
        samples = (c_int16 * 160)()
        window = bytearray()
        good = 0
        total = 0
        with Path(path).open("rb") as stream:
            for _ in range(count):
                block = stream.read(BYTES)
                if len(block) != BYTES:
                    raise ValueError(f"Pacote Opus truncado em {leg.name}")
                packet = (c_ubyte * BYTES).from_buffer_copy(block)
                size = opus.opus_decode(decoder, packet, BYTES, samples, len(samples), 0)
                if size != len(samples):
                    raise ValueError(f"Decoder Opus retornou {size} amostras em {leg.name}")
                window.extend(struct.pack("<160h", *samples))
                if len(window) == 2 * TONE_WINDOW:
                    total += 1
                    good += tone_is_present(window, leg.tone)
                    window.clear()
            if stream.read(1) or window:
                raise ValueError(f"Duração do áudio Opus diverge em {leg.name}")
        if good < ceil(total * MIN_TONE_FRACTION):
            raise ValueError(f"Tom de {leg.tone} Hz insuficiente em {leg.name}: {good}/{total} janelas")
        return good, total
    finally:
        opus.opus_decoder_destroy(decoder)
