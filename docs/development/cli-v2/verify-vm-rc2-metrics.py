"""Exercise the two verified RC.2 listeners with independent loopback RTP."""

import json
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import time

from rtpengine_ng import exchange


FRAMES = 200
HOST = "127.0.0.1"
ENGINES = {"standard": (22230, range(30000, 30100)), "luminor_optimized": (22231, range(30100, 30200))}
CHAINS = {("PCMA", "G729"): 160, ("G729", "PCMA"): 20}


def read_report(cli):
    raw = subprocess.check_output([cli, "--json", "media", "status", "--rc2"], timeout=10)
    return {row["instance"]["engine"]: row for row in json.loads(raw)["media"]["rc2_observations"]}


def counters(row):
    assert row["instance"]["status"] == "ready" and row["instance"]["startup_verified"], row
    assert row["instance"]["version"] == "1.0.0-rc.2", row
    return row["statistics"]["sessions"], row["runtime"]["transcoding_chains"]


def check_chains(rows, active):
    check = set()
    for row in rows:
        left, right = ("/".join(row[k].split("/")[:2]) for k in ("source", "destination"))
        assert left.endswith("/8000") and right.endswith("/8000"), row
        pair = (left.split("/")[0], right.split("/")[0])
        assert pair in CHAINS and pair not in check, row
        check.add(pair)
        packets = row["input_packets"]
        if active:
            assert row["active_contexts"] == 1 and 0 < packets <= FRAMES, row
        else:
            assert (row["active_contexts"], packets, row["input_bytes"], row["pcm_samples"]) == (
                0, FRAMES, FRAMES * CHAINS[pair], FRAMES * 160
            ), row
    assert check == set(CHAINS), rows


def send_ng(port, command, **values):
    result = exchange({"command": command, **values}, port=port)
    assert result.get("result") == "ok", (command, result.get("result"))
    return result


def describe(peer, payload):
    port = peer.getsockname()[1]
    name = "PCMA" if payload == 8 else "G729"
    sdp = (f"v=0\r\no=- 1 1 IN IP4 {HOST}\r\ns=RC2 metrics\r\nc=IN IP4 {HOST}\r\nt=0 0\r\n"
           f"m=audio {port} RTP/AVP {payload}\r\na=rtpmap:{payload} {name}/8000\r\n"
           "a=ptime:20\r\na=sendrecv\r\n")
    return sdp if payload == 8 else sdp + "a=fmtp:18 annexb=no\r\n"


def relay_address(reply, payload, port_range):
    sdp = reply["sdp"]
    assert re.search(r"^c=IN IP4 127\.0\.0\.1\r?$", sdp, re.MULTILINE)
    match = re.search(r"^m=audio (\d+) RTP/AVP ([0-9 ]+)\r?$", sdp, re.MULTILINE)
    assert match and str(payload) in match[2].split(), sdp
    assert str(18 if payload == 8 else 8) not in match[2].split(), sdp
    port = int(match[1])
    assert port in port_range, port
    return HOST, port


def send_rtp(peer, dest, sequence, payload, ssrc, raw):
    packet = struct.pack("!BBHII", 0x80, payload, sequence, sequence * 160, ssrc)
    peer.sendto(packet + raw, dest)


def receive_audio(peer, source, payload, frame_size):
    audio = bytearray()
    for index in range(FRAMES):
        packet, address = peer.recvfrom(2048)
        first, second, seq, ts, ssrc = struct.unpack("!BBHII", packet[:12])
        assert address == source and first == 0x80 and second & 127 == payload
        assert len(packet) == 12 + frame_size, len(packet)
        if index == 0:
            base_seq, base_ts, base_ssrc = seq, ts, ssrc
        assert ssrc == base_ssrc and seq == (base_seq + index) % 2**16 and ts == (base_ts + index * 160) % 2**32
        audio.extend(packet[12:])
    return bytes(audio)


def verify_engine(cli, wav_dir, engine, other, tones):
    port, port_range = ENGINES[engine]
    before = read_report(cli)
    assert counters(before[engine]) == (0, []), before
    inactive = counters(before[other])
    assert inactive[0] == 0 and all(row["active_contexts"] == 0 for row in inactive[1])
    call = {"call-id": "cli-rc2-" + engine, "from-tag": "left"}

    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as left, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as right:
        for peer in (left, right):
            peer.bind((HOST, 0))
            peer.settimeout(2)
            peer.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1 << 18)
        offer = send_ng(port, "offer", **call, sdp=describe(left, 8),
                        codec={"mask": ["PCMA"], "transcode": ["G729"]})
        try:
            answer = send_ng(port, "answer", **call, sdp=describe(right, 18), **{"to-tag": "right"})
            left_dest = relay_address(answer, 8, port_range)
            right_dest = relay_address(offer, 18, port_range)
            assert left_dest != right_dest
            for frame in range(FRAMES):
                send_rtp(left, left_dest, frame + 1, 8, 11, tones[0][frame * 160:(frame + 1) * 160])
                send_rtp(right, right_dest, frame + 1, 18, 12, tones[1][frame * 20:(frame + 1) * 20])
                time.sleep(0.02)
            audio = (receive_audio(left, left_dest, 8, 160), receive_audio(right, right_dest, 18, 20))
            during = read_report(cli)
            sessions, active = counters(during[engine])
            assert sessions == 1
            check_chains(active, True)
            assert counters(during[other]) == inactive
        finally:
            send_ng(port, "delete", **call)

    after = read_report(cli)
    sessions, final = counters(after[engine])
    assert sessions == 0
    check_chains(final, False)
    assert counters(after[other]) == inactive
    waves = []
    for extension, raw in zip(("alaw", "g729"), audio, strict=True):
        track = wav_dir / f"{engine}.{extension}"
        wave = track.with_suffix(f".{extension}.wav")
        track.write_bytes(raw)
        args = ["-ar", "8000", "-ac", "1"] if extension == "alaw" else []
        subprocess.run(["ffmpeg", "-v", "error", "-f", extension, *args, "-i", track, "-c:a", "pcm_s16le", wave],
                       check=True, timeout=12)
        waves.append(wave)
    subprocess.run([sys.executable, str(Path(__file__).parent / "sip/check-pcma-tones.py"), *waves],
                   check=True, timeout=10)
    print(f"PASS 12.4 {engine}: 200 pacotes e áudio por perna, contextos liberados e outra instância preservada")
    return audio


def require_disposable_guest():
    marker = Path("/etc/luminor-cli-vm-fixture")
    if not marker.is_file() or marker.read_text().strip() != "luminor-cli-v2":
        raise SystemExit("RC.2 fixture requires the disposable CLI guest")
    qemu = subprocess.run(["systemd-detect-virt", "--vm"], capture_output=True, text=True, timeout=5)
    links = subprocess.check_output(["ip", "-o", "link", "show"], text=True, timeout=5).splitlines()
    if qemu.stdout.strip() != "qemu" or len(links) != 1 or links[0].split(": ")[1] != "lo":
        raise SystemExit("RC.2 fixture requires QEMU with loopback only")
    for family in ("-4", "-6"):
        if subprocess.check_output(["ip", family, "route", "show", "default"], text=True, timeout=5).strip():
            raise SystemExit("RC.2 fixture requires no default route")


if __name__ == "__main__":
    require_disposable_guest()
    cli, tone_dir = sys.argv[1:]
    path = Path(tone_dir)
    tones = ((path / "reference.alaw").read_bytes(), (path / "reference.g729").read_bytes())
    assert (len(tones[0]), len(tones[1])) == (FRAMES * 160, FRAMES * 20)
    reference = verify_engine(cli, path, "standard", "luminor_optimized", tones)
    optimized = verify_engine(cli, path, "luminor_optimized", "standard", tones)
    assert reference == optimized, "RC.2 media output differs across variants"
    print("PASS 12.4: payloads PCMA e G.729 idênticos entre Standard e Luminor Optimized")
