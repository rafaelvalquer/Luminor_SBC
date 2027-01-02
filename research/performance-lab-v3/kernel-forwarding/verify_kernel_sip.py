"""Prove the kernel media path for SIP B2BUA dialogs in three codecs."""

import argparse
from types import SimpleNamespace
from contextlib import ExitStack, contextmanager
from dataclasses import asdict
import os
from pathlib import Path
import re
from runpy import run_path
import shutil
import subprocess
import sys
import time

from verify_additional_media import (
    CHECK_FRAMES, INSTANCES, PERIOD, RELAY, WARMUP, Call, Codec, calls_on, check_quiet, emit,
    load_codec, relay_endpoints, require_delta, require_empty, rtp_batch, rtcp_round, snapshot, transfer,
)


PCMA = Codec("PCMA", 8, 160)
PCMU = Codec("PCMU", 0, 160)
INSTANCE = INSTANCES[0]


@contextmanager
def opensips(runtime, config, evidence, sbc):
    env = dict(os.environ, LD_LIBRARY_PATH=f"{runtime / 'lib'}:{runtime / 'modules'}")
    binary = runtime / "bin" / "opensips"
    command = [str(binary), "-m", "64", "-f", str(config)]
    version = subprocess.run([str(binary), "-V"], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, check=True, timeout=15).stdout
    (evidence / "version.log").write_text(version)
    if not re.search(r"(?m)^version: opensips 3\.6\.", version):
        raise RuntimeError("a prova SIP exige OpenSIPS 3.6 LTS")
    with (evidence / "config-check.log").open("x") as log:
        subprocess.run([*command, "-C"], env=env, stdout=log, stderr=subprocess.STDOUT,
                       check=True, timeout=15)
    log_path = evidence / "opensips.log"
    with log_path.open("x") as log, subprocess.Popen(
        [*command, "-F"], env=env, stdout=log, stderr=subprocess.STDOUT,
    ) as process:
        try:
            address = f"{sbc[0]}:{sbc[1]}"
            deadline = time.monotonic() + 15
            while True:
                if process.poll() is not None or time.monotonic() >= deadline:
                    raise RuntimeError("OpenSIPS não iniciou o listener")
                sockets = subprocess.check_output(["ss", "-Hlun"], text=True, timeout=2)
                if address in sockets.split() and "Listening on" in log_path.read_text(errors="replace"):
                    break
                time.sleep(0.1)
            yield
            if process.poll() is not None:
                raise RuntimeError("OpenSIPS encerrou durante a prova SIP")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    raise


def compile_profile(runtime, evidence, sbc, endpoint_pairs):
    profile = evidence / "profile.json"
    emit(profile, {
        "listener": sbc[0],
        "trunks": [
            {"id": f"{trunk}_{index}", "direction": direction, "address": address, "port": sbc[1]}
            for index, endpoints in enumerate(endpoint_pairs)
            for trunk, direction, address in zip(
                ("pbx", "operator"), ("inbound", "outbound"), endpoints, strict=True,
            )
        ],
        "routes": [{"inbound": f"pbx_{index}", "outbound": f"operator_{index}", "number": str(7000 + index),
                    "media_profile": "voz"} for index in range(len(endpoint_pairs))],
        "media_profiles": {"voz": {"caller": "rtp", "callee": "rtp"}},
    })
    raw = evidence / "opensips.raw.cfg"
    compiler = runtime / "engines" / "opensips" / "compile-trunks.py"
    subprocess.run([sys.executable, "-B", str(compiler), str(profile), "--out", str(raw)],
                   check=True, timeout=15)
    config = evidence / "opensips.cfg"
    text = raw.read_text()
    original = 'modparam("rtpengine", "rtpengine_sock", "udp:127.0.0.1:2223")'
    if text.count(original) != 1:
        raise RuntimeError("socket NG de referência ausente ou ambíguo no perfil compilado")
    lab_socket = original.replace(":2223", f":{INSTANCE.ng_port}")
    config.write_text(f'mpath="{runtime / "modules"}/"\n' + text.replace(original, lab_socket))
    return config


def negotiated_endpoints(message, codec=PCMA):
    attribute = f"a=rtpmap:{codec.payload_type}"
    mappings = [line.lower().split() for line in message.body.splitlines()
                if line.lower().split(maxsplit=1)[:1] == [attribute]]
    if mappings not in ([], [[attribute, f"{codec.name.lower()}/8000"]]):
        raise ValueError(f"SDP PT {codec.payload_type} redefinido ou duplicado")
    return relay_endpoints({"sdp": message.body}, codec, INSTANCE)


def open_dialog(stack, evidence, fixture, codec, endpoints, index):
    previous = set(calls_on(INSTANCE))
    dialog = fixture["Call"](stack, endpoints)
    caller = dialog.legs[0]
    sip_address, sip_port = fixture["SBC"]
    caller.uri = f"sip:{7000 + index}@{sip_address}:{sip_port}"
    caller.destination = f"<{caller.uri}>"
    invite, answer, ack = dialog.establish(codec.name, relay_host=RELAY)
    emit(evidence / "setup.json", {"outbound_invite": asdict(invite), "inbound_answer": asdict(answer),
                                 "outbound_ack": asdict(ack)})
    inbound, outbound = (leg.call_id for leg in dialog.legs)
    if (invite.fields.get("x-luminor-inbound-call-id") != inbound
            or answer.fields.get("x-luminor-inbound-call-id") != outbound):
        raise RuntimeError("correlação entre as pernas SIP ausente")
    active = set(calls_on(INSTANCE))
    emit(evidence / "ng-active.json", sorted(active))
    if not previous < active or len(active - previous) != 1:
        raise RuntimeError("o diálogo SIP não criou exatamente uma nova sessão NG")
    ng_call_id, = active - previous
    relay_ports = tuple(negotiated_endpoints(message, codec) for message in (answer, invite))
    if relay_ports[0][0] == relay_ports[1][0]:
        raise RuntimeError("as pernas SIP receberam a mesma porta RTP")
    peers = tuple((leg.rtp, leg.rtcp) for leg in dialog.legs)
    for rtp, _ in peers:
        rtp.settimeout(2)
    sources = (0x12000001 + 2 * index, 0x12000002 + 2 * index)
    return dialog, Call(INSTANCE, ng_call_id, peers, relay_ports, sources)


def close_dialog(evidence, dialog):
    bye, response = dialog.hangup()
    emit(evidence / "teardown.json", {"outbound_bye": asdict(bye), "inbound_answer": asdict(response)})


def prove_dialog(evidence, fixture, codec=PCMA):
    require_empty(INSTANCE)
    with ExitStack() as stack:
        dialog, media = open_dialog(stack, evidence, fixture, codec, fixture["ENDPOINTS"], 0)
        rtp_batch([media], codec, 1, WARMUP)
        before = snapshot(evidence, "warmup", media, codec, WARMUP, 0)
        rtp_batch([media], codec, WARMUP + 1, CHECK_FRAMES)
        sent = WARMUP + CHECK_FRAMES
        rtcp_round([media], sent, codec)
        after = snapshot(evidence, "measured", media, codec, sent, 2)
        require_delta(before, after, CHECK_FRAMES)
        check_quiet([media])

        close_dialog(evidence, dialog)
        deadline = time.monotonic() + 4
        while calls_on(INSTANCE) or INSTANCE.kernel_list.read_text().strip():
            if time.monotonic() >= deadline:
                raise RuntimeError("sessão NG ou fluxo kernel residual após completar BYE nas duas pernas")
            time.sleep(0.05)
        emit(evidence / "ng-after-bye.json", calls_on(INSTANCE))
        (evidence / "kernel-after-bye.txt").write_text(INSTANCE.kernel_list.read_text())
    inbound, outbound = (leg.call_id for leg in dialog.legs)
    return {"sip_call_ids": {"inbound": inbound, "outbound": outbound}, "ng_call_id": media.call_id,
            "table": INSTANCE.table, "codec": codec.name, "payload_type": codec.payload_type,
            "rtp_verified": 2 * sent, "rtcp_verified": 4, "warmup": before, "measured": after,
            "residual_sessions": 0}


def mixed_batch(cohorts, first, count):
    for sequence in range(first, first + count):
        transfer([(media, side, codec.packet(sequence, source))
                  for codec, _, media, _ in cohorts
                  for side, source in enumerate(media.sources)], 0)
        time.sleep(PERIOD)


def prove_mixed(evidence, fixture, codecs, endpoint_pairs):
    require_empty(INSTANCE)
    evidence.mkdir()
    with ExitStack() as stack:
        cohorts = []
        for index, (codec, endpoints) in enumerate(zip(codecs, endpoint_pairs, strict=True)):
            directory = evidence / codec.name.lower()
            directory.mkdir()
            dialog, media = open_dialog(stack, directory, fixture, codec, endpoints, index)
            cohorts.append((codec, dialog, media, directory))
        active = [media for _, _, media, _ in cohorts]
        expected = {media.call_id for media in active}
        if set(calls_on(INSTANCE)) != expected or len(expected) != 3:
            raise RuntimeError("inventário NG divergente antes do lote misto")
        mixed_batch(cohorts, 1, WARMUP)
        previous = {codec.name: snapshot(directory, "warmup", media, codec, WARMUP, 0, active_calls=active)
                    for codec, _, media, directory in cohorts}
        mixed_batch(cohorts, WARMUP + 1, CHECK_FRAMES)
        sent = WARMUP + CHECK_FRAMES
        measured = {}
        for codec, _, media, directory in cohorts:
            rtcp_round([media], sent, codec)
            measured[codec.name] = snapshot(directory, "measured", media, codec, sent, 2, active_calls=active)
            require_delta(previous[codec.name], measured[codec.name], CHECK_FRAMES)
        check_quiet(active)

        removed, survivors = cohorts[0], cohorts[1:]
        _, dialog, retired, directory = removed
        close_dialog(directory, dialog)
        expected.remove(retired.call_id)
        deadline = time.monotonic() + 4
        while set(calls_on(INSTANCE)) != expected:
            if time.monotonic() >= deadline:
                raise RuntimeError("BYE seletivo não removeu apenas a sessão PCMA")
            time.sleep(0.05)

        mixed_batch(survivors, sent + 1, CHECK_FRAMES)
        active = [media for _, _, media, _ in survivors]
        continued = {}
        for codec, _, media, directory in survivors:
            rtcp_round([media], sent + CHECK_FRAMES, codec)
            continued[codec.name] = snapshot(directory, "continued", media, codec,
                                             sent + CHECK_FRAMES, 4, active_calls=active)
            require_delta(measured[codec.name], continued[codec.name], CHECK_FRAMES)
        check_quiet([retired, *active])
        for _, dialog, _, directory in survivors:
            close_dialog(directory, dialog)
        deadline = time.monotonic() + 4
        while calls_on(INSTANCE) or INSTANCE.kernel_list.read_text().strip():
            if time.monotonic() >= deadline:
                raise RuntimeError("sessões ou fluxos residuais após o ensaio misto")
            time.sleep(0.05)
    return {"status": "PASS", "codecs": [codec.name for codec in codecs],
            "simultaneous_dialogs": len(cohorts), "rtp_verified": 2 * (sent * len(cohorts) + CHECK_FRAMES * len(survivors)),
            "rtcp_verified": 4 * (len(cohorts) + len(survivors)), "removed_codec": removed[0].name,
            "surviving_codecs": list(continued), "measured": measured, "continued": continued,
            "residual_sessions": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("evidence", type=Path)
    parser.add_argument("--g729-fixture", type=Path)
    parser.add_argument("--g729-sha256")
    parser.add_argument("--mixed", action="store_true", help="prova três diálogos simultâneos na tabela 43")
    args = parser.parse_args()
    if args.mixed and args.g729_fixture is None:
        parser.error("--mixed exige a fixture G.729")
    if (args.g729_fixture is None) != (args.g729_sha256 is None):
        parser.error("informe a fixture G.729 e seu SHA-256 em conjunto")
    codecs = [PCMA]
    if args.g729_fixture is not None:
        g729, g729_source = load_codec(SimpleNamespace(codec="g729", g729_fixture=args.g729_fixture,
                                                       g729_sha256=args.g729_sha256))
        codecs.extend((PCMU, g729))
    else:
        g729_source = None
    runtime, evidence = args.runtime, args.evidence
    evidence.mkdir()
    manifest = runtime / "runtime.sha256"
    shutil.copyfile(manifest, evidence / "runtime.sha256")
    subprocess.run(["sha256sum", "--check", "--quiet", str(manifest)], cwd=runtime, check=True)
    fixture = run_path(str(runtime / "lab" / "check-p2-deferred-reinvite-sip.py"))
    endpoint_pairs = (fixture["ENDPOINTS"],)
    if args.mixed:
        endpoint_pairs += (("192.168.56.11", "192.168.56.31"), ("192.168.56.12", "192.168.56.32"))
    config = compile_profile(runtime, evidence, fixture["SBC"], endpoint_pairs)
    cases = {}
    with opensips(runtime, config, evidence, fixture["SBC"]):
        for codec in codecs:
            directory = evidence if codec == PCMA else evidence / codec.name.lower()
            directory.mkdir(exist_ok=True)
            cases[codec.name] = prove_dialog(directory, fixture, codec)
        mixed = prove_mixed(evidence / "mixed", fixture, codecs, endpoint_pairs) if args.mixed else None
    emit(evidence / "result.json", {"status": "PASS", **cases["PCMA"], "codecs": cases,
                                     "g729_fixture": g729_source, "mixed": mixed})


if __name__ == "__main__":
    main()
