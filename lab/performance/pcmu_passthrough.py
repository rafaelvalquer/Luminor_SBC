"""Prepare e verifique uma chamada PCMU bidirecional em Bridge Userspace."""
import argparse
from contextlib import ExitStack
from hashlib import file_digest
import json
from pathlib import Path
import re
import subprocess
import tempfile

from hold_rtp import tone_frames
from hold_sip import SBC, UAC, UAS, joint_window, verify as verify_sip
from rc2_report import sdp_ports
from rc2_routed_media import Leg, Stream, media_packets, verify_audio

ROOT = Path(__file__).resolve().parents[2]
SECONDS = 4
FRAMES = SECONDS * 50
WINDOW = 2
PAYLOAD_TYPE = 0
PAYLOAD_BYTES = 160
SPECS = {
    (UAC, SBC): Leg("uac_sbc", PAYLOAD_TYPE, PAYLOAD_BYTES, "mulaw", 440, False),
    (SBC, UAS): Leg("sbc_uas", PAYLOAD_TYPE, PAYLOAD_BYTES, "mulaw", 440, True),
    (UAS, SBC): Leg("uas_sbc", PAYLOAD_TYPE, PAYLOAD_BYTES, "mulaw", 880, False),
    (SBC, UAC): Leg("sbc_uac", PAYLOAD_TYPE, PAYLOAD_BYTES, "mulaw", 880, True),
}


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def render_fixture(template, endpoint):
    replacements = {
        "RTP/AVP 8": "RTP/AVP 0",
        "a=rtpmap:8 PCMA/8000": "a=rtpmap:0 PCMU/8000",
        f'{endpoint}.alaw,1,8"': f'{endpoint}.mulaw,1,0,PCMU/8000"',
    }
    for old, new in replacements.items():
        if template.count(old) != 1:
            raise ValueError(f"Fixture P0 sem a âncora única {old}")
        template = template.replace(old, new)
    return template.replace("PCMA", "PCMU")


def prepare(directory):
    for endpoint, frequency in (("uac", 440), ("uas", 880)):
        template = (ROOT / "lab" / "sipp" / f"p0-{endpoint}.xml").read_text(encoding="utf-8")
        with (directory / f"{endpoint}.xml").open("x", encoding="utf-8", newline="\n") as output:
            output.write(render_fixture(template, endpoint))
        samples = b"".join(tone_frames(frequency)) * (SECONDS * 10)
        with (directory / f"{endpoint}.mulaw").open("xb") as output:
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "alaw", "-ar", "8000",
                            "-ac", "1", "-i", "pipe:0", "-c:a", "pcm_mulaw", "-f", "mulaw", "pipe:1"],
                           input=samples, stdout=output, check=True, timeout=10)


def verify_media(capture, ports, window, fixtures, directory):
    result = {}
    with tempfile.TemporaryDirectory(dir=directory, prefix="pcmu-") as temp, ExitStack() as files:
        streams = {}
        for arrival, pair, key, seq, ts, ssrc, media in media_packets(capture, SPECS, ports, ethernet=True):
            spec = SPECS[pair]
            if pair not in streams:
                output = Path(temp) / (spec.name + ".mulaw") if spec.output else None
                sink = files.enter_context(output.open("xb")) if output else None
                streams[pair] = key, Stream(seq, ts, ssrc, FRAMES, sink), output
            expected_port, stream, _ = streams[pair]
            if key != expected_port:
                raise ValueError(f"Mais de um fluxo RTP em {spec.name}")
            stream.add(seq, ts, ssrc, media, arrival, window[0] <= arrival < window[1])
        if set(streams) != set(SPECS):
            raise ValueError("Faltou uma das quatro pernas RTP")
        for pair, (key, stream, output) in streams.items():
            spec = SPECS[pair]
            proof = stream.finish(window)
            if proof["payload_sha256"] != fixtures[spec.tone]:
                raise ValueError(f"Payload PCMU diverge da fonte em {spec.name}")
            proof["portas"] = key
            if output:
                good, total = verify_audio(output, spec, SECONDS)
                proof["janelas_tom_validas"], proof["janelas_tom_total"] = good, total
            result[spec.name] = proof
    return result


def verify_ng_snapshot(path):
    proof = json.loads(path.read_bytes())
    if (proof["sessoes"]["result"] != "ok" or proof["sessoes"]["calls"] != []
            or proof["sessoes"]["limit_reached"] or proof["transcoders"] not in ([], {})):
        raise ValueError("RTPengine registrou sessões residuais ou transcoding")


def validate(directory):
    capture = directory / "call.pcap"
    log = (directory / "capture.log").read_text(encoding="utf-8")
    if not re.search(r"(?m)^0 packets dropped by kernel$", log):
        raise ValueError("Captura não comprovou zero descartes")
    for stage in ("before", "after"):
        verify_ng_snapshot(directory / f"ng-{stage}.json")
    sip = joint_window(verify_sip(capture, 1, WINDOW), verify_sip(capture, 1, WINDOW, "uas"), WINDOW)
    ports = sdp_ports(capture, PAYLOAD_TYPE, 1, egress_pt=PAYLOAD_TYPE)
    fixtures = {}
    for endpoint, tone in (("uac", 440), ("uas", 880)):
        path = directory / f"{endpoint}.mulaw"
        if path.stat().st_size != FRAMES * PAYLOAD_BYTES:
            raise ValueError(f"Duração da fixture PCMU diverge em {endpoint}")
        fixtures[tone] = digest(path)
    if len(set(fixtures.values())) != 2:
        raise ValueError("As fontes PCMU devem conter tons distintos")
    with capture.open("rb", buffering=1024 * 1024) as source:
        media = verify_media(source, ports, (sip["window_start_ns"], sip["window_end_ns"]), fixtures, directory)
    artifacts = ("call.pcap", "capture.log", "runtime.index", "uac.xml", "uas.xml", "uac.mulaw", "uas.mulaw",
                 "ng-before.json", "ng-after.json", "afinidade.txt")
    return {"status": "PASS_FUNCIONAL", "modo": "bridge-userspace", "codec": "PCMU", "pt": PAYLOAD_TYPE,
            "sip": sip, "rtp": media, "transcoders": 0, "sessoes_residuais": 0,
            "sha256": {name: digest(directory / name) for name in artifacts}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("acao", choices=("prepare", "verify"))
    parser.add_argument("diretorio", type=Path)
    args = parser.parse_args()
    try:
        if args.acao == "prepare":
            prepare(args.diretorio)
        else:
            print(json.dumps(validate(args.diretorio), indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Falha na prova PCMU: {exc}\n")


if __name__ == "__main__":
    main()
