"""Mídia funcional RC.2 para o canário P4, sem métricas de capacidade."""
from hashlib import sha256
from pathlib import Path
from runpy import run_path
import select
import struct
import sys
import time

from bridge_config import REPO, SBC_IP
import media


CODECS = ("PCMA", "G729")
PAYLOAD_TYPES = (8, 18)
FREQUENCIES = (440, 560, 640, 720, 800, 960, 1040, 1200)
FRAMES = 50
FRAME_BYTES = (160, 20)


def build_sdp(leg):
    leg.version += 1
    address, port = leg.rtp.getsockname()
    codec, payload_type = CODECS[leg.side], PAYLOAD_TYPES[leg.side]
    return "\r\n".join(("v=0", f"o=lab {9000 + leg.side} {leg.version} IN IP4 {address}",
                        "s=luminor-rc2", f"c=IN IP4 {address}", "t=0 0",
                        f"m=audio {port} RTP/AVP {payload_type}",
                        f"a=rtpmap:{payload_type} {codec}/8000", "a=ptime:20", "a=sendrecv", ""))


def establish(call, sip):
    caller, callee = call.legs
    cseq, _ = caller.send_request("INVITE", body=build_sdp(caller))
    invite = sip["forwarded_invite"](caller, callee)
    callee.relay_port = sip["validate_sdp"](invite.body, "sendrecv", PAYLOAD_TYPES[1])
    callee.call_id = invite.fields["call-id"]
    if callee.call_id == caller.call_id:
        raise ValueError("RC.2 exige Call-IDs independentes nas duas pernas SIP")
    callee.origin = f"{invite.fields['to']};tag={callee.local_tag}"
    callee.destination = invite.fields["from"]
    callee.uri = sip["contact"](invite.fields)
    callee.route = invite.fields.get("record-route")
    callee.send_reply(invite, "200 OK", body=build_sdp(callee))
    response = sip["expect"](caller.sip, "SIP/2.0", cseq=f"{cseq} INVITE", status=200, call_id=caller.call_id)
    caller.relay_port = sip["validate_sdp"](response.body, "sendrecv", PAYLOAD_TYPES[0])
    caller.destination = response.fields["to"]
    caller.uri = sip["contact"](response.fields)
    caller.route = response.fields.get("record-route")
    caller.send_request("ACK", cseq=cseq)
    sip["expect"](callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)


def renegotiate(call, sip, pending):
    caller, callee = call.legs
    cseq, _ = caller.send_request("INVITE", body=build_sdp(caller))
    invite = sip["forwarded_invite"](caller, callee, call_id=callee.call_id)
    if (sip["validate_sdp"](invite.body, "sendrecv", PAYLOAD_TYPES[1]) != callee.relay_port
            or f";tag={callee.local_tag}" not in invite.fields["to"]):
        raise ValueError("reoferta RC.2 alterou a porta ou a identidade da perna de saída")
    pending()
    callee.send_reply(invite, "200 OK", body=build_sdp(callee))
    response = sip["expect"](caller.sip, "SIP/2.0", status=200, cseq=f"{cseq} INVITE", call_id=caller.call_id)
    if (sip["validate_sdp"](response.body, "sendrecv", PAYLOAD_TYPES[0]) != caller.relay_port
            or response.fields["to"] != caller.destination):
        raise ValueError("resposta RC.2 alterou a porta ou a identidade da perna de entrada")
    caller.send_request("ACK", cseq=cseq)
    sip["expect"](callee.sip, "ACK", cseq=invite.fields["cseq"].replace("INVITE", "ACK"), call_id=callee.call_id)


def capture_bytes(packets):
    return sha256(b"".join(packets)).hexdigest()


class ToneMedia:
    def __init__(self, output, reference):
        directory = output / "tones"
        directory.mkdir()
        self.phases = []
        self.fixtures = []
        self.fixture_artifacts = []
        self.sequences = {}
        for index, hz in enumerate(FREQUENCIES):
            side = index % 2
            path = directory / f"{index}-{hz}.bin"
            if side == 0:
                media.ensure_g711(path, "PCMA", hz, FRAMES / 50)
            else:
                media.ensure_g729(path, reference, hz, FRAMES / 50)
            whole_file = path.read_bytes()
            sent = whole_file[:FRAMES * FRAME_BYTES[side]]
            self.fixtures.append(sent)
            self.fixture_artifacts.append({"path": f"tones/{path.name}", "frequency_hz": hz,
                                           "file_bytes": len(whole_file), "file_sha256": sha256(whole_file).hexdigest(),
                                           "tx_bytes": len(sent), "tx_sha256": sha256(sent).hexdigest()})

    def sample(self, stage, active, retired=()):
        monitored = {leg.rtp: (index, side) for index, call in (*active, *retired)
                     for side, leg in enumerate(call.legs)}
        traces = {(index, side): [] for index, side in monitored.values()}
        sent = {(index, side): [] for index, side in monitored.values()}
        started = time.time()
        deadline = time.monotonic()
        for frame in range(FRAMES):
            for index, call in active:
                sequence = self.sequences.get(index, 1000)
                for side, leg in enumerate(call.legs):
                    data = self.fixtures[2 * index + side]
                    size = FRAME_BYTES[side]
                    packet = struct.pack("!BBHII", 0x80, PAYLOAD_TYPES[side], sequence % 65536,
                                         sequence * 160 % (1 << 32), call.source_id(side))
                    packet += data[frame * size:(frame + 1) * size]
                    leg.rtp.sendto(packet, (SBC_IP, leg.relay_port))
                    sent[index, side].append(packet)
                self.sequences[index] = sequence + 1
            deadline += 0.020
            self.receive(monitored, traces, deadline)
        self.receive(monitored, traces, time.monotonic() + 0.20)
        ended = time.time()
        flows = []
        for index, call in (*active, *retired):
            for side, leg in enumerate(call.legs):
                outgoing, incoming = sent[index, side], traces[index, side]
                local = list(leg.rtp.getsockname())
                relay = [SBC_IP, leg.relay_port]
                if any(source != tuple(relay) for _, source in incoming):
                    raise ValueError(f"{stage}: egresso recebido de tupla inesperada na lane {index}")
                flows.append({"lane": index, "side": side, "local": local, "relay": relay,
                              "tx_count": len(outgoing), "tx_sha256": capture_bytes(outgoing),
                              "rx_count": len(incoming), "rx_sha256": capture_bytes([data for data, _ in incoming])})
        self.phases.append({"name": stage, "start_epoch": started, "end_epoch": ended, "flows": flows})

    @staticmethod
    def receive(monitored, traces, deadline):
        while time.monotonic() < deadline:
            ready, _, _ = select.select(monitored, [], [], max(0, deadline - time.monotonic()))
            for sock in ready:
                traces[monitored[sock]].append(sock.recvfrom(8192))
                if len(traces[monitored[sock]]) > FRAMES * 2:
                    raise ValueError("rajada RTP excedeu o limite do canário RC.2")

    def evidence(self):
        return {"frames_per_phase": FRAMES, "fixtures": self.fixture_artifacts, "phases": self.phases}


def media_auditor():
    candidate = Path(__file__).resolve().parents[1] / "candidate"
    sys.path.insert(0, str(candidate))
    return run_path(str(candidate / "audit_codec_audio.py"))


def verify_phase_plan(phases, lifecycle, tail_at):
    first_ack = max(max(lane["active"]["cycles"][0]["ack_at"]) for lane in lifecycle)
    cancelled_offers = [lane["cancelled"]["invite_at"] for lane in lifecycle]
    reoffers = [lane["active"]["cycles"][1]["invite_at"] for lane in lifecycle]
    byes = [lane["active"]["bye_at"] for lane in lifecycle]
    expected = [("before-cancel", first_ack, cancelled_offers[0])]
    for lane, next_offer in zip(lifecycle, [*cancelled_offers[1:], reoffers[0]], strict=True):
        cut = lane["cancelled"]
        settled = max(cut["delete_confirmed_at"], *cut["ack_at"], *(leg["cancel_ok_at"] for leg in cut["legs"]))
        expected.append((f'after-cancel-{lane["uac"]}', settled, next_offer))
    for lane, next_request in zip(lifecycle, [*reoffers[1:], byes[0]], strict=True):
        cycle = lane["active"]["cycles"][1]
        expected.extend(((f'reoffer-pending-{lane["uac"]}', cycle["offer"]["confirmed_at"], cycle["answer_at"]),
                         (f'after-reoffer-{lane["uac"]}', max(cycle["ack_at"]), next_request)))
    expected.extend((f'after-bye-{lane["uac"]}', lane["active"]["delete_confirmed_at"], next_request)
                    for lane, next_request in zip(lifecycle, [*byes[1:], tail_at], strict=True))
    if [phase["name"] for phase in phases] != [name for name, _, _ in expected]:
        raise ValueError("canário RC.2 sem todas as fases esperadas do ciclo SIP")
    for phase, (name, lower, upper) in zip(phases, expected, strict=True):
        if not lower <= phase["start_epoch"] < phase["end_epoch"] <= upper:
            raise ValueError(f"janela de mídia fora da transação SIP/NG: {name}")
    for previous, current in zip(phases, phases[1:]):
        if previous["end_epoch"] > current["start_epoch"]:
            raise ValueError("janelas RC.2 sobrepostas ou fora de ordem")


def verify_tone(auditor, samples, frequency, codec):
    window = auditor["WINDOW"]
    preroll = window if codec == "G729" else 0
    windows, matched = auditor["tones"](samples[preroll:], frequency)
    if windows < 2 or matched != windows:
        raise ValueError(f"tom RC.2 de {frequency} Hz presente em {matched}/{windows} janelas")
    most_unwanted = 0.0
    for start in range(preroll, len(samples) - window + 1, window):
        segment = samples[start:start + window]
        mean = sum(segment) / window
        centered = [value - mean for value in segment]
        energy = sum(value**2 for value in centered)
        most_unwanted = max(most_unwanted, *(auditor["TONE_FRACTION"](centered, other, energy)
                                             for other in FREQUENCIES if other != frequency))
    if most_unwanted >= 0.05:
        raise ValueError("energia de outro diálogo ou direção na trilha RC.2")
    return {"windows": windows, "matched": matched, "frequency_hz": frequency,
            "preroll_samples": preroll, "max_unwanted_tone_fraction": most_unwanted}


def verify_media(packets, lifecycle, evidence, tail_at):
    auditor = media_auditor()
    phases = evidence["phases"]
    if not phases:
        raise ValueError("canário RC.2 sem amostras de mídia")
    ordered = sorted(packets, key=lambda packet: packet.time)
    closed = {tuple(lane["active"]["cycles"][0][feature]["endpoint"]): lane["active"]["delete_confirmed_at"]
              for lane in lifecycle for feature in ("answer", "offer")}
    for packet in ordered:
        deleted = closed.get((packet.dst, packet.dport))
        if deleted is not None and deleted < packet.time < tail_at:
            raise ValueError("egresso RTP residual após DELETE no canário RC.2")
    results = []
    for phase in phases:
        start, end = phase["start_epoch"], phase["end_epoch"]
        if not start < end < tail_at:
            raise ValueError("janela de mídia RC.2 inválida")
        by_tuple = {}
        by_local = {}
        relay_sockets = set()
        expected_legs = {(index, side) for index in range(len(lifecycle)) for side in range(len(CODECS))}
        observed_legs = [(flow["lane"], flow["side"]) for flow in phase["flows"]]
        if len(observed_legs) != len(expected_legs) or set(observed_legs) != expected_legs:
            raise ValueError("fase RC.2 perdeu ou duplicou a observação de uma perna")
        for flow in phase["flows"]:
            side = flow["side"]
            lane = lifecycle[flow["lane"]]
            feature = "answer" if side == 0 else "offer"
            cycles = lane["active"]["cycles"]
            established = cycles[0][feature]
            local, relay = tuple(flow["local"]), tuple(flow["relay"])
            if (local != tuple(established["endpoint"]) or relay != (SBC_IP, established["relay_port"])
                    or any(cycle[feature]["endpoint"] != list(local) or cycle[feature]["relay_port"] != relay[1]
                           for cycle in cycles)):
                raise ValueError("tupla RTP RC.2 divergente do SDP/NG negociado")
            if local in by_local or relay in relay_sockets:
                raise ValueError("tupla RTP compartilhada entre lanes RC.2")
            by_local[local] = flow, relay
            relay_sockets.add(relay)
            by_tuple[local + relay] = []
            by_tuple[relay + local] = []
        negotiated_sockets = by_local.keys() | relay_sockets
        for packet in ordered:
            if not start <= packet.time <= end:
                continue
            source, dest = (packet.src, packet.sport), (packet.dst, packet.dport)
            if source + dest in by_tuple:
                by_tuple[source + dest].append(packet.data)
            elif source in negotiated_sockets or dest in negotiated_sockets:
                raise ValueError("tráfego RTP RC.2 usou uma tupla alheia")
        rows = []
        for local, (flow, relay) in by_local.items():
            side = flow["side"]
            lane = lifecycle[flow["lane"]]
            active = end < lane["active"]["bye_at"]
            if not active and start <= lane["active"]["delete_confirmed_at"]:
                raise ValueError("atividade da lane RC.2 divergente do ciclo BYE/DELETE")
            tx, rx = by_tuple[local + relay], by_tuple[relay + local]
            expected = FRAMES if active else 0
            if (len(tx) != expected or len(rx) != expected or flow["tx_count"] != expected
                    or flow["rx_count"] != expected
                    or capture_bytes(tx) != flow["tx_sha256"] or capture_bytes(rx) != flow["rx_sha256"]):
                raise ValueError(f'{phase["name"]}: mídia ausente, residual ou divergente do socket na lane {flow["lane"]}')
            if not active:
                rows.append({**flow, "silence_after_delete": True})
                continue
            codec = CODECS[side]
            decoded = []
            for packets_in_direction in (tx, rx):
                frames = [auditor["rtp_frame"](packet, codec) for packet in packets_in_direction]
                if not all(frames) or len({key[2] for key, _ in frames}) != 1:
                    raise ValueError("codec RTP ou SSRC incoerente na direção RC.2")
                contiguous = auditor["longest_contiguous"](frames)
                if len(contiguous) != len(frames):
                    raise ValueError("lacuna, duplicação ou reordenação RTP na direção RC.2")
                decoded.append(auditor["decode"](codec, b"".join(contiguous)))
            own_hz = FREQUENCIES[2 * flow["lane"] + side]
            peer_hz = FREQUENCIES[2 * flow["lane"] + 1 - side]
            rows.append({**flow, "codec": codec, "tx_tone": verify_tone(auditor, decoded[0], own_hz, codec),
                         "rx_tone": verify_tone(auditor, decoded[1], peer_hz, codec)})
        results.append({"name": phase["name"], "start_epoch": start, "end_epoch": end, "flows": rows})
    return results
