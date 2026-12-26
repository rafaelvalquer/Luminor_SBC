"""Prove the kernel media path for a single SIP B2BUA dialog."""

import argparse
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
    CHECK_FRAMES, INSTANCES, RELAY, WARMUP, Call, Codec, calls_on, check_quiet, emit,
    relay_endpoints, require_delta, require_empty, rtp_batch, rtcp_round, snapshot,
)


PCMA = Codec("PCMA", 8, 160)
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


def compile_profile(runtime, evidence, sbc, endpoints):
    profile = evidence / "profile.json"
    emit(profile, {
        "listener": sbc[0],
        "trunks": [
            {"id": trunk, "direction": direction, "address": address, "port": sbc[1]}
            for trunk, direction, address in zip(
                ("pbx", "operator_a"), ("inbound", "outbound"), endpoints, strict=True,
            )
        ],
        "routes": [{"inbound": "pbx", "outbound": "operator_a", "number": "7000", "media_profile": "voz"}],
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


def negotiated_endpoints(message):
    mappings = [line.lower().split() for line in message.body.splitlines()
                if line.lower().split(maxsplit=1)[:1] == ["a=rtpmap:8"]]
    if mappings not in ([], [["a=rtpmap:8", "pcma/8000"]]):
        raise ValueError("SDP PT 8 redefinido ou duplicado")
    return relay_endpoints({"sdp": message.body}, PCMA, INSTANCE)


def prove_dialog(evidence, fixture):
    require_empty(INSTANCE)
    with ExitStack() as stack:
        dialog = fixture["Call"](stack)
        invite, answer, ack = dialog.establish(relay_host=RELAY)
        emit(evidence / "setup.json", {"outbound_invite": asdict(invite), "inbound_answer": asdict(answer),
                                     "outbound_ack": asdict(ack)})
        inbound, outbound = (leg.call_id for leg in dialog.legs)
        if (invite.fields.get("x-luminor-inbound-call-id") != inbound
                or answer.fields.get("x-luminor-inbound-call-id") != outbound):
            raise RuntimeError("correlação entre as pernas SIP ausente")
        active = calls_on(INSTANCE)
        emit(evidence / "ng-active.json", active)
        if len(active) != 1:
            raise RuntimeError("o diálogo SIP não criou exatamente uma sessão NG")
        ng_call_id, = active

        endpoints = tuple(negotiated_endpoints(message) for message in (answer, invite))
        if endpoints[0][0] == endpoints[1][0]:
            raise RuntimeError("as pernas SIP receberam a mesma porta RTP")
        peers = tuple((leg.rtp, leg.rtcp) for leg in dialog.legs)
        for rtp, _ in peers:
            rtp.settimeout(2)
        media = Call(INSTANCE, ng_call_id, peers, endpoints, (0x12000001, 0x12000002))
        rtp_batch([media], PCMA, 1, WARMUP)
        before = snapshot(evidence, "warmup", media, PCMA, WARMUP, 0)
        rtp_batch([media], PCMA, WARMUP + 1, CHECK_FRAMES)
        sent = WARMUP + CHECK_FRAMES
        rtcp_round([media], sent, PCMA)
        after = snapshot(evidence, "measured", media, PCMA, sent, 2)
        require_delta(before, after, CHECK_FRAMES)
        check_quiet([media])

        bye, response = dialog.hangup()
        emit(evidence / "teardown.json", {"outbound_bye": asdict(bye), "inbound_answer": asdict(response)})
        deadline = time.monotonic() + 4
        while calls_on(INSTANCE) or INSTANCE.kernel_list.read_text().strip():
            if time.monotonic() >= deadline:
                raise RuntimeError("sessão NG ou fluxo kernel residual após completar BYE nas duas pernas")
            time.sleep(0.05)
        emit(evidence / "ng-after-bye.json", calls_on(INSTANCE))
        (evidence / "kernel-after-bye.txt").write_text(INSTANCE.kernel_list.read_text())
    return {"sip_call_ids": {"inbound": inbound, "outbound": outbound}, "ng_call_id": ng_call_id,
            "table": INSTANCE.table,
            "rtp_verified": 2 * sent, "rtcp_verified": 4, "warmup": before, "measured": after,
            "residual_sessions": 0}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runtime", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    runtime, evidence = args.runtime, args.evidence
    evidence.mkdir()
    manifest = runtime / "runtime.sha256"
    shutil.copyfile(manifest, evidence / "runtime.sha256")
    subprocess.run(["sha256sum", "--check", "--quiet", str(manifest)], cwd=runtime, check=True)
    fixture = run_path(str(runtime / "lab" / "check-p2-deferred-reinvite-sip.py"))
    config = compile_profile(runtime, evidence, fixture["SBC"], fixture["ENDPOINTS"])
    with opensips(runtime, config, evidence, fixture["SBC"]):
        result = prove_dialog(evidence, fixture)
    emit(evidence / "result.json", {"status": "PASS", **result})


if __name__ == "__main__":
    main()
