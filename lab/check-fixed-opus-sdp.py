#!/usr/bin/env python3
"""Exercise the negotiated-v3 SDP predicate with the real OpenSIPS parser on loopback."""

import argparse
from pathlib import Path
import socket
import subprocess
from tempfile import TemporaryDirectory
import time


def check(binary, modules, *, fixed_g722=False):
    with TemporaryDirectory() as folder, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
        root = Path(folder)
        client.bind(("127.0.0.1", 0))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        config = root / "opensips.cfg"
        config.write_text(f'''
socket=udp:127.0.0.1:{port}
udp_workers=1
stderror_enabled=yes
mpath="{modules}"
loadmodule "proto_udp.so"
loadmodule "signaling.so"
loadmodule "sl.so"
loadmodule "tm.so"
loadmodule "sipmsgops.so"
loadmodule "b2b_entities.so"
loadmodule "b2b_logic.so"
modparam("b2b_entities", "db_mode", 0)
modparam("b2b_logic", "db_mode", 0)
route {{
    if ($si != "127.0.0.1" || !is_method("OPTIONS")) {{ exit; }}
    if (has_body("application/sdp") && b2b_has_fixed_audio_codec($rU)) {{
        send_reply(200, "OK");
    }} else {{
        send_reply(488, "Unsupported");
    }}
}}
''', encoding="utf-8")
        command = [binary, "-f", str(config), "-m", "32", "-M", "8"]
        subprocess.run([*command, "-C"], check=True)
        cases = [
            ("PCMA", "audio 6020 RTP/AVP 8", [], 200),
            ("PCMA", "audio 6020 RTP/AVP 8", ["8 pcma/8000/1"], 200),
            ("PCMA", "audio 6020 RTP/AVP 115", ["115 PCMA/8000"], 488),
            ("PCMA", "audio 6020 RTP/AVP 8", ["8 PCMA/16000"], 488),
            ("PCMA", "audio 6020 RTP/AVP 8", ["8 PCMA/8000/2"], 488),
            ("PCMA", "audio 6020 RTP/AVP 0", ["8 PCMA/8000"], 488),
            ("opus", "audio 6020 RTP/AVP 8 96", ["96 OPUS/48000/2"], 200),
            ("opus", "audio 6020 RTP/AVP 127", ["127 opus/48000/2"], 200),
            ("opus", "audio 6020 RTP/AVP 111", ["111 opus/8000/2"], 488),
            ("opus", "audio 6020 RTP/AVP 111", ["111 opus/48000"], 488),
            ("opus", "audio 6020 RTP/AVP 111", ["111 opus/48000/1"], 488),
            ("opus", "audio 6020 RTP/AVP 111", ["110 opus/48000/2"], 488),
            ("opus", "audio 6020 RTP/AVP 95", ["95 opus/48000/2"], 488),
            ("opus", "audio 6020 RTP/AVP 128", ["128 opus/48000/2"], 488),
            ("opus", "audio 6020 RTP/AVP 111", [], 488),
            ("opus", "audio 6020 RTP/AVP 111", ["111 PCMA/8000", "111 opus/48000/2"], 488),
            ("opus", "audio 0 RTP/AVP 111", ["111 opus/48000/2"], 488),
            ("opus", "video 6020 RTP/AVP 111", ["111 opus/48000/2"], 488),
            ("opus", "audio 6020 RTP/SAVP 111", ["111 opus/48000/2"], 488),
            ("opus", "audio 6020 RTP/AVP 111", ["111 opus/48000/2\r\nm=audio 6030 RTP/AVP 8"], 488),
        ]
        if fixed_g722:
            cases.extend([
                ("G722", "audio 6020 RTP/AVP 9", [], 200),
                ("G722", "audio 6020 RTP/AVP 8 9", ["9 g722/8000/1"], 200),
                ("G722", "audio 6020 RTP/AVP 9", ["9 G722/16000"], 488),
                ("G722", "audio 6020 RTP/AVP 9", ["9 G722/8000/2"], 488),
                ("G722", "audio 6020 RTP/AVP 99", ["99 G722/8000"], 488),
                ("G722", "audio 6020 RTP/AVP 9", ["9 G722/8000", "9 G722/8000"], 488),
                ("PCMU", "audio 6020 RTP/AVP 0", [], 200),
                ("PCMU", "audio 6020 RTP/AVP 0", ["0 PCMU/8000/1"], 200),
                ("PCMU", "audio 6020 RTP/AVP 0", ["0 PCMA/8000"], 488),
            ])
        log = root / "opensips.log"
        with log.open("wb") as output:
            server = subprocess.Popen([*command, "-F"], stdout=output, stderr=output)
            try:
                for i, (codec, media, mappings, expected) in enumerate(cases):
                    if server.poll() is not None:
                        raise RuntimeError(log.read_text(errors="replace"))
                    body = "\r\n".join(["v=0", "o=- 1 1 IN IP4 127.0.0.1", "s=-", "c=IN IP4 127.0.0.1",
                                         "t=0 0", f"m={media}", *(f"a=rtpmap:{item}" for item in mappings), ""])
                    uri = f"sip:{codec}@127.0.0.1:{port}"
                    sip = "\r\n".join([f"OPTIONS {uri} SIP/2.0",
                        f"Via: SIP/2.0/UDP 127.0.0.1:{client.getsockname()[1]};branch=z9hG4bK-v3-{i}",
                        "From: <sip:lab@localhost>;tag=local", f"To: <{uri}>", f"Call-ID: v3-{i}@localhost",
                        "CSeq: 1 OPTIONS", "Max-Forwards: 1", "Content-Type: application/sdp",
                        f"Content-Length: {len(body)}", "", body]).encode("ascii")
                    client.settimeout(0.25)
                    deadline = time.monotonic() + 5
                    while True:
                        client.sendto(sip, ("127.0.0.1", port))
                        try:
                            response = client.recv(4096)
                            break
                        except TimeoutError:
                            if server.poll() is not None or time.monotonic() >= deadline:
                                raise RuntimeError(log.read_text(errors="replace"))
                    assert int(response.split()[1]) == expected, (codec, media, mappings, response)
            finally:
                if server.poll() is None:
                    server.terminate()
                server.wait(timeout=10)
        print(f"{len(cases)} SDP cases passed")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("binary", type=Path)
    parser.add_argument("modules", type=Path)
    parser.add_argument("--fixed-g722", action="store_true", help="test static G.722 and PCMU in the lab build")
    args = parser.parse_args()
    check(args.binary.resolve(), args.modules.resolve(), fixed_g722=args.fixed_g722)
