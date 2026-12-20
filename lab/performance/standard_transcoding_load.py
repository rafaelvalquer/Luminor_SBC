"""Meça coortes Standard PCMA ↔ PCMU, G.722 ou Opus no laboratório isolado."""
import argparse
from collections import defaultdict
from datetime import datetime, timezone
from ipaddress import IPv4Address
import os
from pathlib import Path
import struct
import subprocess
import time

from bridge_internal_latency import analyze as routing_latency
from cohort_ng import verify_ng_lifecycle
from hold_rtp import packets
from hold_sip import SBC, UAC, UAS, joint_window, verify
from pcmu_load import OPUS_TASK_HEADROOM, effective_pids_limit, guard_native_expansion
from rc2_direction_probe import lightsail_profile, query_streams
from rc2_runner import CHOICES, LIBRARY, NATIVE_CPUS, RYZEN_CPUS, digest, exchange, ryzen_profile, save, setup
from standard_transcoding_probe import (CALLEE_CODECS, FRAMES, PROTOCOLS, SECONDS, VARIANT,
                                        WINDOW_SECONDS, negotiated_dialogs, run, verify_chains, verify_flow)


def media_flows(capture, descriptions):
    """Indexe os quatro fluxos de cada sessão pelas portas anunciadas em cada diálogo."""
    allowed = {}
    for pair, dialogs in descriptions.items():
        peer = descriptions[pair[::-1]]
        allowed[pair] = {(rec["porta"], peer[dialog]["porta"]): rec for dialog, rec in dialogs.items()}

    addresses = {IPv4Address(host).packed: host for host in (UAC, SBC, UAS)}
    flows = defaultdict(list)
    with capture.open("rb") as source:
        for arrival, data in packets(source, ethernet=True):
            if len(data) < 20 or data[0] >> 4 != 4 or data[9] != 17:
                continue
            pair = addresses.get(data[12:16]), addresses.get(data[16:20])
            if pair in ((UAC, UAS), (UAS, UAC)):
                raise ValueError("UDP direto entre endpoints")
            if pair not in allowed:
                continue
            header = (data[0] & 15) * 4
            end = int.from_bytes(data[2:4], "big")
            if (header < 20 or end > len(data) or end < header + 8
                    or int.from_bytes(data[6:8], "big") & 0x3fff):
                raise ValueError("Datagrama IPv4 inválido")
            sport, dport, size = struct.unpack_from("!HHH", data, header)
            if (sport, dport) == (5060, 5060):
                continue
            if size != end - header or size < 8:
                raise ValueError("Comprimento UDP inválido")
            udp = data[header + 8:end]
            ports = sport, dport
            if ports not in allowed[pair]:
                if ((sport - 1, dport - 1) in allowed[pair] and len(udp) >= 8
                        and udp[0] >> 6 == 2 and 192 <= udp[1] <= 223):
                    continue
                raise ValueError("UDP fora das portas anunciadas em SDP")
            codec = allowed[pair][ports]["codec"]
            pt, fixed, _ = PROTOCOLS[codec]
            if (len(udp) <= 12 or udp[0] != 0x80 or udp[1] & 127 != pt
                    or (codec == "OPUS" and len(udp) > 1287)
                    or (codec != "OPUS" and len(udp) != 12 + fixed)):
                raise ValueError("Payload RTP diverge do SDP")
            flow = flows[pair, ports]
            if len(flow) >= FRAMES:
                raise ValueError("Excesso de quadros no fluxo")
            flow.append((arrival, *struct.unpack_from("!HII", udp, 2), udp[12:]))
    expected = {(pair, ports) for pair, legs in allowed.items() for ports in legs}
    if set(flows) != expected:
        raise ValueError("Fluxo RTP negociado ausente")
    return allowed, flows


class CohortProbe:
    def __init__(self, codec, calls):
        self.codec = codec
        self.calls = calls
        self.samples = {}

    def sample_call(self, ng):
        time.sleep(1.4)
        reply = exchange({"command": "list", "limit": self.calls + 1}, port=ng)
        calls = reply.get("calls", [])
        if reply.get("result") != "ok" or len(calls) != self.calls or len(set(calls)) != self.calls:
            raise ValueError("Amostra NG sem todas as sessões distintas")
        for call in calls:
            result = exchange({"command": "query", "call-id": call}, port=ng)
            ports = query_streams(result)
            if result.get("result") != "ok" or len(ports) != 2 or min(ports.values()) <= 0:
                raise ValueError("Sessão NG sem dois fluxos ativos")
            self.samples[call] = {"portas": sorted(ports), "captured_ns": time.time_ns()}
        save(Path("ng-active.json"), self.samples)

    def validate(self, capture, _codec, stats, uac_source, uas_source):
        reports = [verify(capture, self.calls, WINDOW_SECONDS, leg, include_extents=True, capture_skew_ns=1000)
                   for leg in ("uac", "uas")]
        sip = joint_window(*reports, WINDOW_SECONDS)
        # Reserve dois segundos depois da rampa e antes do fim do playback da primeira chamada.
        start = max(sip["plateau_start_ns"], min(s["captured_ns"] for s in self.samples.values()))
        window = start, start + WINDOW_SECONDS * 1_000_000_000
        if window[1] > sip["plateau_end_ns"]:
            raise ValueError("Janela RTP extrapolou o patamar SIP")
        sip.update(window_start_ns=start, window_end_ns=window[1])
        descriptions = negotiated_dialogs(capture, self.codec, *reports)
        allowed, flows = media_flows(capture, descriptions)
        lifecycle = verify_ng_lifecycle(
            capture, CHOICES[VARIANT][1], dict(allowed[UAC, SBC].keys()), dict(allowed[UAS, SBC].keys()),
            {call: sample["portas"] for call, sample in self.samples.items()},
        )
        relay_ports = {host: {key[0] for key in allowed[SBC, host]} for host in (UAC, UAS)}
        sample_times = {}
        for sample in self.samples.values():
            ports = set(sample["portas"])
            if any(len(ports & relay_ports[host]) != 1 for host in (UAC, UAS)) or ports & sample_times.keys():
                raise ValueError("Sessão NG diverge das portas do SDP")
            sample_times.update(dict.fromkeys(ports, sample["captured_ns"]))
        if sample_times.keys() != relay_ports[UAC] | relay_ports[UAS] or len(sample_times) != 2 * self.calls:
            raise ValueError("Cobertura NG incompleta")
        hashes = {UAC: digest(uac_source), UAS: digest(uas_source)}
        media = defaultdict(list)
        for (pair, ports), frames in flows.items():
            relay = ports[0] if pair[0] == SBC else ports[1]
            if not frames[0][0] < sample_times[relay] < frames[-1][0]:
                raise ValueError("Amostra NG fora do fluxo RTP")
            rec = allowed[pair][ports]
            proof = verify_flow(capture, pair, rec["codec"], frames, hashes, window, suffix=f"-{relay}")
            media[pair].append(dict(proof, portas=ports, call_id=rec["call_id"]))
        totals = {pair: {"bytes": sum(flow["bytes"] for flow in results)} for pair, results in media.items()}
        verify_chains(stats, self.codec, totals, self.calls)
        with capture.open("rb") as stream:
            route = routing_latency(stream, self.calls, ng_port=CHOICES[VARIANT][1])
        return {"sip": sip, "rtp": {f"{a}>{b}": value for (a, b), value in media.items()},
                "sdp": {f"{a}>{b}": value for (a, b), value in descriptions.items()},
                "ng_por_sessao": lifecycle, "latencia_interna": route, "meta_p99_atendida": route["latency_ms"]["ingress_to_egress"]["p99"] <= 5,
                "fontes_sha256": hashes, "pcap_sha256": digest(capture)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("runtime", "inputs", "evidencias"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--codec-destino", choices=CALLEE_CODECS, required=True)
    parser.add_argument("--chamadas", type=int, choices=range(2, 151), metavar="2-150", required=True)
    platform = parser.add_mutually_exclusive_group()
    platform.add_argument("--lightsail-local", action="store_true")
    platform.add_argument("--docker-ryzen", action="store_true")
    args = parser.parse_args()
    if args.chamadas > 50:
        if args.lightsail_local:
            parser.error("A bancada Lightsail limita esta sonda a 50 chamadas")
        if not args.docker_ryzen:
            try:
                guard_native_expansion(args.chamadas, args.evidencias.resolve())
            except (OSError, ValueError) as error:
                parser.error(str(error))
    os.umask(0o077)
    profile, cpus = {}, NATIVE_CPUS
    if args.lightsail_local:
        profile, cpus = lightsail_profile(), ((0,), (1,))
    elif args.docker_ryzen:
        profile, cpus = ryzen_profile(), RYZEN_CPUS
    if args.codec_destino == "OPUS":
        group, = [line[3:] for line in Path("/proc/self/cgroup").read_text().splitlines() if line.startswith("0::/")]
        if effective_pids_limit(group, Path("/sys/fs/cgroup")) < OPUS_TASK_HEADROOM + 2 * args.chamadas:
            parser.error("Orçamento de tarefas insuficiente para os emissores Opus")
    inputs = args.inputs.resolve(strict=True)
    runtime, hashes = setup(args.runtime, inputs, docker_ryzen=args.docker_ryzen)
    out = args.evidencias.resolve()
    out.mkdir(mode=0o700)
    proof = {**profile, "codec_uac": "PCMA", "codec_uas": args.codec_destino, "engine": VARIANT,
             "core": "9ce3c1744d85bc00feae68e2681fae94373be468", "runtime_sha256": hashes,
             "elf_esperado_sha256": LIBRARY[VARIANT], "midia_s": SECONDS,
             "chamadas": args.chamadas, "caps_configurados": args.chamadas, "cpus_sbc": cpus[0],
             "cpus_gerador": cpus[1], "inicio_utc": datetime.now(timezone.utc).isoformat(), "status": "EM_ANDAMENTO"}
    target = out / "piloto.json"
    save(target, proof)
    try:
        result = run(out, runtime, inputs, args.codec_destino, cpus, args.chamadas, CohortProbe(args.codec_destino, args.chamadas))
        proof.update(result, status="PASS_EXPLORATORIO" if result["meta_p99_atendida"] else "FAIL_P99_INTERNO")
    except (OSError, RuntimeError, ValueError, KeyError, IndexError, subprocess.SubprocessError) as error:
        save(target, dict(proof, status="INVALIDO", motivo=str(error)))
        raise
    save(target, proof)


if __name__ == "__main__":
    main()
