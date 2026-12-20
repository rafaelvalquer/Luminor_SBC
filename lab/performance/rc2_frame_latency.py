"""Verifique o atraso de quadros RTP já comprovados em um PCAP RC.2 local."""
import argparse
from array import array
from collections import Counter, defaultdict
from hashlib import file_digest
import json
import os
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory

import bridge_internal_latency
from bridge_internal_latency import analyze, collect, percentiles, sdp_port
from hold_sip import SBC, UAC, UAS
from rc2_report import CODECS, sdp_ports
from rc2_routed_media import legs, media_packets


def correlate(filtered, calls, port, negotiated):
    with filtered.open('rb') as source:
        analyze(source, calls, ng_port=port)
        source.seek(0)
        _, _, requests, replies = collect(source, port)
    decode = runpy.run_path(str(Path(bridge_internal_latency.__file__).parents[1]
                               / 'check-p7-media-call-correlation.py'))['decode']
    uac = dict(negotiated[UAC, SBC])
    uas = dict(negotiated[SBC, UAS])
    bindings = {}
    for token, packet in requests.items():
        offer = decode(packet.payload)
        if offer.get('command') != 'offer':
            continue
        answer = decode(replies[token].payload)
        a = sdp_port(offer['sdp'].encode(), b'192.168.56.10')
        c = sdp_port(answer['sdp'].encode(), b'192.168.56.20')
        b, d = uac.pop(a), uas.pop(c)
        bindings[UAC, SBC, (a, b)] = ('g711_para_g729', a, False)
        bindings[SBC, UAS, (c, d)] = ('g711_para_g729', a, True)
        bindings[UAS, SBC, (d, c)] = ('g729_para_g711', a, False)
        bindings[SBC, UAC, (b, a)] = ('g729_para_g711', a, True)
    if uac or uas or len(bindings) != 4 * calls:
        raise ValueError('Vínculo SDP/NG incompleto')
    return bindings


def stream_epochs(capture, specifications, ports):
    # A primeira posição de amostra pode chegar depois do primeiro pacote capturado.
    observed = {}
    with capture.open('rb', buffering=1024 * 1024) as source:
        for _, pair, endpoints, _, ts, _, _ in media_packets(source, specifications, ports, ethernet=True):
            key = (*pair, endpoints)
            base, minimum = observed.setdefault(key, (ts, 0))
            ticks = ((ts - base + 2**31) % 2**32) - 2**31
            if ticks % 160:
                raise ValueError('Timestamp de origem fora da cadência verificada')
            if ticks < minimum:
                observed[key] = base, ticks
    return {key: (base + minimum) % 2**32 for key, (base, minimum) in observed.items()}


def transit(capture, specifications, ports, bindings, *, calls, frames, start, end):
    epochs = stream_epochs(capture, specifications, ports)
    if set(epochs) != set(bindings):
        raise ValueError("Uma perna anunciada não tem origem RTP comprovada")
    pending = {}
    counts = Counter()
    matched = defaultdict(lambda: bytearray((frames + 7) // 8))
    delays = {direction: array('Q') for direction in ('g711_para_g729', 'g729_para_g711')}
    with capture.open('rb', buffering=1024 * 1024) as source:
        for at, pair, endpoints, _, ts, _, _ in media_packets(source, specifications, ports, ethernet=True):
            stream = (*pair, endpoints)
            direction, flow, output = bindings[stream]
            ticks = (ts - epochs[stream]) % 2**32
            index, remainder = divmod(ticks, 160)
            if remainder or index >= frames:
                raise ValueError('Posição RTP fora do patamar comprovado')
            key = direction, flow, index
            existing = pending.pop(key, None)
            if existing is None:
                pending[key] = output, at
                if len(pending) > calls * 200:
                    raise ValueError('Posição de quadro entre pernas sem correspondência dentro do limite')
                continue
            other_output, previous = existing
            if output == other_output:
                raise ValueError('Timestamp RTP repetido na mesma perna')
            first, last = (previous, at) if output else (at, previous)
            if last < first:
                raise ValueError('Quadro de saída anterior à entrada capturada')
            seen = matched[direction, flow]
            byte, bit = divmod(index, 8)
            mask = 1 << bit
            if seen[byte] & mask:
                raise ValueError('Posição RTP já pareada nessa direção')
            seen[byte] |= mask
            counts[direction, flow] += 1
            if start <= first < end:
                delays[direction].append(last - first)
    if pending or len(counts) != 2 * calls or set(counts.values()) != {frames}:
        raise ValueError('Nem todos os quadros têm identidade e origem comprovadas nas duas pernas')
    if any(not values for values in delays.values()):
        raise ValueError('Janela de medição vazia')
    return {key: dict(percentiles(values), max=max(values)/1_000_000,
                      quadros_na_janela=len(values), quadros_pareados=calls * frames)
            for key, values in delays.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("capture", type=Path)
    parser.add_argument("proof", type=Path)
    args = parser.parse_args()
    d = json.loads(args.proof.read_bytes())
    if d['topologia'] != 'local-bridge' or not d['quality_valid'] or not d['hold']['rtp']['valid']:
        raise ValueError('Medição exige duas pernas locais no mesmo PCAP e prova válida de áudio')
    hold = d['hold']
    with args.capture.open('rb', buffering=1024 * 1024) as source:
        digest = file_digest(source,'sha256').hexdigest()
    if digest != hold['rtp']['pcap_sha256']:
        raise ValueError('SHA-256 da captura diverge da prova')
    codec, calls = d['rc2_codec'], hold['calls']
    port = d['rc2']['ng_port']
    if port not in (22230, 22231):
        raise ValueError('Porta NG incompatível com RC.2 local')
    with TemporaryDirectory() as temporary:
        filtered = Path(temporary) / 'sip-ng.pcap'
        filter_args = ['tcpdump', '-n', '-r', str(args.capture), '-w', '-']
        if getattr(os, 'geteuid', lambda: None)() == 0:
            # A leitura offline também roda em contêiner sem CAP_SETUID.
            filter_args.extend(('-Z', 'root'))
        filter_args.append(f'udp port 5060 or udp port {port}')
        with filtered.open('wb') as output:
            subprocess.run(filter_args, stdout=output, check=True)
        ports = sdp_ports(filtered, CODECS[codec], calls)
        bindings = correlate(filtered, calls, port, ports)
        with filtered.open('rb') as source:
            filtered_digest = file_digest(source, 'sha256').hexdigest()
    delays = transit(
        args.capture, legs(codec), ports, bindings,
        calls=calls, frames=hold['media_s'] * 50,
        start=hold['sip']['window_start_ns'], end=hold['sip']['window_end_ns'],
    )
    print(json.dumps({'codec':codec,'calls':calls,'latency_ms':delays,'pcap_sha256':digest,
                      'pcap_sip_ng_sha256':filtered_digest,
                      'alinhamento':'posição do quadro em cada fluxo com início e duração validados no relatório de áudio'},indent=2))


if __name__ == '__main__':
    main()
