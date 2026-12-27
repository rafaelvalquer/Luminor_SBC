"""Renderização isolada dos braços da prova Bridge P4."""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
SBC_IP = "192.168.56.20"
PEERS = (
    ("192.168.56.10", "192.168.56.30", "7000"),
    ("192.168.56.101", "192.168.56.151", "7001"),
)
QUAD_PEERS = PEERS + (
    ("192.168.56.102", "192.168.56.152", "7002"),
    ("192.168.56.103", "192.168.56.153", "7003"),
)
SOCKET = 'modparam("rtpengine", "rtpengine_sock", "udp:127.0.0.1:2223")'
ENGAGE = '    if (!rtp_relay_engage("rtpengine")) {'
INIT = '    if (!b2b_init_request("top hiding")) {'
ARM_NAMES = ("1x4", "2x2", "4x1")
CDR_NODE = "fixture-node"
CDR_MODULES = ("cfgutils", "cachedb_local", "event_datagram", "event_flatstore")


@dataclass(frozen=True)
class Daemon:
    set_id: int
    ng_port: int
    port_min: int
    port_max: int
    cpus: tuple[int, ...]


def make_layout(arm: str, cpus: tuple[int, ...]) -> tuple[Daemon, ...]:
    if arm not in ARM_NAMES or len(cpus) != 4 or len(set(cpus)) != 4 or min(cpus) < 0:
        raise ValueError("Escolha 1x4, 2x2 ou 4x1 e quatro CPUs lógicas distintas.")
    instances, workers = map(int, arm.split("x"))
    ports = 200 // instances
    return tuple(Daemon(43 + i, 22230 + i, 30000 + i * ports, 29999 + (i + 1) * ports,
                        cpus[i * workers:(i + 1) * workers])
                 for i in range(instances))


def peers_for(layout: tuple[Daemon, ...], dialogs: int | None = None):
    count = dialogs if dialogs is not None else max(len(layout), 2)
    if count not in (2, 4) or count % len(layout):
        raise ValueError("Use dois ou quatro diálogos, distribuídos igualmente pelos sets.")
    return QUAD_PEERS if count == 4 else PEERS


def write_json(path: Path, value: object) -> None:
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8", newline="\n")


def bridge_profile(peers=PEERS) -> dict:
    trunks, routes = [], []
    for index, (uac, uas, number) in enumerate(peers):
        inbound, outbound = f"pbx_{index}", f"operator_{index}"
        trunks.extend((
            {"id": inbound, "direction": "inbound", "address": uac, "port": 5060},
            {"id": outbound, "direction": "outbound", "address": uas, "port": 5060},
        ))
        routes.append({"inbound": inbound, "outbound": outbound,
                       "number": number, "media_profile": "voz"})
    return {"listener": SBC_IP, "trunks": trunks, "routes": routes,
            "media_profiles": {"voz": {"caller": "rtp", "callee": "rtp"}}}


def set_by_trunk(layout: tuple[Daemon, ...], dialogs: int | None = None) -> dict[str, int]:
    return {f"pbx_{index}": layout[index % len(layout)].set_id
            for index, _ in enumerate(peers_for(layout, dialogs))}


def render_overlay(config: str, arm: str, cpus: tuple[int, ...], *, dialogs: int | None = None) -> str:
    layout = make_layout(arm, cpus)
    return render_sets(config, layout, set_by_trunk(layout, dialogs))


def render_sets(config: str, layout: tuple[Daemon, ...], trunk_sets: dict[str, int]) -> str:
    if set(trunk_sets.values()) != {daemon.set_id for daemon in layout} or not layout:
        raise ValueError("cada set precisa estar associado a pelo menos um trunk")
    if any(not re.fullmatch(r"[a-z0-9_-]+", trunk) for trunk in trunk_sets):
        raise ValueError("identificador de trunk inválido")
    anchors = (SOCKET, "    # END ingress policy\n",
               "    # END destination policy\n", ENGAGE, INIT)
    if (any(config.count(anchor) != 1 for anchor in anchors)
            or sorted(config.index(anchor) for anchor in anchors)
            != [config.index(anchor) for anchor in anchors]
            or config.count('rtp_relay_engage(') != 1
            or config.count('"rtpengine_sock"') != 1
            or '"rtpengine_use_set"' in config
            or "rtpengine_use_set(" in config
            or "rtpengine_play_dtmf(" in config
            or "rtpengine_block_dtmf(" in config):
        raise ValueError("O cfg Bridge simples precisa de âncoras únicas e ordenadas.")

    socket_groups = {}
    for daemon in layout:
        socket_groups.setdefault(daemon.set_id, []).append(f"udp:127.0.0.1:{daemon.ng_port}")
    sockets = "\n".join(
        f'modparam("rtpengine", "rtpengine_sock", "{set_id} == {" ".join(endpoints)}")'
        for set_id, endpoints in socket_groups.items())
    selection = []
    for index, (trunk, set_id) in enumerate(trunk_sets.items()):
        keyword = "if" if index == 0 else "} else if"
        selection.extend((f'    {keyword} ($var(ingress_trunk) == "{trunk}") {{',
                          f'        $var(p4_set) = "{set_id}";'))
    selection.extend(('    } else {',
                      '        send_reply(503, "Media Relay Unavailable");',
                      '        exit;',
                      '    }',
                      '    $b2b_logic.ctx(p4_set) = $var(p4_set);'))
    engage_conditions = " ||\n          ".join(
        f'($var(p4_set) == "{set_id}" && rtp_relay_engage("rtpengine", {set_id}))'
        for set_id in socket_groups
    )
    selection.append(f"    if (!({engage_conditions})) {{")
    return config.replace(SOCKET, sockets, 1).replace(ENGAGE, "\n".join(selection), 1)


def prepare(directory: Path, arm: str, cpus: tuple[int, ...], modules: Path | None = None,
            *, dialogs: int | None = None, cdr_dir: Path | None = None, cdr_modules: Path | None = None) -> Path:
    layout = make_layout(arm, cpus)
    peers = peers_for(layout, dialogs)
    if modules is not None:
        modules = modules.resolve()
        if not re.fullmatch(r"/[A-Za-z0-9/_.+\-]+", modules.as_posix()) or not modules.is_dir():
            raise ValueError("Informe um diretório Linux de módulos existente e com caminho simples.")
    directory.mkdir(parents=True, mode=0o700, exist_ok=False)
    profile, raw = directory / "profile.json", directory / "opensips-base.cfg"
    write_json(profile, bridge_profile(peers))
    compiler = REPO / "engines" / "opensips" / "compile-trunks.py"
    command = [sys.executable, "-B", str(compiler), str(profile), "--out", str(raw)]
    if cdr_dir is not None:
        if cdr_modules is None or not re.fullmatch(r"/[A-Za-z0-9/_.+\-]+", cdr_modules.as_posix()):
            raise ValueError("Diretório de módulos CDR inválido.")
        command += ["--cdr-socket", str(cdr_dir / "evi" / "events.sock"), "--cdr-node", CDR_NODE,
                    "--cdr-generation", "1" * 32, "--cdr-journal", str(cdr_dir / "journal" / "cdr.log")]
    subprocess.run(command, check=True)
    config = render_overlay(raw.read_text(encoding="utf-8"), arm, cpus, dialogs=dialogs)
    if cdr_dir is not None:
        for module in CDR_MODULES:
            anchor = f'loadmodule "{module}.so"'
            library = cdr_modules / f"{module}.so"
            if config.count(anchor) != 1 or not library.is_file():
                raise ValueError(f"Módulo CDR ausente na configuração ou no runtime: {module}")
            config = config.replace(anchor, f'loadmodule "{library}"', 1)
    if modules is not None:
        config = f'mpath="{modules.as_posix().rstrip("/")}/"\n' + config
    final = directory / "opensips.cfg"
    final.write_text(config, encoding="utf-8", newline="\n")
    write_json(directory / "layout.json", {
        "arm": arm, "opensips_cpus": cpus,
        "daemons": [asdict(daemon) for daemon in layout],
        "ingress_trunk_sets": set_by_trunk(layout, dialogs),
    })
    return final


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=ARM_NAMES, required=True)
    parser.add_argument("--cpus", required=True, help="quatro CPUs separadas por vírgula")
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--modules", type=Path)
    parser.add_argument("--dialogs", type=int, choices=(2, 4))
    args = parser.parse_args()
    try:
        prepare(args.out.resolve(), args.arm, tuple(map(int, args.cpus.split(","))), args.modules,
                dialogs=args.dialogs)
    except (ValueError, OSError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"FAIL {error}\n")


if __name__ == "__main__":
    main()
