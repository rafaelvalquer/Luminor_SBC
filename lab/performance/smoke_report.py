"""Verifique uma nova chamada PCMA e registre digests dos artefatos locais."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import re

from campaign import digest, read_json


def summarize(pilot, machine, modules):
    checks = (
        ("tcpdump.log", r"(?m)^0 packets dropped by kernel$"),
        ("extract-uac.txt", r"(?m)^received-uac\.wav: 200 packets, 0 duplicates, 0 missing samples$"),
        ("extract-uas.txt", r"(?m)^received-uas\.wav: 200 packets, 0 duplicates, 0 missing samples$"),
        ("tones.txt", r"(?m)^UAC: PASS .* 880 Hz in 20/20 windows$"),
        ("tones.txt", r"(?m)^UAS: PASS .* 440 Hz in 20/20 windows$"),
        ("dialogs.txt", r"(?m)^PASS: UAC"),
        ("engines/rtpengine.log", r"RTPengine USERSPACE: userspace requested"),
    )
    for name, pattern in checks:
        if not re.search(pattern, (pilot / name).read_text(encoding="utf-8")):
            raise ValueError(f"evidência funcional divergente: {name}")
    for phase, expected in (("before", 0), ("active", 1), ("after", 0)):
        sessions = read_json(pilot / f"sessions-{phase}.json")
        if sessions.get("result") != "ok" or not isinstance(sessions.get("calls"), list):
            raise ValueError(f"lista NG sem resposta válida: {phase}")
        if len(sessions["calls"]) != expected:
            raise ValueError(f"quantidade NG divergente: {phase}")
    runtime_config = pilot / "engines/opensips-runtime.cfg"
    rtpengine = Path("/usr/lib/luminor/sbc/rtpengine/rtpengine")
    if not rtpengine.is_file():
        rtpengine = Path("/usr/bin/rtpengine")
    binary_paths = [Path("/usr/sbin/opensips"), Path("/usr/bin/sipp"), rtpengine]
    module_hashes, unresolved = {}, []
    for name in re.findall(r'^loadmodule "([\w]+\.so)"', runtime_config.read_text(encoding="utf-8"), re.M):
        path = modules / name
        if path.is_file():
            module_hashes[name] = digest(path)
        else:
            unresolved.append(name)
    artifacts = {name for name, _ in checks} | {
        "call.pcap", "sessions-before.json", "sessions-active.json", "sessions-after.json",
        "config/rtpengine.conf", "engines/opensips-runtime.cfg",
    }
    return {
        "data_utc": datetime.now(timezone.utc).isoformat(), "escopo": "funcional",
        "maquina": machine, "kernel": platform.release(), "perfil": "bridge-userspace",
        "codec": "PCMA", "transporte": "UDP", "topologia": "loopback no namespace",
        "chamadas": 1, "rtp_por_direcao": 200, "sessao_ng_pos_bye": 0,
        "sha256_binaries": {path.name: digest(path) for path in binary_paths},
        "sha256_modules": module_hashes, "declaracoes_sem_arquivo": sorted(unresolved),
        "sha256_evidencias": {name: digest(pilot / name) for name in sorted(artifacts)},
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pilot", type=Path)
    parser.add_argument("--machine", required=True)
    parser.add_argument("--modules", required=True, type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(summarize(args.pilot, args.machine, args.modules), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        parser.exit(1, f"{exc}\n")
