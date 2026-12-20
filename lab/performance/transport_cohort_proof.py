"""Valide as duas pernas SIP/TCP e a mídia PCMA de uma coorte isolada."""
from collections import defaultdict
import re
import subprocess
import xml.etree.ElementTree as ET

from bridge_internal_latency import NG_PORT, percentiles
from cohort_ng import verify_ng_lifecycle
from hold_sip import FIELDS, LEGS, SBC, UAC, UAS, Packet, analyze, joint_window
from rc2_routed_media import Leg, Stream, media_packets


def value(node, name):
    field = node.find(f".//field[@name='{name}']")
    return field.get("show", "") if field is not None else ""


def dissect(packet, *, via="TCP", map_endpoints=None):
    # Um segmento pode concluir várias PDUs e outra PDU pode ocupar vários segmentos.
    source = value(packet, "ip.src")
    target = value(packet, "ip.dst")
    if map_endpoints is not None:
        source, target = map_endpoints(source, target, int(value(packet, "tcp.srcport")), int(value(packet, "tcp.dstport")))
    epoch = value(packet, "frame.time_epoch")
    for sip in packet.findall("proto[@name='sip']"):
        if value(sip, "sip.Via.transport").upper() != via:
            raise ValueError(f"Transporte da Via SIP incompatível com {via}")
        message = Packet.from_fields("\t".join([epoch, source, *[value(sip, name) for name in FIELDS[2:]]]))
        body = sip.find(".//proto[@name='sdp']")
        media_port = None
        if body is not None:
            address = [f.get("show") for f in body.findall(".//field[@name='sdp.connection_info']")]
            media = [f.get("show") for f in body.findall(".//field[@name='sdp.media']")]
            if address != [f"IN IP4 {source}"] or len(media) != 1:
                raise ValueError("Endereço ou quantidade de mídias SDP inesperados")
            match = re.fullmatch(r"audio ([0-9]+) RTP/AVP 8", media[0])
            if not match or not 1 <= int(match[1]) <= 65535:
                raise ValueError("SDP não anunciou exclusivamente PCMA/PT 8")
            attributes = [f.get("show", "").lower() for f in body.iter("field")
                          if f.get("name") in ("sdp.session_attr", "sdp.media_attr")]
            if any(attr in ("inactive", "recvonly", "sendonly") for attr in attributes):
                raise ValueError("SDP incompatível com áudio bidirecional")
            mappings = [attr for attr in attributes if attr.startswith("rtpmap:")]
            if any(m != "rtpmap:8 pcma/8000" for m in mappings):
                raise ValueError("Mapeamento dinâmico divergente do PCMA")
            media_port = int(match[1])
        yield target, message, media_port


def messages(capture, tshark="tshark", *, decode_as=(), display="tcp && sip", via="TCP", map_endpoints=None):
    command = [tshark, "-n", "-2", "-r", str(capture), "-o", "tcp.desegment_tcp_streams:TRUE",
               "-o", "sip.desegment_headers:TRUE", "-o", "sip.desegment_body:TRUE",
               *decode_as, "-Y", display, "-T", "pdml"]
    with subprocess.Popen(command, stdout=subprocess.PIPE) as process:
        try:
            for _, node in ET.iterparse(process.stdout):
                if node.tag == "packet":
                    yield from dissect(node, via=via, map_endpoints=map_endpoints)
                    node.clear()
            if process.wait():
                raise ValueError("Falha na dissecação SIP/TCP pelo tshark")
        except ET.ParseError as error:
            raise ValueError("Dissecação PDML incompleta") from error
        finally:
            if process.poll() is None:
                process.kill()


def signaling(events, calls):
    packets = defaultdict(list)
    offers, answers = {}, {}
    for target, message, port in events:
        pair = (message.source, target)
        leg = next((name for name in ("uac", "uas")
                    if pair == LEGS[name] or pair == LEGS[name][::-1]), None)
        if leg is None:
            raise ValueError("Mensagem SIP fora das pernas autorizadas")
        packets[leg].append(message)
        is_offer = message.request == "INVITE"
        is_answer = message.status == 200 and message.method == "INVITE"
        if (is_offer or is_answer) != (port is not None):
            raise ValueError("Presença de SDP incompatível com oferta ou resposta")
        if port is not None:
            group = offers if is_offer else answers
            key = leg, message.call_id
            if key in group:
                raise ValueError("Oferta ou resposta SIP/TCP duplicada")
            group[key] = (port, message.at)
    reports = [analyze(packets[leg], calls, 2, leg) for leg in ("uac", "uas")]
    if any(report["retransmissions"] for report in reports):
        raise ValueError("Transação SIP repetida na coorte TCP")
    if (offers.keys() != answers.keys() or len(offers) != 2*calls or
            len({call for _, call in offers}) != 2*calls):
        raise ValueError("Identidade ou cardinalidade dos diálogos B2BUA divergente")
    ports = defaultdict(dict)
    for (leg, call), (source, _) in offers.items():
        pair = LEGS[leg]
        peer, _ = answers[leg, call]
        ports[pair][(source, peer)] = ports[pair[::-1]][(peer, source)] = call
    if any(len({src for src, _ in group}) != calls for group in ports.values()):
        raise ValueError("Reutilização de portas SDP na coorte")
    return joint_window(*reports, 2), ports, offers


def pair_dialogs(lifecycle, ports, offers, *, proxy_timing=False):
    latencies = []
    for session in lifecycle.values():
        uac = ports[UAC, SBC][session["porta_uac"], session["relay_uac"]]
        uas = ports[SBC, UAS][session["relay_uas"], session["porta_uas"]]
        delta = offers["uas", uas][1] - offers["uac", uac][1]
        if delta <= 0:
            raise ValueError("Ordem temporal das PDUs INVITE não é estritamente crescente")
        session.update(call_id_uac=uac, call_id_uas=uas)
        session["invite_entre_proxies_ns" if proxy_timing else "invite_interno_ns"] = delta
        latencies.append(delta)
    definition = ("INVITE completo no TCP claro em 5070 até o INVITE completo no TCP claro em 5071" if proxy_timing
                  else "último segmento que completa o INVITE de ingresso até o que completa o de egresso")
    return {"definicao": definition,
            "amostras": len(latencies), "ms": percentiles(latencies)}


def verify_forwarding(sessions, streams):
    # As fontes de todas as chamadas tocam o mesmo tom na mesma direção.
    # Concilie também a identidade RTP para detectar a troca de áudio entre chamadas.
    for source, destination in ((UAC, UAS), (UAS, UAC)):
        origins = set()
        for session in sessions.values():
            uac = (session["porta_uac"], session["relay_uac"])
            uas = (session["porta_uas"], session["relay_uas"])
            before, after = (uac, uas) if source == UAC else (uas, uac)
            inbound = streams[(source, SBC), before]
            outbound = streams[(SBC, destination), after[::-1]]
            if inbound != outbound or inbound in origins:
                raise ValueError("Identidade RTP ambígua ou cruzada entre diálogos")
            origins.add(inbound)


def media_window(sip, samples):
    # O ACK confirma o diálogo. A consulta NG observa a mídia já em trânsito.
    start = max(sip["plateau_start_ns"], min(sample["captured_ns"] for sample in samples.values()))
    end = start + 2_000_000_000
    if end > sip["plateau_end_ns"]:
        raise ValueError("A janela RTP ultrapassa o patamar SIP da coorte")
    return start, end


def inspect(capture, calls, samples, hashes, *, events=None, proxy_timing=False):
    sip, ports, offers = signaling(messages(capture) if events is None else events, calls)
    lifespan = verify_ng_lifecycle(capture, NG_PORT, dict(ports[UAC, SBC].keys()), dict(ports[UAS, SBC].keys()),
                                   {call: row["portas"] for call, row in samples.items()})
    latency = pair_dialogs(lifespan, ports, offers, proxy_timing=proxy_timing)
    direct = subprocess.check_output(["tshark", "-n", "-r", str(capture), "-Y",
        f"(ip.addr == {UAC} && ip.addr == {UAS}) || (udp && udp.port == 5060)", "-T", "fields", "-e", "frame.number"])
    if direct.strip():
        raise ValueError("Tráfego direto entre as pontas ou sinalização UDP na coorte TCP")
    window = media_window(sip, samples)
    sip.update(window_start_ns=window[0], window_end_ns=window[1])
    specs = {pair: Leg(f"{pair[0]}>{pair[1]}", 8, 160, "alaw", 440 if UAC == pair[0] or UAS == pair[1] else 880,
                       pair[0] == SBC) for pair in ports}
    streams, extents = {}, {}
    with capture.open("rb") as source:
        for at, pair, key, seq, ts, ssrc, audio in media_packets(source, specs, ports, ethernet=True):
            flow = pair, key
            if flow not in streams:
                streams[flow] = Stream(seq, ts, ssrc, 200)
                extents[flow] = [at, at]
            extents[flow][1] = at
            streams[flow].add(seq, ts, ssrc, audio, at, window[0] <= at < window[1])
    sample_by_relay = {p: row["captured_ns"] for row in samples.values() for p in row["portas"]}
    result = defaultdict(list)
    identities = {}
    for pair, dialogs in ports.items():
        for key, call in dialogs.items():
            flow = pair, key
            relay = key[0] if pair[0] == SBC else key[1]
            if flow not in streams or not extents[flow][0] < sample_by_relay[relay] < extents[flow][1]:
                raise ValueError("Snapshot NG não ocorreu durante o fluxo RTP anunciado")
            proof = streams[flow].finish(window)
            origin = UAC if pair in ((UAC, SBC), (SBC, UAS)) else UAS
            if proof["payload_sha256"] != hashes[origin]:
                raise ValueError("Conteúdo de áudio divergente da fonte PCMA")
            identities[flow] = (proof["ssrc"], proof["seq"], proof["timestamp"])
            result[specs[pair].name].append(dict(proof, portas=key, call_id=call))
    verify_forwarding(lifespan, identities)
    metric = "latencia_entre_proxies" if proxy_timing else "latencia_interna"
    return {"sip": sip, "ng_por_sessao": lifespan, metric: latency, "rtp": result}
