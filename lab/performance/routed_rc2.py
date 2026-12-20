"""Prepare e verifique a variante RC.2 da bancada roteada."""
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
import tarfile
import time

from rc2_report import CODECS, PRIVATE_INPUTS_SHA256, verify_ng
from rc2_runner import CHOICES, LIBRARY, PROBE, SOURCE, configure, digest, exchange, render_uac, statistics


@dataclass(frozen=True)
class RoutedRc2:
    codec: str
    variant: str
    source_g711: bytes
    source_g729: bytes
    library: bytes

    def files(self, role):
        data = {
            "rc2/profile.json": json.dumps({"codec": self.codec, "variant": self.variant}).encode("ascii"),
            f"rc2/{self.codec}/source.g711": self.source_g711,
            "rc2/source.g729": self.source_g729,
        }
        if role == "sbc":
            data["rc2/libbcg729.so.0"] = self.library
        return data


def read_profile(codec, variant, assets):
    if codec not in CODECS or variant not in CHOICES:
        raise ValueError("Codec ou variante RC.2 fora da matriz")
    library = f"{variant}/lib/libbcg729.so.0"
    g711 = f"{codec}/source.g711"
    g729 = "source.g729"
    data = {}
    with assets.open("rb") as stream:
        if sha256(stream.read()).hexdigest() != PRIVATE_INPUTS_SHA256:
            raise ValueError("O pacote privado RC.2 diverge do manifesto verificado")
        stream.seek(0)
        with tarfile.open(fileobj=stream) as archive:
            for name, expected in ((g711, SOURCE[g711]), (g729, SOURCE[g729]), (library, LIBRARY[variant])):
                members = [m for m in archive.getmembers() if m.name == name]
                if len(members) != 1 or not members[0].isfile():
                    raise ValueError(f"Entrada RC.2 inválida: {name}")
                with archive.extractfile(members[0]) as source:
                    data[name] = source.read()
                if sha256(data[name]).hexdigest() != expected:
                    raise ValueError(f"Hash da entrada RC.2 divergiu: {name}")
    return RoutedRc2(codec, variant, data[g711], data[g729], data[library])


def write_fixture(source, destination, expected, size, seconds):
    raw = source.read_bytes()
    if len(raw) != size*200 or sha256(raw).hexdigest() != expected:
        raise ValueError(f"Fixture RC.2 inválida: {source.name}")
    loops, tail = divmod(size*50*seconds, len(raw))
    with destination.open("xb") as stream:
        for _ in range(loops):
            stream.write(raw)
        stream.write(raw[:tail])


def generator(directory, codec, hold, media):
    uac = Path("p0-uac.xml").read_text(encoding="utf-8")
    uas = Path("p0-uas-g729.xml").read_text(encoding="utf-8")
    (Path.cwd()/"hold-uac.xml").write_text(
        render_uac(uac, codec).replace('milliseconds="5500"', f'milliseconds="{hold*1000}"')
            .replace("a=sendrecv", "a=ptime:20\na=sendrecv"),
        encoding="utf-8",
    )
    (Path.cwd()/"hold-uas.xml").write_text(
        uas.replace('timeout="12000"', f'timeout="{(hold+20)*1000}"'), encoding="utf-8",
    )
    g711, g729 = f"{codec}/source.g711", "source.g729"
    write_fixture(directory/g711, Path("uac.g711"), SOURCE[g711], 160, media)
    write_fixture(directory/g729, Path("uas.g729"), SOURCE[g729], 20, media)


def proof(directory, variant, port, codec, stage, calls, media):
    pid = int(Path("rc2-media.pid").read_text(encoding="ascii"))
    runtime = Path(Path("runtime.index").read_text(encoding="ascii").splitlines()[0])
    if Path(os.readlink(f"/proc/{pid}/exe")) != runtime/"bin/rtpengine":
        raise ValueError("Executável RTPengine divergiu do runtime pareado")
    if stage == "before":
        until = time.monotonic() + 5
        while True:
            try:
                if exchange({"command": "ping"}, port=port).get("result") == "pong":
                    break
            except OSError:
                pass
            if time.monotonic() >= until:
                raise RuntimeError("RTPengine RC.2 não respondeu no socket NG esperado")
            time.sleep(.1)
    elf_digest = PROBE["mapped_hash"](pid, directory/"libbcg729.so.0")
    if elf_digest != LIBRARY[variant]:
        raise ValueError("ELF RC.2 mapeado divergiu da variante pedida")
    branches = statistics(port)
    query = exchange({"command": "list", "limit": 120}, port=port)
    if query.get("result") != "ok" or query.get("calls") != [] or query.get("limit_reached"):
        raise ValueError("O relay RC.2 tem sessões NG residuais")
    if stage == "before":
        if branches:
            raise ValueError("RTPengine RC.2 iniciou com histórico de transcoding")
    else:
        verify_ng(branches, codec, int(calls), frames_per_call=int(media)*50)
    print(json.dumps({"variant": variant, "codec": codec, "ng_port": port, "elf_sha256": elf_digest,
                      "perfil_sip_sha256": digest(Path("opensips.cfg")),
                      "cpu_affinity": sorted(os.sched_getaffinity(pid)),
                      "chains": branches, "sessions_after": 0}))


def main():
    action, source, *args = sys.argv[1:]
    directory = Path(source).resolve(strict=True)
    profile = json.loads((directory/"profile.json").read_bytes())
    codec, variant = profile["codec"], profile["variant"]
    if codec not in CODECS or variant not in CHOICES:
        raise ValueError("Perfil RC.2 inválido")
    _, port = CHOICES[variant]
    if action == "configure":
        configure(Path.cwd(), Path(args[0])/"modules", variant, codec)
        print(port)
    elif action == "generator":
        generator(directory, codec, *map(int,args))
    elif action in ("before", "after"):
        proof(directory, variant, port, codec, action, *(args or (0, 0)))
    elif action == "sessions":
        query = exchange({"command": "list", "limit": 120}, port=port)
        if query.get("result") != "ok" or query.get("limit_reached"):
            raise ValueError("Lista NG indisponível ou truncada")
        print("SESSIONS", len(query["calls"]))
    elif action == "config":
        print(codec)
    elif action == "ng-port":
        print(port)
    else:
        raise ValueError("Ação RC.2 desconhecida")


if __name__ == "__main__":
    main()
