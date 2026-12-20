"""Prepare e verifique uma chamada PCMU, G.729 ou G.722 bidirecional em Bridge Userspace.

Para G.729, use uac.g729 (440 Hz) e uas.g729 (880 Hz) com 4.000 bytes cada:
400 quadros de voz de 10 ms e 10 bytes, sem Annex B (DTX/SID).
O manifesto fixtures-g729.json declara encoder_sha256 (ELF libbcg729 RC.2
pareado) e sha256, um mapa dos nomes uac.g729 e uas.g729 para seus hashes.
"""
import argparse
from contextlib import ExitStack
from hashlib import file_digest, sha256
import json
from math import ceil
from pathlib import Path
import re
import subprocess
import tempfile

from hold_rtp import tone_frames
from hold_sip import SBC, UAC, UAS, joint_window, verify as verify_sip
from rc2_report import sdp_ports
from rc2_routed_media import MIN_TONE_FRACTION, TONE_WINDOW, Leg, Stream, media_packets, tone_is_present, verify_audio
from rc2_runner import LIBRARY

ROOT = Path(__file__).resolve().parents[2]
SECONDS = 4
FRAMES = SECONDS * 50
WINDOW = 2
PROFILES = {"PCMU": (0, 160, "mulaw"), "G729": (18, 20, "g729"), "G722": (9, 160, "g722")}
ENDPOINTS = {"uac": 440, "uas": 880}
G729_MANIFEST = "fixtures-g729.json"


def specifications(codec):
    pt, size, suffix = PROFILES[codec]
    return {
        (UAC, SBC): Leg("uac_sbc", pt, size, suffix, ENDPOINTS["uac"], False),
        (SBC, UAS): Leg("sbc_uas", pt, size, suffix, ENDPOINTS["uac"], True),
        (UAS, SBC): Leg("uas_sbc", pt, size, suffix, ENDPOINTS["uas"], False),
        (SBC, UAC): Leg("sbc_uac", pt, size, suffix, ENDPOINTS["uas"], True),
    }


def digest(path):
    with path.open("rb") as source:
        return file_digest(source, "sha256").hexdigest()


def render_fixture(template, endpoint, codec="PCMU"):
    pt, _, suffix = PROFILES[codec]
    rtpmap = f"a=rtpmap:{pt} {codec}/8000"
    if codec == "G729":
        rtpmap += "\na=fmtp:18 annexb=no"
    if codec in {"G729", "G722"}:
        rtpmap += "\na=ptime:20"
    replacements = {
        "RTP/AVP 8": f"RTP/AVP {pt}",
        "a=rtpmap:8 PCMA/8000": rtpmap,
        f'{endpoint}.alaw,1,8"': f'{endpoint}.{suffix},1,{pt},{codec}/8000"',
    }
    for old, new in replacements.items():
        if template.count(old) != 1:
            raise ValueError(f"Fixture P0 sem a âncora única {old}")
        template = template.replace(old, new)
    return template.replace("PCMA", codec)


def load_g729(directory):
    manifest_bytes = (directory / G729_MANIFEST).read_bytes()
    manifest = json.loads(manifest_bytes)
    if not isinstance(manifest, dict) or manifest.get("encoder_sha256") not in LIBRARY.values():
        raise ValueError("ELF codificador G.729 diverge do manifesto RC.2 conhecido")
    names = {f"{endpoint}.g729" for endpoint in ENDPOINTS}
    hashes = manifest.get("sha256")
    if not isinstance(hashes, dict) or set(hashes) != names:
        raise ValueError("Manifesto deve registrar as duas fixtures G.729")
    fixtures = {}
    expected_size = FRAMES * PROFILES["G729"][1]
    for name in sorted(names):
        with (directory / name).open("rb") as source:
            frames = source.read(expected_size + 1)
        if len(frames) != expected_size:
            raise ValueError(f"Duração da fixture G.729 diverge em {name}")
        if sha256(frames).hexdigest() != hashes[name]:
            raise ValueError(f"Hash da fixture G.729 diverge em {name}")
        fixtures[name] = frames
    if len(set(fixtures.values())) != 2:
        raise ValueError("As fontes G.729 devem conter tons distintos")
    return {**fixtures, G729_MANIFEST: manifest_bytes}


def prepare(directory, codec="PCMU", g729_fixtures=None):
    if codec == "G729":
        if g729_fixtures is None:
            raise ValueError("Informe as fixtures G.729 privadas com manifesto")
        for name, content in load_g729(g729_fixtures).items():
            with (directory / name).open("xb") as output:
                output.write(content)
    for endpoint, frequency in ENDPOINTS.items():
        template = (ROOT / "lab" / "sipp" / f"p0-{endpoint}.xml").read_text(encoding="utf-8")
        with (directory / f"{endpoint}.xml").open("x", encoding="utf-8", newline="\n") as output:
            output.write(render_fixture(template, endpoint, codec))
        if codec == "PCMU":
            samples = b"".join(tone_frames(frequency)) * (SECONDS * 10)
            with (directory / f"{endpoint}.mulaw").open("xb") as output:
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "alaw", "-ar", "8000",
                                "-ac", "1", "-i", "pipe:0", "-c:a", "pcm_mulaw", "-f", "mulaw", "pipe:1"],
                               input=samples, stdout=output, check=True, timeout=10)
        elif codec == "G722":
            with (directory / f"{endpoint}.g722").open("xb") as output:
                subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                                f"sine=frequency={frequency}:sample_rate=16000:duration={SECONDS}",
                                "-ac", "1", "-c:a", "adpcm_g722", "-f", "g722", "pipe:1"],
                               stdout=output, check=True, timeout=10)


def verify_g722_audio(path, leg):
    # O demuxer G.722 lê áudio a 16 kHz. O relógio RTP de 8 kHz não configura o decoder.
    decoded = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "g722", "-i", str(path),
                              "-ac", "1", "-ar", "8000", "-f", "s16le", "pipe:1"],
                             capture_output=True, check=True, timeout=10).stdout
    window_bytes = 2 * TONE_WINDOW
    total = SECONDS * 5
    if len(decoded) != total * window_bytes:
        raise ValueError(f"Duração do áudio G.722 decodificado diverge em {leg.name}")
    good = sum(tone_is_present(decoded[offset:offset + window_bytes], leg.tone)
               for offset in range(0, len(decoded), window_bytes))
    if good < ceil(total * MIN_TONE_FRACTION):
        raise ValueError(f"Tom de {leg.tone} Hz insuficiente em {leg.name}: {good}/{total} janelas")
    return good, total


def verify_media(capture, ports, window, fixtures, directory, *, codec="PCMU"):
    result = {}
    specs = specifications(codec)
    with tempfile.TemporaryDirectory(dir=directory, prefix="audio-pass-") as temp, ExitStack() as files:
        streams = {}
        for arrival, pair, key, seq, ts, ssrc, media in media_packets(capture, specs, ports, ethernet=True):
            spec = specs[pair]
            if pair not in streams:
                output = Path(temp) / f"{spec.name}.{spec.ffmpeg_format}" if spec.output else None
                sink = files.enter_context(output.open("xb")) if output else None
                streams[pair] = key, Stream(seq, ts, ssrc, FRAMES, sink), output
            expected_port, stream, _ = streams[pair]
            if key != expected_port:
                raise ValueError(f"Mais de um fluxo RTP em {spec.name}")
            stream.add(seq, ts, ssrc, media, arrival, window[0] <= arrival < window[1])
        if set(streams) != set(specs):
            raise ValueError("Faltou uma das quatro pernas RTP")
        for pair, (key, stream, output) in streams.items():
            spec = specs[pair]
            proof = stream.finish(window)
            if proof["payload_sha256"] != fixtures[spec.tone]:
                raise ValueError(f"Payload {codec} diverge da fonte em {spec.name}")
            proof["portas"] = key
            if output:
                if codec == "G722":
                    good, total = verify_g722_audio(output, spec)
                else:
                    good, total = verify_audio(output, spec, SECONDS)
                proof["janelas_tom_validas"], proof["janelas_tom_total"] = good, total
            result[spec.name] = proof
    return result


def verify_ng_snapshot(path):
    proof = json.loads(path.read_bytes())
    if (proof["sessoes"]["result"] != "ok" or proof["sessoes"]["calls"] != []
            or proof["sessoes"]["limit_reached"] or proof["transcoders"] not in ([], {})):
        raise ValueError("RTPengine registrou sessões residuais ou transcoding")


def validate(directory, codec="PCMU"):
    pt, size, suffix = PROFILES[codec]
    capture = directory / "call.pcap"
    log = (directory / "capture.log").read_text(encoding="utf-8")
    if not re.search(r"(?m)^0 packets dropped by kernel$", log):
        raise ValueError("Captura não comprovou zero descartes")
    for stage in ("before", "after"):
        verify_ng_snapshot(directory / f"ng-{stage}.json")
    sip = joint_window(verify_sip(capture, 1, WINDOW), verify_sip(capture, 1, WINDOW, "uas"), WINDOW)
    ports = sdp_ports(capture, pt, 1, egress_pt=pt)
    if codec == "G729":
        load_g729(directory)
    fixtures = {}
    for endpoint, tone in ENDPOINTS.items():
        path = directory / f"{endpoint}.{suffix}"
        if path.stat().st_size != FRAMES * size:
            raise ValueError(f"Duração da fixture {codec} diverge em {endpoint}")
        fixtures[tone] = digest(path)
    if len(set(fixtures.values())) != 2:
        raise ValueError(f"As fontes {codec} devem conter tons distintos")
    with capture.open("rb", buffering=1024 * 1024) as source:
        media = verify_media(source, ports, (sip["window_start_ns"], sip["window_end_ns"]), fixtures, directory,
                             codec=codec)
    artifacts = ("call.pcap", "capture.log", "runtime.index", "uac.xml", "uas.xml", f"uac.{suffix}", f"uas.{suffix}",
                 "ng-before.json", "ng-after.json", "afinidade.txt")
    if codec == "G729":
        artifacts += (G729_MANIFEST,)
    return {"status": "PASS_FUNCIONAL", "modo": "bridge-userspace", "codec": codec, "pt": pt,
            "sip": sip, "rtp": media, "transcoders": 0, "sessoes_residuais": 0,
            "sha256": {name: digest(directory / name) for name in artifacts}}


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0],
                                     epilog=__doc__.split("\n\n")[1].replace("\n", " ").strip())
    parser.add_argument("acao", choices=("prepare", "verify"))
    parser.add_argument("diretorio", type=Path)
    parser.add_argument("--codec", choices=PROFILES, default="PCMU")
    parser.add_argument("--g729-fixtures", type=Path, metavar="DIRETORIO")
    args = parser.parse_args()
    if args.g729_fixtures is not None and (args.acao != "prepare" or args.codec != "G729"):
        parser.error("--g729-fixtures exige prepare com --codec G729")
    try:
        if args.acao == "prepare":
            prepare(args.diretorio, args.codec, args.g729_fixtures)
        else:
            print(json.dumps(validate(args.diretorio, args.codec), indent=2, ensure_ascii=False))
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.SubprocessError) as exc:
        parser.exit(1, f"Falha na prova {args.codec}: {exc}\n")


if __name__ == "__main__":
    main()
