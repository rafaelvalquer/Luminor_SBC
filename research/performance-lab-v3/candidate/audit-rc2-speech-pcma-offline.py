import ctypes as c
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
import sys

library = Path(sys.argv[1])
encoded = Path(sys.argv[2]).read_bytes()
if sha256(encoded).hexdigest() != "d84707f650e164e7a20b1ea084a8c0dc139c8683f1e3e34d31bbd2a31fa0be7b":
    raise ValueError("Fixture G.729 divergente")
if len(encoded) != 8880:
    raise ValueError("Esperados 888 quadros G.729 de 10 bytes")
decoder = c.CDLL(str(library))
decoder.initBcg729DecoderChannel.restype = c.c_void_p
decoder.initBcg729DecoderChannel.argtypes = ()
decoder.bcg729Decoder.argtypes = (
    c.c_void_p, c.POINTER(c.c_uint8), c.c_uint8, c.c_uint8, c.c_uint8, c.c_uint8, c.POINTER(c.c_int16),
)
decoder.bcg729Decoder.restype = None
decoder.closeBcg729DecoderChannel.argtypes = (c.c_void_p,)
decoder.closeBcg729DecoderChannel.restype = None
state = decoder.initBcg729DecoderChannel()
if not state:
    raise ValueError("Decoder RC.2 não inicializou")
pcm = bytearray()
samples = (c.c_int16 * 80)()
try:
    for i in range(0, len(encoded), 10):
        payload = (c.c_uint8 * 10).from_buffer_copy(encoded[i:i+10])
        decoder.bcg729Decoder(state, payload, 10, 0, 0, 0, samples)
        pcm.extend(struct.pack("<80h", *samples))
finally:
    decoder.closeBcg729DecoderChannel(state)
alaw = subprocess.run(["ffmpeg","-v","error","-f","s16le","-ar","8000","-ac","1","-i","pipe:0",
                       "-c:a","pcm_alaw","-f","alaw","pipe:1"], input=pcm, capture_output=True, check=True).stdout
if len(alaw) != 71040:
    raise ValueError("Tamanho PCMA inesperado")
print(sha256(library.read_bytes()).hexdigest(), sha256(pcm).hexdigest(), sha256(alaw).hexdigest())
