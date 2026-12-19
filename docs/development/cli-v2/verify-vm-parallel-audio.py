"""Verify overlapping calls and bidirectional PCMA in the isolated CLI VM."""

from decimal import Decimal
import json
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile

PEERS = {"192.168.56.10": range(21000, 21016), "192.168.56.30": range(22000, 22016)}
SBC = "192.168.56.20"


def verify_signaling(capture):
    rows = subprocess.check_output(
        ["tshark", "-n", "-r", capture, "-Y", "sip", "-T", "fields", "-E", "occurrence=f",
         "-e", "frame.time_epoch", "-e", "ip.src", "-e", "ip.dst", "-e", "sip.Call-ID",
         "-e", "sip.Method", "-e", "sip.CSeq.method", "-e", "sip.Status-Code", "-e", "sdp.media.port"],
        text=True,
    ).splitlines()
    uac, uas = PEERS
    starts, answers, ends, accepted_byes = {}, {}, {}, set()
    ports = {uac: {}, uas: {}}
    for row in rows:
        stamp, source, destination, call, method, cseq, status, media_port = row.split("\t")
        if not call:
            continue
        if source == uac and destination == SBC:
            if method == "INVITE" and media_port:
                starts.setdefault(call, Decimal(stamp))
                ports[uac][call] = int(media_port)
            elif method == "BYE":
                ends.setdefault(call, Decimal(stamp))
        elif source == SBC and destination == uac and status == "200":
            if cseq == "INVITE":
                answers.setdefault(call, Decimal(stamp))
            elif cseq == "BYE":
                accepted_byes.add(call)
        elif source == uas and destination == SBC and cseq == "INVITE" and status == "200" and media_port:
            ports[uas][call] = int(media_port)

    assert len(starts) == len(answers) == len(ends) == 2
    assert starts.keys() == answers.keys() == ends.keys() == accepted_byes
    overlap = min(ends.values()) - max(answers.values())
    assert overlap >= Decimal(3), f"overlap={overlap}s"
    delays = sorted((answers[call] - start) * 1000 for call, start in starts.items())
    assert delays[0] > 0
    for peer, calls in ports.items():
        assert len(calls) == len(set(calls.values())) == 2, (peer, len(calls))
        assert all(port in PEERS[peer] for port in calls.values()), peer
    return ports, max(answers.values()), min(ends.values()), delays


def verify_audio(capture, ports):
    here = Path(__file__).resolve().parent
    verify = runpy.run_path(str(here / "check-pcma-tones.py"))["verify"]
    with tempfile.TemporaryDirectory() as directory:
        for peer, calls in ports.items():
            for port in sorted(calls.values()):
                output = Path(directory) / f"{port}.wav"
                extraction = subprocess.check_output(
                    [sys.executable, str(here / "extract-pcma.py"), capture, str(output),
                     "--sbc", SBC, "--endpoint", peer, "--port", str(port)],
                    text=True,
                )
                assert "200 packets, 0 duplicates, 0 missing samples" in extraction, extraction
                frequency = 880 if peer == "192.168.56.10" else 440
                print(f"PASS PCMA {peer}:{port}: {verify(str(output), frequency)}", flush=True)


def verify_window(path, mode, confirmed, first_bye, digest):
    records = [json.loads(line) for line in Path(path).read_text().splitlines()]
    labels = [] if mode == "baseline" else ["health", "doctor", "media sessions"]
    assert [record["event"] for record in records] == ["scheduled", "started", *["probe"] * len(labels), "finished"]
    scheduled, started, *probes, finished = records
    assert scheduled["schema_version"] == 1 and scheduled["window_id"] == f"qemu-{mode}"
    assert scheduled["condition"] == mode and scheduled["binary_sha256"] == digest
    assert finished["outcome"] == "completed" and finished["candidate_verified"] is True
    assert finished["probes"] == len(labels) and finished["skipped_slots"] == 0
    lower = int(confirmed * 1_000_000_000)
    upper = int(first_bye * 1_000_000_000)
    began, ended = started["utc_ns"], finished["utc_ns"]
    assert lower <= began < ended <= upper, "janela fora dos dois diálogos estabelecidos"
    assert scheduled["duration_s"] == 4 and 3_800_000_000 <= finished["elapsed_ns"] <= 5_000_000_000
    assert abs(ended - began - finished["elapsed_ns"]) <= 650_000_000, "delta UTC e monotônico divergentes"

    previous = began
    assert [probe["command"] for probe in probes] == labels
    for probe in probes:
        assert probe["outcome"] == "exited" and probe["slot"] == 0
        assert probe["exit_code"] in ((0, 1) if probe["command"] == "doctor" else (0,))
        assert previous <= probe["started_utc_ns"] <= probe["utc_ns"] <= ended, "diagnóstico fora da janela ou sobreposto"
        previous = probe["utc_ns"]
    span = (ended - began) / 1_000_000_000
    print(f"PASS janela {mode}: {len(probes)} diagnósticos em {span:.3f} s entre os 200 INVITE e o primeiro BYE", flush=True)


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("execute o verificador com as asserções habilitadas")
    capture, mode, *window = sys.argv[1:]
    assert mode in ("baseline", "diagnostics")
    ports, confirmed, first_bye, delays = verify_signaling(capture)
    overlap = first_bye - confirmed
    if window:
        path, digest = window
        verify_window(path, mode, confirmed, first_bye, digest)
    verify_audio(capture, ports)
    print(f"PASS {mode}: 2 chamadas, sobreposição {overlap:.3f} s, INVITE a 200 {delays[0]:.3f}/{delays[1]:.3f} ms")
