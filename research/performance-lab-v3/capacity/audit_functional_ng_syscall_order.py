"""Vincula o OFFER/ACK NG ao envio SIP no mesmo processo OpenSIPS."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "multi-instance"))
from bridge_capture import read_ng

UDP_NG = re.compile(r"\bUDP:\[127\.0\.0\.1:(\d+)->127\.0\.0\.1:(2223[0-3])\]")
BYTES = re.compile(r'"((?:\\x[0-9a-f]{2})+)"')
RESULT = re.compile(r" = (\d+) <\d+\.\d+>$")


def decoded(line, multiple=False):
    payloads = BYTES.findall(line)
    if not payloads:
        return b""
    return b"".join(bytes.fromhex(p.replace("\\x", "")) for p in (payloads if multiple else payloads[:1]))


def audit(trace):
    offers = {}
    confirmed = {}
    sends = []
    with trace.open(encoding="ascii") as stream:
        for frame, line in enumerate(stream, 1):
            line = line.rstrip()
            sent = RESULT.search(line)
            if not sent:
                continue
            n = int(sent[1])
            ng = UDP_NG.search(line)
            if ng and (" writev(" in line or " recvfrom(" in line):
                write = " writev(" in line
                data = decoded(line, multiple=write)
                if not data:
                    continue
                if n != len(data):
                    raise ValueError("Datagrama NG truncado no rastreio")
                cookie, msg = read_ng(data)
                key = (*ng.groups(), cookie)
                if write and msg.get(b"command") == b"offer":
                    if key in offers:
                        raise ValueError("OFFER NG repetido no mesmo socket")
                    offers[key] = frame
                elif key in offers and msg.get(b"result") == b"ok" and b"sdp" in msg:
                    confirmed[key] = (frame, msg[b"sdp"].rstrip(b"\r\n"))
            elif " sendto(" in line:
                data = decoded(line)
                if not data.startswith(b"INVITE ") or n != len(data):
                    continue
                _, sep, sdp = data.partition(b"\r\n\r\n")
                if sep:
                    sends.append((frame, sdp.rstrip(b"\r\n")))

    report = []
    for frame, sdp in sends:
        matches = [(key, ack) for key, (ack, rewritten) in confirmed.items() if sdp == rewritten]
        if len(matches) != 1:
            raise ValueError(f"INVITE de saída no quadro {frame} sem ACK NG unívoco no mesmo processo")
        key, ack = matches[0]
        if not offers[key] < ack < frame:
            raise ValueError("A ordem dos syscalls não confirma OFFER, ACK e INVITE")
        report.append({"trace": trace.name, "ng_port": int(key[1]),
                       "ticket_sha256": hashlib.sha256(key[2]).hexdigest(),
                       "lines": [offers[key], ack, frame]})
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    out = parser.parse_args().directory
    proof_path = out / "syscall-provenance.json"
    proof_raw = proof_path.read_bytes()
    proof = json.loads(proof_raw)
    if proof["classification"] != "PASS" or proof["scope"] != "functional_bridge_without_admin_plane":
        raise ValueError("Proveniência do canário incompatível")
    records = []
    expected = {f"sip-syscalls.{pid}" for pid in proof["traced_opensips_pids"]}
    if set(proof["syscall_trace_sha256"]) != expected:
        raise ValueError("Evidência não cobre o conjunto de processos observados")
    for name, fingerprint in sorted(proof["syscall_trace_sha256"].items()):
        path = out / name
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != fingerprint:
                raise ValueError(f"Hash de trace divergente: {name}")
        records.extend(audit(path))
    if {m["ng_port"] for m in records} != set(range(22230, 22234)):
        raise ValueError("A correlação de syscalls não cobre os quatro sockets NG")
    print(json.dumps({"scope": "functional_bridge_syscall_order",
                      "provenance_sha256": hashlib.sha256(proof_raw).hexdigest(),
                      "traced_invites": len(records), "transactions": records}, indent=2))


if __name__ == "__main__":
    main()
