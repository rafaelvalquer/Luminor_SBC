"""Prepare a topologia PCMA dividida e preserve a ACL no perfil do laboratório."""
import argparse
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from math import ceil
from pathlib import Path

from hold_plan import RYZEN_PCMA_PROFILE, SafetyBudget, hold_plan
from hold_sip import NANOSECONDS, common_window, leg_filter, verify
from rc2_report import negotiated_ports, sdp_ports


SOURCE_SHA256 = "6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870"
SBC_PORT = 5060
FIRST_ENDPOINT_PORT = 5060
LOOPBACK_CAPTURE_SKEW_NS = 10_000
UAC_IP = "192.168.56.10"
UAS_IP = "192.168.56.30"
SBC_IP = "192.168.56.20"


@dataclass(frozen=True)
class Partition:
    index: int
    calls: int
    caps: int
    sip_port: int
    uac_rtp: tuple
    uas_rtp: tuple


def make_plan(calls, caps, window, partitions, budget):
    if type(partitions) is not int or not 2 <= partitions <= 8:
        raise ValueError("Use de dois a oito pares SIPp para este perfil de bancada")
    plan = hold_plan(calls, caps, window, budget, profile=RYZEN_PCMA_PROFILE, partitions=partitions)
    calls_per_pair, extra_calls = divmod(calls, partitions)
    caps_per_pair = caps // partitions
    _, uac, uas = plan.media_ports
    pairs = []
    first = 0
    for index in range(partitions):
        pair_calls = calls_per_pair + (index < extra_calls)
        end = first + 2 * pair_calls - 1
        pairs.append(Partition(index + 1, pair_calls, caps_per_pair, FIRST_ENDPOINT_PORT + index,
                               (uac[0] + first, uac[0] + end), (uas[0] + first, uas[0] + end)))
        first = end + 1
    return plan, pairs


def fixture_config(original, pairs):
    if sha256(original).hexdigest() != SOURCE_SHA256:
        raise ValueError("O perfil de origem não corresponde ao runtime legado verificado")
    text = original.decode("utf-8")
    allowed = " || ".join(f"$sp == {pair.sip_port}" for pair in pairs)
    original_ingress = '$si == "192.168.56.10" && $socket_in(proto) == "UDP" && $sp == 5060'
    if text.count(original_ingress) != 1:
        raise ValueError("ACL SIP de origem diverge do perfil revisado")
    text = text.replace(original_ingress, f'$si == "{UAC_IP}" && $socket_in(proto) == "UDP" && ({allowed})')
    first = text.index('    if ($var(ingress_trunk) == "pbx" && $rU == "7000") {')
    end = text.index("    # END destination policy", first)
    routes = []
    for pair in pairs:
        routes.append(
            f'if ($var(ingress_trunk) == "pbx" && $rU == "7000" && $sp == {pair.sip_port}) {{\n'
            f'        $ru = "sip:7000@{UAS_IP}:{pair.sip_port}";\n'
            '        $var(media_profile) = "";\n'
            "    }"
        )
    routes.append('{\n        send_reply(404, "Unknown Trunk Destination");\n        exit;\n    }')
    return (text[:first] + "    " + "\n    else ".join(routes) + "\n" + text[end:]).encode("utf-8")


def partition_signaling(capture, pairs, seconds, *, direct=False):
    evidence = []
    reports = []
    extents = []
    call_ids = {"uac": set(), "uas": set()}

    def retain(report, leg):
        extent = report.pop("establishment_extents")
        observed_ids = set(extent.pop("call_ids"))
        if observed_ids & call_ids[leg]:
            raise ValueError(f"Call-ID repetido entre pares na perna {leg}")
        call_ids[leg].update(observed_ids)
        reports.append(report)
        return extent

    for pair in pairs:
        leg = "direct" if direct else "uac"
        target_port = pair.sip_port if direct else SBC_PORT
        # A entrega em loopback pode intercalar registros de diálogos independentes.
        # A validação conserva os horários e a ordem obrigatória dentro de cada diálogo.
        uac = verify(capture, pair.calls, seconds, leg, capture_skew_ns=LOOPBACK_CAPTURE_SKEW_NS,
                     ports=(pair.sip_port, target_port), include_extents=True)
        extents.append(retain(uac, "uac"))
        entry = {"sip_port": pair.sip_port, "caps_configured": pair.caps, "uac": uac}
        if not direct:
            uas = verify(capture, pair.calls, seconds, "uas", capture_skew_ns=LOOPBACK_CAPTURE_SKEW_NS,
                         ports=(SBC_PORT, pair.sip_port), include_extents=True)
            retain(uas, "uas")
            entry["uas"] = uas
        evidence.append(entry)
    combined = common_window(reports, seconds)
    calls = sum(pair.calls for pair in pairs)
    latencies = sorted(latency for extent in extents for latency in extent["invite_200_ns"])
    percentiles = {f"p{p}": latencies[ceil(calls * p / 100) - 1] / 1_000_000 for p in (50, 95, 99)}
    rates = {}
    for key, metric in (("invite_ns", "caps_observed"), ("answer_ns", "cps_established_observed")):
        span = max(extent[key][1] for extent in extents) - min(extent[key][0] for extent in extents)
        rates[metric] = (calls - 1) * NANOSECONDS / span if span else None
        if key == "invite_ns":
            # Cada par mede intervalos entre N eventos, com N - 1 intervalos.
            rates["caps_observed_between_pairs"] = (calls - len(pairs)) * NANOSECONDS / span if span else None
    configured_caps = sum(pair.caps for pair in pairs)
    # Pares menores terminam a oferta antes dos maiores mesmo quando cada SIPp
    # cumpre seu CAPS. Projete as últimas ofertas para o fim teórico do maior par
    # somente para a guarda de sincronização; as taxas observadas não mudam.
    planned_spans = [(pair.calls - 1) * NANOSECONDS / pair.caps for pair in pairs]
    largest_span = max(planned_spans)
    start = min(extent["invite_ns"][0] for extent in extents)
    projected_end = max((extent["invite_ns"][1] - start) + largest_span - planned
                        for extent, planned in zip(extents, planned_spans, strict=True))
    measured = (configured_caps * largest_span / projected_end
                if projected_end and rates["caps_observed_between_pairs"] else 0)
    rates["caps_guard_normalized"] = measured
    if measured < 0.99 * configured_caps:
        raise ValueError(f"Taxa agregada normalizada de {measured:.3f} abaixo dos {configured_caps} CAPS configurados")
    return {
        **combined, **rates, "min_established": calls, "max_established": calls,
        "attempts": calls, "completed": calls, "failed": 0, "invite_200_ms": percentiles,
        "retransmissions": sum(entry["uac"]["retransmissions"] for entry in evidence),
        "partitions": evidence,
    }


def partition_media_ports(capture, pairs, *, direct=False):
    endpoints = {UAC_IP: "uac", SBC_IP: "sbc", UAS_IP: "uas"}
    allowed = {}
    for pair in pairs:
        if direct:
            profile = {(UAC_IP, UAS_IP, "INVITE", ""): 8, (UAS_IP, UAC_IP, "", "200"): 8}
            query = leg_filter("direct", (pair.sip_port, pair.sip_port))
            bindings = negotiated_ports(capture, profile, pair.calls, sip_filter=query,
                                        sip_ports=(pair.sip_port,))
        else:
            filters = (leg_filter("uac", (pair.sip_port, SBC_PORT)),
                       leg_filter("uas", (SBC_PORT, pair.sip_port)))
            bindings = sdp_ports(capture, 8, pair.calls, egress_pt=8, sip_filter=" || ".join(filters))
        ranges = {UAC_IP: pair.uac_rtp, UAS_IP: pair.uas_rtp}
        for (source, target), ports in bindings.items():
            for index, ip in enumerate((source, target)):
                if ip in ranges:
                    start, end = ranges[ip]
                    if any(not start <= binding[index] < end or binding[index] % 2 for binding in ports):
                        raise ValueError(f"SDP fora da faixa do par SIPp na porta {pair.sip_port}")
            label = f"{endpoints[source]}_{endpoints[target]}"
            destination = allowed.setdefault(label, set())
            if destination.intersection(ports):
                raise ValueError("pares SIPp compartilharam uma associação de portas RTP")
            destination.update(ports)
    if not direct:
        sbc_ports = {target for label in ("uac_sbc", "uas_sbc") for _, target in allowed[label]}
        if len(sbc_ports) != 2 * sum(pair.calls for pair in pairs):
            raise ValueError("SDP reutilizou portas RTP locais do SBC")
    return {label: sorted(ports) for label, ports in allowed.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path)
    parser.add_argument("--output", type=Path)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--partition-table", action="store_true")
    modes.add_argument("--sip-capture", type=Path)
    parser.add_argument("--direct", action="store_true")
    parser.add_argument("--calls", type=int, required=True)
    parser.add_argument("--caps", type=int, required=True)
    parser.add_argument("--window", type=int, default=60)
    parser.add_argument("--partitions", type=int, default=2)
    parser.add_argument("--capture-mib", type=int, default=4096)
    args = parser.parse_args()
    if args.partition_table and (args.source or args.output):
        parser.error("a tabela de execução usa somente os parâmetros de carga")
    if args.sip_capture and (args.source or not args.output):
        parser.error("a prova SIP requer um diretório de saída e a captura, sem o perfil de origem")
    if not (args.partition_table or args.sip_capture) and not (args.source and args.output):
        parser.error("o plano exige o perfil de origem e o diretório de saída")
    budget = SafetyBudget(capture_mib=args.capture_mib, reserve_disk_mib=2048, reserve_ram_mib=512)
    try:
        plan, pairs = make_plan(args.calls, args.caps, args.window, args.partitions, budget)
        if args.partition_table:
            print(plan.hold_s, plan.media_s, plan.sipp_timeout_s)
            for pair in pairs:
                print(pair.index, pair.calls, pair.caps, pair.sip_port, *pair.uac_rtp, *pair.uas_rtp)
            return
        if args.sip_capture:
            proof = partition_signaling(args.sip_capture, pairs, args.window, direct=args.direct)
            ports = partition_media_ports(args.sip_capture, pairs, direct=args.direct)
            (args.output / "sdp-ports.json").write_text(json.dumps(ports) + "\n", encoding="utf-8")
            print(json.dumps(proof, ensure_ascii=False, indent=2))
            return
        content = fixture_config(args.source.read_bytes(), pairs)
        output = args.output.resolve()
        output.mkdir(mode=0o700)
        (output / "opensips-benchmark.cfg").write_bytes(content)
        (output / "partitions.json").write_text(json.dumps({
            "schema": 1, "status": "PLANEJADO",
            "chamadas": args.calls, "caps": args.caps,
            "sbc_ip": SBC_IP, "sbc_sip_port": SBC_PORT, "uac_ip": UAC_IP, "uas_ip": UAS_IP,
            "sha256_perfil_origem": SOURCE_SHA256, "sha256_perfil_bancada": sha256(content).hexdigest(),
            "plano": asdict(plan), "particoes": [asdict(pair) for pair in pairs],
        }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")
    except (OSError, ValueError) as error:
        parser.exit(2, f"{error}\n")


if __name__ == "__main__":
    main()
