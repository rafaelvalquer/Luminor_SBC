"""Verify both decoded audio directions of the P0 single-call scenario."""

import argparse
import math
import struct
import wave


SAMPLE_RATE = 8000
WINDOW = SAMPLE_RATE // 5


def tone_fraction(samples, frequency, energy):
    angle = 2 * math.pi * frequency / SAMPLE_RATE
    real = sum(sample * math.cos(angle * index) for index, sample in enumerate(samples))
    imag = sum(sample * math.sin(angle * index) for index, sample in enumerate(samples))
    return 2 * (real**2 + imag**2) / (len(samples) * energy)


def verify(path, frequency, silence_tail=False):
    with wave.open(path, "rb") as audio:
        if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate()) != (1, 2, SAMPLE_RATE):
            raise ValueError("expected mono 8000 Hz PCM signed 16-bit WAV")
        duration = audio.getnframes() / SAMPLE_RATE
        maximum = 4.28 if silence_tail else 4.2
        if not 3.6 <= duration <= maximum:
            raise ValueError(f"expected 3.6–{maximum} s of audio, got {duration:.2f} s")
        raw = audio.readframes(audio.getnframes())
    samples = [value for (value,) in struct.iter_unpack("<h", raw)]
    if silence_tail:
        tail = samples[4 * SAMPLE_RATE:]
        if not tail or max(map(abs, tail)) > 16:
            raise ValueError("expected only PCMA silence after the four-second reference tone")
        samples = samples[:4 * SAMPLE_RATE]
    window_count = len(samples) // WINDOW
    passed = 0
    for index in range(window_count):
        segment = samples[index * WINDOW : (index + 1) * WINDOW]
        mean = sum(segment) / WINDOW
        centered = [sample - mean for sample in segment]
        energy = sum(sample**2 for sample in centered)
        if energy >= WINDOW * 100**2 and tone_fraction(centered, frequency, energy) >= 0.8:
            passed += 1
    if passed < math.ceil(window_count * 0.9):
        raise ValueError(f"{frequency} Hz present in only {passed}/{window_count} windows")
    return f"{duration:.2f} s, {frequency} Hz in {passed}/{window_count} windows"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("uac_wav", help="WAV received by UAC (880 Hz)")
    parser.add_argument("uas_wav", help="WAV received by UAS (440 Hz)")
    parser.add_argument("--silence-tail", choices=("UAC", "UAS"))
    args = parser.parse_args()
    failed = False
    for endpoint, path, frequency in (("UAC", args.uac_wav, 880), ("UAS", args.uas_wav, 440)):
        try:
            print(f"{endpoint}: PASS {verify(path, frequency, endpoint == args.silence_tail)}")
        except (OSError, EOFError, ValueError, wave.Error) as exc:
            failed = True
            print(f"{endpoint}: FAIL {exc}")
    return int(failed)


if __name__ == "__main__":
    raise SystemExit(main())
