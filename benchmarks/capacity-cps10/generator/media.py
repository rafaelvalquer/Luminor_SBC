"""Fixtures de voz sintéticas para a campanha CAPS 10 (sem dados privados no Git)."""
from __future__ import annotations

from ctypes import CDLL, POINTER, byref, c_int16, c_uint8, c_void_p
from hashlib import file_digest
import math
from pathlib import Path

SAMPLE_RATE = 8000
FRAME_SAMPLES_PCM = 160          # 20 ms a 8 kHz (G.711)
FRAME_SAMPLES_G729_10MS = 80     # 10 ms a 8 kHz (G.729 sem Annex B)


def decode_alaw(code: int) -> int:
    value = code ^ 0x55
    nibble = (value & 15) << 4
    segment = (value >> 4) & 7
    magnitude = nibble + 8 if not segment else (nibble + 264) << (segment - 1)
    return magnitude if value & 128 else -magnitude


def decode_ulaw(code: int) -> int:
    value = ~code & 0xFF
    sign = value & 0x80
    exponent = (value >> 4) & 7
    mantissa = value & 0x0F
    sample = (((mantissa << 3) + 0x84) << exponent) - 0x84
    return -sample if sign else sample


DECODE = {"PCMA": [decode_alaw(c) for c in range(256)],
          "PCMU": [decode_ulaw(c) for c in range(256)]}


def _encode_cycle(codec: str, frequency: int) -> bytes:
    """Codifica um ciclo exato da senoide (440 Hz: 200 amostras; 880 Hz: 100)."""
    levels = DECODE[codec]
    # Ciclo exato: 440 Hz repete a cada 200 amostras; 880 Hz a cada 100.
    samples = 200 if frequency == 440 else 100
    if (frequency * samples) % SAMPLE_RATE:
        raise ValueError("frequência sem ciclo inteiro no período escolhido")
    result = bytearray()
    cache: dict[int, int] = {}
    for pos in range(samples):
        value = round(4000 * math.sin(math.tau * frequency * pos / SAMPLE_RATE))
        code = cache.get(value)
        if code is None:
            code = min(range(256), key=lambda c: abs(levels[c] - value))
            cache[value] = code
        result.append(code)
    return bytes(result)


def ensure_g711(path: Path, codec: str, frequency: int, seconds: float) -> Path:
    """Gera (ou reutiliza) fixture G.711 com duração suficiente para a chamada."""
    if codec not in DECODE:
        raise ValueError(f"codec G.711 desconhecido: {codec}")
    needed = int(math.ceil(seconds * SAMPLE_RATE))
    needed = ((needed + FRAME_SAMPLES_PCM - 1) // FRAME_SAMPLES_PCM) * FRAME_SAMPLES_PCM
    if path.exists():
        if path.stat().st_size >= needed:
            return path
        path.unlink()
    cycle = _encode_cycle(codec, frequency)
    repeats, tail = divmod(needed, len(cycle))
    data = cycle * repeats + cycle[:tail]
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    tmp.replace(path)
    return path


def _g729_encoder(library_path: Path):
    library = CDLL(str(library_path))
    library.initBcg729EncoderChannel.argtypes = (c_uint8,)
    library.initBcg729EncoderChannel.restype = c_void_p
    library.bcg729Encoder.argtypes = (c_void_p, POINTER(c_int16), POINTER(c_uint8), POINTER(c_uint8))
    library.bcg729Encoder.restype = None
    library.closeBcg729EncoderChannel.argtypes = (c_void_p,)
    library.closeBcg729EncoderChannel.restype = None
    return library


def ensure_g729(path: Path, library_path: Path, frequency: int, seconds: float,
                *, exact_rtp_packets: int | None = None) -> Path:
    """Gera G.729 sem Annex B (10 bytes/10 ms) com o encoder bcg729 informado."""
    # O SIPp empacota 2 quadros de 10 ms por datagrama de 20 ms; o arquivo
    # ganha um datagrama de folga no ensaio de fluxo contínuo.
    if exact_rtp_packets is not None and exact_rtp_packets <= 0:
        raise ValueError("a fixture G.729 precisa de pelo menos um pacote")
    frames = int(math.ceil(seconds * 100)) + 2 if exact_rtp_packets is None else 2 * exact_rtp_packets
    needed = frames * 10
    if path.exists():
        size_bytes = path.stat().st_size
        if exact_rtp_packets is not None and size_bytes != needed:
            raise ValueError("fixture G.729 existente com duração divergente; use uma saída nova")
        if size_bytes >= needed:
            return path
        path.unlink()
    library = _g729_encoder(library_path)
    channel = library.initBcg729EncoderChannel(0)
    if not channel:
        raise RuntimeError("encoder G.729 indisponível")
    radians = math.tau * frequency / SAMPLE_RATE
    samples_buffer = (c_int16 * FRAME_SAMPLES_G729_10MS)()
    output = (c_uint8 * 10)()
    size = c_uint8()
    data = bytearray()
    try:
        for frame in range(frames):
            first = frame * FRAME_SAMPLES_G729_10MS
            samples_buffer[:] = [round(4000 * math.sin(radians * (first + i)))
                                 for i in range(FRAME_SAMPLES_G729_10MS)]
            library.bcg729Encoder(channel, samples_buffer, output, byref(size))
            if size.value != 10:
                raise RuntimeError("encoder G.729 devolveu quadro fora do perfil sem Annex B")
            data.extend(output)
    finally:
        library.closeBcg729EncoderChannel(channel)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(bytes(data))
    tmp.replace(path)
    return path


def prepare_fixtures(directory: Path, uac_codec: str, uas_codec: str, seconds: float,
                     g729_library: Path | None = None, *, exact_rtp_packets: int | None = None) -> dict[str, dict[str, object]]:
    """Prepara fixtures dos dois endpoints e retorna metadados verificáveis."""
    directory.mkdir(parents=True, exist_ok=True)
    result: dict[str, dict[str, object]] = {}
    for endpoint, codec, frequency in (("uac", uac_codec, 440), ("uas", uas_codec, 880)):
        if codec in ("PCMA", "PCMU"):
            suffix = "alaw" if codec == "PCMA" else "mulaw"
            path = ensure_g711(directory / f"{endpoint}.{suffix}", codec, frequency, seconds)
        elif codec == "G729":
            if g729_library is None:
                raise ValueError("fixture G.729 exige biblioteca codificadora")
            path = ensure_g729(directory / f"{endpoint}.g729", g729_library, frequency, seconds,
                               exact_rtp_packets=exact_rtp_packets)
        else:
            raise ValueError(f"codec sem fixture: {codec}")
        with path.open("rb") as stream:
            digest = file_digest(stream, "sha256").hexdigest()
        result[endpoint] = {
            "codec": codec, "frequency_hz": frequency, "file": path.name,
            "bytes": path.stat().st_size, "sha256": digest,
        }
    return result
