#!/usr/bin/env python3
"""Run the opt-in daemon send-order fixture on an offline Debian guest."""

import argparse
from functools import partial
import hashlib
import json
from pathlib import Path
from runpy import run_path
import shutil
import subprocess
import tempfile
import time


LAB = Path(__file__).resolve().parent
ENGINE = Path("/usr/lib/luminor/sbc/rtpengine/rtpengine")
MANIFEST = ENGINE.with_name("SHA256SUMS")
PAIR_MANIFEST = ENGINE.parents[1] / "rtcp-w2-deferred-pair-v1.manifest"
DROP_IN = Path("/run/systemd/system/luminor-sbc-media.service.d/lab-send-order.conf")


def run(profile, tones, binaries, output):
    assert subprocess.check_output(["systemd-detect-virt", "--vm"], text=True).strip() == "qemu"
    assert {entry.name for entry in Path("/sys/class/net").iterdir()} == {"lo"}
    installed = run_path(str(LAB / "verify-p2-installed-media.py"))
    worker = run_path(str(LAB / "verify-p2-rtp-worker-order.py"))
    read_capture = run_path(str(LAB / "check-p2-rtp-order.py"))["read_capture"]
    deployment = run_path(str(LAB / "check-routing-v2-deploy.py"))
    api = deployment["call"]
    token = api("POST", "auth/login", 200, {
        "username": "admin",
        "password": Path("/etc/luminor/sbc/alpha/initial-admin-password").read_text().strip(),
    })["access_token"]
    fixed = installed["fixed_profile"](json.loads(profile.read_text()))
    revision = deployment["draft"](fixed, "P2 bancada: ordenacao da fila de saida", token)
    active = api("GET", "config/deployments", 200, token=token)["active"]
    deployment["publish"]("publish", revision, active, "luminor-sbc-deploy.service", worker["CONFIG"], token)
    media = worker["MEDIA"].read_bytes()
    mounted = []
    DROP_IN.parent.mkdir(parents=True, exist_ok=True)
    assert not DROP_IN.exists()
    original_pair = PAIR_MANIFEST.read_text(encoding="ascii").splitlines()
    assert original_pair[-1].endswith("  rtpengine/rtpengine")
    assert original_pair[-1].split()[0] == hashlib.sha256(ENGINE.read_bytes()).hexdigest()
    staging = Path(tempfile.mkdtemp(prefix="luminor-p2-send-order-", dir=ENGINE.parent))
    staging.chmod(0o755)
    try:
        for variant in ("baseline", "candidate"):
            binary = binaries / f"fixture-{variant}"
            worker["services"]("stop", worker["SIGNALING"], worker["RELAY"])
            while mounted:
                subprocess.run(["umount", mounted[-1]], check=True)
                mounted.pop()
            staged_binary = staging / binary.name
            shutil.copyfile(binary, staged_binary)
            staged_binary.chmod(0o755)
            digest = hashlib.sha256(staged_binary.read_bytes()).hexdigest()
            manifest = staging / f"{variant}.sha256"
            manifest.write_text(f"{digest}  rtpengine\n", encoding="ascii")
            pair = staging / f"{variant}.pair"
            pair.write_text("\n".join([*original_pair[:-1], f"{digest}  rtpengine/rtpengine"]) + "\n",
                            encoding="ascii")
            for item in (manifest, pair):
                item.chmod(0o644)
                shutil.copyfile(item, output / item.name)
            for source, target in ((staged_binary, ENGINE), (manifest, MANIFEST), (pair, PAIR_MANIFEST)):
                subprocess.run(["mount", "--bind", source, target], check=True)
                mounted.append(target)
            for forced in (False, True):
                label = f"{variant}-{'forced' if forced else 'control'}"
                if forced:
                    DROP_IN.write_text("[Service]\nEnvironment=LUMINOR_LAB_RTP_ORDER=1\n")
                else:
                    DROP_IN.unlink(missing_ok=True)
                worker["services"]("daemon-reload")
                try:
                    worker["configure_media"](media)
                except subprocess.CalledProcessError:
                    with (output / f"{label}-startup.log").open("w") as log:
                        subprocess.run(["journalctl", "--no-pager", "-n", "50", "-u", worker["RELAY"],
                                        "-u", worker["SIGNALING"]], stdout=log, stderr=subprocess.STDOUT,
                                       timeout=15)
                    raise
                actual = Path(f"/proc/{worker['relay_pid']()}/exe")
                assert hashlib.sha256(actual.read_bytes()).hexdigest() == digest
                since = time.time()
                callback = installed["RELIABLE"]["probe"]
                if variant == "baseline" and forced:
                    callback = partial(callback, strict_order=False)
                case = output / label
                result = worker["trial"](case, callback, tones)
                assert result["strict_failure"] is None and result["probe"]["sessions_remaining"] == 0, result
                subprocess.run(["journalctl", "--sync"], check=True, timeout=15)
                log = subprocess.run([
                    "journalctl", "--no-pager", "-u", worker["RELAY"], "-o", "cat",
                    "--since", f"@{since:.6f}", "--grep", "LAB RTP order",
                ], text=True, capture_output=True, timeout=15)
                (case / "fixture.log").write_text(log.stdout)
                logs = log.stdout.splitlines()
                if forced:
                    assert log.returncode == 0, log.stderr
                    assert len(logs) == 3 and "hold seq 132" in logs[0] and "submit seq 133" in logs[1] \
                        and "resume seq 132" in logs[2], logs
                else:
                    assert not logs, logs
                pcmu = result["wire"]["pcmu-to-g729"]["whole_call"]
                for flow in result["wire"].values():
                    whole = flow["whole_call"]
                    assert whole["ingress_packets"] == whole["egress_packets"] == 36, whole
                    assert not (whole["missing_ingress"] or whole["missing_egress"] or whole["extra_egress"]
                                or whole["ingress_duplicates"] or whole["egress_duplicates"]
                                or whole["ingress_inversions"]), whole
                assert not result["wire"]["g729-to-pcmu"]["whole_call"]["egress_inversions"]
                frames = {18: {}, 0: {}}
                timestamps = {18: {}, 0: {}}
                for line in read_capture(case / "call.pcap", 1).splitlines():
                    frame, _, _, _, _, _, seq, timestamp, ssrc, payload = line.split("\t")
                    if int(ssrc, 16) == 0x417000 and seq in ("132", "133"):
                        frames[int(payload)][seq] = int(frame)
                        timestamps[int(payload)][seq] = int(timestamp)
                for clock in timestamps.values():
                    assert (clock["133"] - clock["132"]) % (1 << 32) == 160, clock
                incoming, outgoing = frames[0], frames[18]
                assert incoming["132"] < incoming["133"], frames
                if variant == "baseline" and forced:
                    assert outgoing["133"] < outgoing["132"] and pcmu["relay_inversions"], (frames, pcmu)
                else:
                    assert outgoing["132"] < outgoing["133"] and not pcmu["egress_inversions"], (frames, pcmu)
                (case / "order-frames.json").write_text(json.dumps(frames, indent=2) + "\n")
                print(f"{label}: {frames}, inversions={pcmu['relay_inversions']}", flush=True)
        DROP_IN.unlink()
        worker["services"]("daemon-reload")
        worker["configure_media"](media)
        actual = Path(f"/proc/{worker['relay_pid']()}/exe")
        assert hashlib.sha256(actual.read_bytes()).hexdigest() == digest
        matrix = output / "candidate-media-matrix"
        matrix.mkdir()
        installed["execute"](profile, tones, matrix, min_spacing=True)
        print("candidate-media-matrix: Bridge, fixed transcode, reliable re-INVITE and rollback passed",
              flush=True)
    finally:
        worker["services"]("stop", worker["SIGNALING"], worker["RELAY"])
        DROP_IN.unlink(missing_ok=True)
        worker["services"]("daemon-reload")
        while mounted:
            subprocess.run(["umount", mounted[-1]], check=True)
            mounted.pop()
        shutil.rmtree(staging)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("profile", type=Path)
    parser.add_argument("tones", type=Path)
    parser.add_argument("binaries", type=Path)
    parser.add_argument("evidence", type=Path)
    args = parser.parse_args()
    run(args.profile, args.tones, args.binaries, args.evidence)
