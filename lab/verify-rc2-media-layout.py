#!/usr/bin/env python3
"""Valida offline um layout conjunto de portas RC.2 para ensaio em userspace."""

import argparse
from configparser import ConfigParser, Error as ConfigError
from hashlib import sha256
from ipaddress import IPv4Address, IPv4Network
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "installer"))
from rtpengine_rc2 import INSTANCES, _media_options
from rc2_nft_snapshot import compare as compare_ruleset


RESERVED = (2223, 22230, 22231, 5060, 5061)


def port_range(spec):
    if not re.fullmatch(r"[0-9]{1,5}-[0-9]{1,5}", spec):
        raise ValueError("informe LOW-HIGH com limites decimais")
    lo, hi = map(int, spec.split("-"))
    if not 1024 <= lo <= hi <= 65535:
        raise ValueError("faixa fora de 1024–65535 ou invertida")
    return lo, hi


def overlap(one, two):
    return max(one[0], two[0]) <= min(one[1], two[1])


def load(path):
    data = path.read_bytes()
    cfg = ConfigParser(interpolation=None, strict=True)
    cfg.read_string(data.decode("utf-8"), source=str(path))
    if cfg.sections() != ["rtpengine"] or cfg.defaults():
        raise ValueError(f"{path.name} exige uma seção rtpengine sem valores implícitos")
    return cfg, sha256(data).hexdigest()


def configured_range(section):
    return port_range(f'{section.get("port-min", "")}-{section.get("port-max", "")}')


def build(reference, optimized, *, legacy, policy_bind, policy_range, ephemeral):
    inputs = {}
    if policy_bind.is_unspecified or policy_bind.is_multicast or int(policy_bind) == 0xffffffff:
        raise ValueError("endereço de mídia precisa ser unicast e explícito")
    legacy_range = None
    if legacy is not None:
        cfg, digest = load(legacy)
        section = cfg["rtpengine"]
        legacy_range = configured_range(section)
        if section.get("listen-ng") != "127.0.0.1:2223":
            raise ValueError("plano exige o socket NG local explícito 127.0.0.1:2223 na instância legada")
        inputs["legacy"] = {"sha256": digest, "media_ports": legacy_range,
                            "ng_endpoint": section["listen-ng"]}
    plan = {}
    ranges = {}
    for name, profile in (("reference", reference), ("optimized", optimized)):
        cfg, digest = load(profile)
        section = cfg["rtpengine"]
        low, high = configured_range(section)
        ports = low, high
        if low % 2 or high % 2 != 1:
            raise ValueError(f"{name}: use porta RTP par seguida de porta RTCP ímpar")
        if any(low <= port <= high for port in RESERVED):
            raise ValueError(f"{name}: faixa cobre porta reservada a SIP ou NG")
        if overlap(ports, ephemeral):
            raise ValueError(f"{name}: faixa cruza portas efêmeras declaradas")
        if legacy_range is not None and overlap(ports, legacy_range):
            raise ValueError(f"{name}: faixa cruza o pool explícito da instância legada")
        if not policy_range[0] <= low < high <= policy_range[1]:
            raise ValueError(f"{name}: intervalo fora da cobertura declarada para mídia")
        if section.get("interface") != str(policy_bind):
            raise ValueError(f"{name}: interface IPv4 diverge do endereço de mídia declarado")
        options = _media_options(cfg, INSTANCES[name], low, high)
        quota = section.get("max-codec-transcoding-sessions")
        if quota is not None:
            if not re.fullmatch(r"-1|[0-9]{1,10}", quota) or int(quota) > 2147483647:
                raise ValueError(f"{name}: limite de transcodificação inválido")
            options.append(f"--max-codec-transcoding-sessions={quota}")
        ranges[name] = ports
        inputs[name] = {"sha256": digest, "media_ports": ports}
        plan[name] = {"options": ["--config-file=none", *options, "--table=-1"],
                      "rtp_rtcp_pairs": (high - low + 1) // 2}
    if overlap(ranges["reference"], ranges["optimized"]):
        raise ValueError("as faixas Reference e Optimized se sobrepõem")
    return {"scope": "offline_userspace_preflight", "inputs": inputs, "instances": plan,
            "legacy_declared_absent": legacy is None,
            "declared_policy": {"bind": str(policy_bind), "media_ports": policy_range,
                                "ephemeral_ports": ephemeral}}


def bind_snapshot(plan, snapshot):
    expected = {"plan": plan, "rendered_policy_sha256": snapshot["rendered_policy_sha256"]}
    encoded = json.dumps(expected, sort_keys=True, separators=(",", ":")).encode()
    return {**plan, "firewall_snapshot": snapshot, "layout_revision_sha256": sha256(encoded).hexdigest()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reference", type=Path, required=True)
    parser.add_argument("--optimized", type=Path, required=True)
    legacy = parser.add_mutually_exclusive_group(required=True)
    legacy.add_argument("--legacy", type=Path)
    legacy.add_argument("--legacy-absent", action="store_true")
    parser.add_argument("--policy-bind", type=IPv4Address, required=True)
    parser.add_argument("--policy-ports", required=True)
    parser.add_argument("--ephemeral", required=True)
    parser.add_argument("--ruleset-json", type=Path)
    parser.add_argument("--sip-peer", type=IPv4Network, action="append")
    parser.add_argument("--media-peer", type=IPv4Network, action="append")
    args = parser.parse_args()
    snapshot_parameters = (args.ruleset_json, args.sip_peer, args.media_peer)
    if any(snapshot_parameters) and not all(snapshot_parameters):
        parser.error("informe o snapshot completo e os peers SIP e mídia esperados")
    try:
        ports = port_range(args.policy_ports)
        plan = build(args.reference, args.optimized, legacy=args.legacy, policy_bind=args.policy_bind,
                     policy_range=ports, ephemeral=port_range(args.ephemeral))
        if args.ruleset_json:
            snapshot = compare_ruleset(
                args.ruleset_json.read_bytes(), bind=args.policy_bind, ports=ports,
                sip_peers=args.sip_peer, media_peers=args.media_peer)
            plan = bind_snapshot(plan, snapshot)
    except (argparse.ArgumentTypeError, ConfigError, OSError, TypeError, ValueError) as exc:
        parser.exit(1, f"FAIL: {exc}\n")
    print(json.dumps(plan, indent=2))


if __name__ == "__main__":
    main()
