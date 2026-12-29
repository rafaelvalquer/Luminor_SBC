"""Offsets ELF validados para observar rtpstream_play por SHA-256 do SIPp."""

from hashlib import file_digest

PLAYBACK_OFFSETS = {
    "d903da291250c18eaad8ae3f06bc2783797c00af65c5a7f8024aa70264ff58a8": "72cc0",
    "ef2e158727f8b197a24c2bde93a9bfd333bddab8876a9d11538ef28f0a8ef4a5": "23bba0",
}


def playback_offset(binary):
    with binary.open("rb") as stream:
        digest = file_digest(stream, "sha256").hexdigest()
    if digest not in PLAYBACK_OFFSETS:
        raise ValueError("SHA-256 do SIPp sem offset validado para a sonda.")
    return PLAYBACK_OFFSETS[digest]
