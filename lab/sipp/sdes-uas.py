"""Answer one lab SIP call and exchange authenticated PCMA over SDES-SRTP."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager, nullcontext
import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import ssl
import struct
import threading
import time

from pylibsrtp import Policy, Session

PEER_REJECT_MODES = ("peer-reject", "peer-reject-change")
LOCAL_REJECT_MODES = ("reject-offer", "reject-codec", "relay-timeout")
BAD_ANSWERS = ("answer-plain", "answer-bad-key", "answer-empty")
TERMINATING_REINVITES = ("answer-timeout", *BAD_ANSWERS, "answer-silent", "answer-481")
REVERSE_BAD_ANSWERS = tuple(f"reverse-{mode}" for mode in BAD_ANSWERS)
REVERSE_REINVITES = ("reverse", "reverse-change", "reverse-flow-closed", "reverse-withdraw", *REVERSE_BAD_ANSWERS)
MEDIA_CHANGE_MODES = ("compatible-change", "reverse-change")
REKEY_AUDIO_PREFIX = b"\xd5" * 16


@contextmanager
def suspend_lab_relay():
    pid = int(os.environ["LUMINOR_LAB_RELAY_PID"])
    process = Path(f"/proc/{pid}")
    namespace = Path("/proc/self/ns/net").readlink()
    fd = os.pidfd_open(pid)
    try:
        if (namespace == Path("/proc/1/ns/net").readlink() or
                namespace != (process / "ns/net").readlink() or
                (process / "comm").read_text().strip() != "rtpengine"):
            raise RuntimeError("expected the RTPengine process in the isolated lab namespace")
        signal.pidfd_send_signal(fd, signal.SIGSTOP)
        try:
            # SIGSTOP can still be pending in a relay worker when the sender returns.
            tasks = process / "task"
            deadline = time.monotonic() + 2
            while True:
                threads = set(tasks.iterdir())
                try:
                    stopped = all(thread.joinpath("stat").read_text().rpartition(") ")[2].startswith("T ")
                                  for thread in threads)
                except FileNotFoundError:
                    stopped = False
                if threads and stopped and set(tasks.iterdir()) == threads:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError("RTPengine did not stop all lab workers")
                time.sleep(0.005)
            yield
        finally:
            signal.pidfd_send_signal(fd, signal.SIGCONT)
    finally:
        os.close(fd)


def message(stream):
    start = stream.readline().decode("ascii").strip()
    if not start:
        raise RuntimeError("SIP connection closed")
    headers = {}
    while line := stream.readline().strip():
        name, value = line.decode("ascii").split(":", 1)
        headers[name.lower()] = value.strip()
    return start.split()[1 if start.startswith("SIP/2.0 ") else 0], headers, stream.read(int(headers.get("content-length", "0"))).decode("ascii")


def reply(connection, headers, address, body="", *, status="200 OK"):
    to = headers["to"]
    if ";tag=" not in to:
        to += ";tag=sdes-lab"
    lines = [f"SIP/2.0 {status}", f"Via: {headers['via']}", f"From: {headers['from']}",
             f"To: {to}", f"Call-ID: {headers['call-id']}", f"CSeq: {headers['cseq']}",
             f"Contact: <sips:7000@{address}:5061>"]
    if body:
        lines.append("Content-Type: application/sdp")
    lines += [f"Content-Length: {len(body)}", "", body]
    connection.sendall("\r\n".join(lines).encode("ascii"))


def send_request(connection, address, origin, contact, call_id, method, uri, destination, sequence, body="", *,
                 branch=None, extra_headers=(), content_type="application/sdp"):
    if branch is None:
        branch = os.urandom(12).hex()
    lines = [f"{method} {uri} SIP/2.0", f"Via: SIP/2.0/TLS {address}:5061;branch=z9hG4bK{branch}",
             f"From: {origin}", f"To: {destination}", f"Call-ID: {call_id}",
             f"CSeq: {sequence} {method}", f"Contact: {contact}", "Max-Forwards: 70"]
    lines.extend(extra_headers)
    if body:
        lines.append(f"Content-Type: {content_type}")
    lines += [f"Content-Length: {len(body)}", "", body]
    connection.sendall("\r\n".join(lines).encode("ascii"))
    return branch


def final_response(stream, expected="200"):
    status, headers, body = message(stream)
    while status.startswith("1"):
        status, headers, body = message(stream)
    if status != expected:
        raise RuntimeError(f"expected {expected}, received {status}")
    return headers, body


def send_tone(media, destination, session, samples, first_sequence, delay, mark_start):
    time.sleep(delay)
    start = time.monotonic()
    for index in range(200):
        sequence = first_sequence + index
        header = struct.pack("!BBHII", 128, 8, sequence, sequence * 160, 0x12345678)
        start_sample = index * 160
        payload = samples[start_sample:start_sample + 160]
        if mark_start and index == 0:
            payload = REKEY_AUDIO_PREFIX + payload[len(REKEY_AUDIO_PREFIX):]
        packet = header + payload
        media.sendto(session.protect(packet) if session else packet, destination)
        time.sleep(max(0, start + (index + 1) / 50 - time.monotonic()))


def receive_tone(media, destination, session, wait_for_start):
    packets = {}
    start_sequence = None
    while len(packets) < 200:
        encrypted, source = media.recvfrom(2048)
        if source != destination:
            raise RuntimeError(f"unexpected SRTP source {source}")
        packet = session.unprotect(encrypted) if session else encrypted
        if packet[:2] not in (b"\x80\x08", b"\x80\x88") or len(packet) != 172:
            raise RuntimeError("expected PCMA RTP with 160 samples")
        sequence = struct.unpack_from("!H", packet, 2)[0]
        if wait_for_start and start_sequence is None:
            if not packet[12:].startswith(REKEY_AUDIO_PREFIX):
                continue
            start_sequence = sequence
        if start_sequence is not None and (sequence - start_sequence) % 65536 >= 200:
            continue
        packets[sequence] = packet[12:]
    if start_sequence is not None:
        return b"".join(packets[(start_sequence + offset) % 65536] for offset in range(200))
    ordered = sorted(packets)
    if ordered[-1] - ordered[0] != 199:
        raise RuntimeError("SRTP sequence has a gap")
    return b"".join(packets[number] for number in ordered)


def exchange_tones(media, destination, incoming, outgoing, peer, first_sequence=0, *, delay=0, mark_start=False):
    samples = Path(f"{peer}.alaw").read_bytes()
    sender = threading.Thread(target=send_tone, args=(media, destination, outgoing, samples, first_sequence, delay,
                                                    mark_start))
    sender.start()
    try:
        received = receive_tone(media, destination, incoming, mark_start)
    finally:
        sender.join()
    evidence = os.environ.get("LUMINOR_LAB_MEDIA_PATH_EVIDENCE")
    if evidence:
        from rtpengine_ng import request

        call_id, = request("list")["calls"]
        streams = request("query", call_id)["streams"]
        stream, = [item for item in streams if item["rtp"] and item["local_port"] == destination[1]]
        stream["endpoint_port"] = media.getsockname()[1]
        phase = "after" if first_sequence else "before"
        Path(evidence, f"{peer}-{phase}.json").write_text(json.dumps(stream, indent=2) + "\n", encoding="utf-8")
    return received


def send_rekey_audio(media, destination, outgoing, stop, peer):
    samples = Path(f"{peer}.alaw").read_bytes()
    start = time.monotonic()
    for index in range(100):
        sequence = 200 + index
        header = struct.pack("!BBHII", 0x80, 8, sequence, sequence * 160, 0x12345678)
        offset = index * 160
        packet = header + samples[offset:offset + 160]
        media.sendto(outgoing.protect(packet) if outgoing else packet, destination)
        if stop.wait(max(0, start + (index + 1) / 50 - time.monotonic())):
            break


@contextmanager
def rekey_audio(media, destination, outgoing, peer):
    stop = threading.Event()
    with ThreadPoolExecutor(max_workers=1) as executor:
        sender = executor.submit(send_rekey_audio, media, destination, outgoing, stop, peer)
        try:
            time.sleep(0.1)
            yield
        finally:
            stop.set()
            sender.result()
            media.close()


def dtmf_payload(sdp):
    mapping = re.findall(r"^a=rtpmap:(\d+) telephone-event/8000\r?$", sdp, re.M)
    audio = re.search(r"^m=audio [1-9][0-9]* RTP/(?:SAVP|AVP) 8((?: [0-9]+)*)\r?$", sdp, re.M)
    if not audio or audio[1].split() != mapping or len(mapping) > 1:
        raise RuntimeError("expected only PCMA and the configured telephone-event payload")
    if not mapping:
        return None
    payload = int(mapping[0])
    if not 96 <= payload <= 127:
        raise RuntimeError("expected a dynamic telephone-event payload")
    return payload


def with_dtmf(sdp, payload):
    if payload is None:
        return sdp
    return re.sub(r"(RTP/(?:SAVP|AVP) 8)\r\n", rf"\g<1> {payload}\r\n", sdp, count=1) + (
        f"a=rtpmap:{payload} telephone-event/8000\r\na=fmtp:{payload} 0-15\r\n"
    )


def without_dtmf(sdp, payload):
    sdp = re.sub(rf"^(m=audio \d+ RTP/SAVP 8) {payload}\r$", r"\1\r", sdp, flags=re.M)
    return re.sub(rf"^a=(?:rtpmap|fmtp):{payload} [^\r\n]+\r\n", "", sdp, flags=re.M)


def dtmf_media(media, destination, incoming, outgoing, peer, payload, digit, duration, first_sequence):
    samples = Path(f"{peer}.alaw").read_bytes()
    events = []
    early_audio = late_audio = 0
    total_samples = duration * 8
    durations = [*range(160, total_samples, 160), total_samples, total_samples, total_samples]
    event_start = first_sequence + 75
    start = time.monotonic()
    for index in range(150):
        sequence = first_sequence + index
        timestamp, packet_type = sequence * 160, 8
        offset = index * 160
        content = samples[offset:offset + 160]
        event_index = sequence - event_start
        if payload is not None and 0 <= event_index < len(durations):
            timestamp = event_start * 160
            packet_type = payload | (0x80 if event_index == 0 else 0)
            elapsed = durations[event_index]
            content = struct.pack("!BBH", digit, 10 | (0x80 if elapsed == total_samples else 0), elapsed)
        packet = struct.pack("!BBHII", 0x80, packet_type, sequence, timestamp, 0x12345678) + content
        media.sendto(outgoing.protect(packet) if outgoing else packet, destination)
        deadline = start + (index + 1) / 50
        while select.select([media], [], [], max(0, deadline - time.monotonic()))[0]:
            wire, source = media.recvfrom(2048)
            received = incoming.unprotect(wire) if incoming else wire
            if source != destination or received[0] != 0x80:
                raise RuntimeError("unexpected source or header in DTMF media")
            received_type = received[1] & 0x7f
            if received_type == 8:
                if len(received) != 172:
                    raise RuntimeError("expected 160 samples in the authenticated PCMA packet")
                early_audio += index < 25
                late_audio += index >= 125
            else:
                if received_type != payload or len(received) != 16:
                    raise RuntimeError(f"unexpected SRTP payload type {received_type}")
                events.append((received[1], *struct.unpack_from("!HI", received, 2), received[12:]))
    if min(early_audio, late_audio) < 15:
        raise RuntimeError(f"expected PCMA before and after DTMF, received {early_audio}/{late_audio}")
    return events


def probe_withdrawal(media, destination, incoming, outgoing, peer, payload, *, withdrawn):
    digit, remote_digit = (5, 9) if peer == "uac" else (9, 5)
    events = dtmf_media(media, destination, incoming, outgoing, peer, payload, digit, 100, 600 if withdrawn else 200)
    expected = [] if withdrawn else [(remote_digit, duration) for duration in (160, 320, 480, 640, 800, 800, 800)]
    received = [(content[0], struct.unpack_from("!H", content, 2)[0]) for _, _, _, content in events]
    if received != expected:
        raise RuntimeError(f"unexpected authenticated event packets after withdrawal={withdrawn}: {received}")
    print(f"PASS: SRTP PT{payload}, seven sent and {len(received)} received, withdrawal={withdrawn}")


def exercise_dtmf(media, destination, incoming, outgoing, payload, connection, stream, address, dialog, *, caller,
                  reinvite=None):
    peer = "uac" if caller else "uas"
    own_digit, own_duration, remote_digit, remote_duration = (5, 120, 9, 240) if caller else (9, 240, 5, 120)
    local_tag, remote_tag = (dialog["from"], dialog["to"]) if caller else (dialog["to"], dialog["from"])
    call_id = dialog["call-id"]
    contact = f"<sips:{'caller' if caller else '7000'}@{address}:5061>"
    uri = dialog["contact"].split("<", 1)[1].split(">", 1)[0]
    sequence = (3 if reinvite == "compatible-change" else 2) if caller else (21 if reinvite == "reverse-change" else 10)
    first_sequence = 500 if reinvite else 200
    digit, duration = (own_digit, own_duration) if payload is None else (3, 160)
    with ThreadPoolExecutor(max_workers=1) as executor:
        result = executor.submit(dtmf_media, media, destination, incoming, outgoing, peer, payload, own_digit,
                                 own_duration, first_sequence)
        # Keep the first half-second PCMA window clear of the injected event.
        time.sleep(0.7)
        send_request(connection, address, local_tag, contact, call_id, "INFO", uri, remote_tag, sequence,
                     f"Signal={digit}\r\nDuration={duration}\r\n", content_type="application/dtmf-relay")
        status = "200" if payload is None else "488"
        got_reply = False
        got_remote_info = payload is not None
        while not (got_reply and got_remote_info):
            method, headers, body = message(stream)
            if method.startswith("1"):
                continue
            if method == status and not got_reply:
                if body or (headers["call-id"], headers["from"], headers["to"], headers["cseq"]) != (
                        call_id, local_tag, remote_tag, f"{sequence} INFO"):
                    raise RuntimeError("unexpected response to local DTMF INFO")
                got_reply = True
                continue
            if got_remote_info or (
                    method, headers["call-id"], headers["from"], headers["to"], headers.get("content-type")) != (
                        "INFO", call_id, remote_tag, local_tag, "application/dtmf-relay"):
                raise RuntimeError("expected INFO in the negotiated dialogue")
            fields = re.findall(r"^(Signal|Duration)=[ \t]*(\d+)\r?$", body, re.M)
            if len(fields) != 2 or dict(fields) != {"Signal": str(remote_digit), "Duration": str(remote_duration)}:
                raise RuntimeError("unexpected digit or duration in converted INFO")
            reply(connection, headers, address)
            got_remote_info = True
        events = result.result()
    if payload is not None:
        samples = remote_duration * 8
        durations = [*range(160, samples, 160), samples, samples, samples]
        if len(events) != len(durations):
            raise RuntimeError(f"expected {len(durations)} authenticated event packets, received {len(events)}")
        _, first, timestamp, _ = events[0]
        for index, (packet_type, seq, ts, content) in enumerate(events):
            expected = struct.pack("!BBH", remote_digit, 63 | (0x80 if durations[index] == samples else 0), durations[index])
            if (packet_type, seq, ts, content) != (payload | (0x80 if index == 0 else 0), (first + index) % 65536,
                                                   timestamp, expected):
                raise RuntimeError(f"unexpected authenticated RFC 4733 event at packet {index + 1}")
        protection = "SRTP" if incoming else "RTP"
        print(f"PASS: {protection} digit {remote_digit}/{remote_duration} ms verified with three final reports")
        print("PASS: DTMF INFO on the RFC 4733 leg rejected with 488")
    else:
        print(f"PASS: INFO digit {remote_digit}/{remote_duration} ms in the same dialog and no RTP event payload")


def change_media(resources, media, sdp, outgoing, *, keep_old=False):
    address, port = media.getsockname()
    next_media = resources.enter_context(socket.socket(socket.AF_INET, socket.SOCK_DGRAM))
    next_media.bind((address, port + 10))
    next_media.settimeout(media.gettimeout())
    if not keep_old:
        media.close()
    sdp = sdp.replace(f"m=audio {port} ", f"m=audio {port + 10} ")
    if outgoing:
        key = os.urandom(30)
        sdp = re.sub(r"inline:[A-Za-z0-9+/=]+", f"inline:{base64.b64encode(key).decode()}", sdp)
        outgoing = Session(Policy(key, Policy.SSRC_ANY_OUTBOUND))
    return next_media, sdp, outgoing


def incompatible_answer(sdp, mode):
    if mode == "answer-plain":
        return re.sub(r"^a=crypto:[^\r\n]*\r\n", "", sdp, flags=re.M).replace("RTP/SAVP", "RTP/AVP")
    if mode == "answer-bad-key":
        return re.sub(r"inline:[A-Za-z0-9+/=]+", "inline:" + "!" * 40, sdp)
    return ""


def tls_context(directory, name, *, server=False):
    purpose = ssl.Purpose.CLIENT_AUTH if server else ssl.Purpose.SERVER_AUTH
    context = ssl.create_default_context(purpose, cafile=str(directory / "ca.pem"))
    context.verify_mode = ssl.CERT_REQUIRED
    context.load_cert_chain(directory / f"{name}.pem", directory / f"{name}-key.pem")
    return context


def run(address, signaling_port, sbc, answer_mode, reinvite, tls_dir, media_delay, dtmf_info_leg):
    with ExitStack() as resources, socket.socket() as listener, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as media:
        listener.settimeout(20)
        listener.bind((address, signaling_port))
        listener.listen(1)
        media.bind((address, 22000))
        media.settimeout(6)
        connection, _ = listener.accept()
        resources.enter_context(connection)
        connection.settimeout(10)
        if tls_dir:
            context = tls_context(tls_dir, "uas", server=True)
            connection = resources.enter_context(context.wrap_socket(connection, server_side=True))
            print(f"TLS: {connection.version()} from {connection.getpeername()[0]}", flush=True)
        with connection.makefile("rb") as stream:
            method, headers, offer = message(stream)
            if method != "INVITE":
                raise RuntimeError("expected INVITE")
            expected_from = os.environ.get("LUMINOR_LAB_EXPECTED_FROM_URI")
            if expected_from and not headers["from"].startswith(f"<{expected_from}>;tag="):
                raise RuntimeError("expected the authorized From URI on the egress leg")
            ip = re.search(r"^c=IN IP4 ([0-9.]+)\r?$", offer, re.M)
            protocol = "RTP/AVP" if answer_mode == "rtp" else "RTP/SAVP"
            withdraw = reinvite == "reverse-withdraw"
            payload = dtmf_payload(offer) if dtmf_info_leg or withdraw else None
            if withdraw and payload != 101:
                raise RuntimeError("expected initial PT101 in the destination offer")
            if dtmf_info_leg and (payload is None) != (dtmf_info_leg == "callee"):
                raise RuntimeError("unexpected telephone-event negotiation in callee offer")
            extra = "" if payload is None else f" {payload}"
            port = re.search(rf"^m=audio ([0-9]+) {protocol} 8{extra}\r?$", offer, re.M)
            inbound = re.search(r"^a=crypto:(\d+) AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", offer, re.M)
            if not ip or ip[1] != sbc or not port or (answer_mode != "rtp" and not inbound):
                media_lines = [line for line in offer.splitlines() if line.startswith(("c=", "m="))]
                raise RuntimeError(f"expected anchored PCMA offer, received {media_lines}")
            destination = sbc, int(port[1])
            key = os.urandom(30)
            incoming = Session(Policy(base64.b64decode(inbound[2]), Policy.SSRC_ANY_INBOUND)) if inbound else None
            outgoing = Session(Policy(key, Policy.SSRC_ANY_OUTBOUND)) if inbound else None
            if answer_mode in ("plain", "rtp"):
                answer = "\r\n".join(("v=0", f"o=plain 1 1 IN IP4 {address}", "s=SDES lab",
                                      f"c=IN IP4 {address}", "t=0 0", "m=audio 22000 RTP/AVP 8",
                                      "a=rtpmap:8 PCMA/8000", ""))
            else:
                answer = "\r\n".join(("v=0", f"o=sdes 1 1 IN IP4 {address}", "s=SDES lab",
                                      f"c=IN IP4 {address}", "t=0 0", "m=audio 22000 RTP/SAVP 8",
                                      "a=rtpmap:8 PCMA/8000", "a=sendrecv",
                                      f"a=crypto:{inbound[1]} AES_CM_128_HMAC_SHA1_80 inline:{base64.b64encode(key).decode()}",
                                      ""))
            if answer_mode == "no-key":
                answer = re.sub(r"^a=crypto:[^\r\n]*\r\n", "", answer, flags=re.M)
            elif answer_mode == "bad-key":
                answer = re.sub(r"inline:[A-Za-z0-9+/=]+", "inline:" + "!" * 40, answer)
            if answer_mode in ("mixed", "disabled-video"):
                if not re.search(r"^m=video [1-9][0-9]* RTP/SAVP 31\r?$", offer, re.M):
                    raise RuntimeError("expected active SRTP video in mixed fixture")
                video_port = 0 if answer_mode == "disabled-video" else 22002
                answer += f"m=video {video_port} RTP/AVP 31\r\na=rtpmap:31 H261/90000\r\n"
            answer = with_dtmf(answer, payload)
            reply(connection, headers, address, answer)
            if answer_mode not in ("secure", "disabled-video", "rtp"):
                print(f"Sent incompatible 200 in {answer_mode} mode", flush=True)
                invite_seq = headers["cseq"].split()[0]
                expected_to = headers["to"]
                if ";tag=" not in expected_to:
                    expected_to += ";tag=sdes-lab"
                identity = (headers["call-id"], headers["from"], expected_to)
                method, ack, _ = message(stream)
                if (method != "ACK" or ack["cseq"] != f"{invite_seq} ACK" or
                        (ack["call-id"], ack["from"], ack["to"]) != identity):
                    raise RuntimeError("expected matching dialog ACK to incompatible 200")
                method, bye, _ = message(stream)
                bye_seq, _, bye_method = bye["cseq"].partition(" ")
                if (method != "BYE" or bye_method != "BYE" or not bye_seq.isdigit() or int(bye_seq) <= int(invite_seq) or
                        (bye["call-id"], bye["from"], bye["to"]) != identity):
                    raise RuntimeError("expected BYE to release the same incompatible dialog")
                reply(connection, bye, address)
                print("Incompatible dialog received ACK and BYE")
                return
            method, ack, _ = message(stream)
            if method != "ACK":
                raise RuntimeError("expected ACK")
            if expected_from and ack["from"] != headers["from"]:
                raise RuntimeError("expected the same egress From in ACK")
            Path("received-uas.alaw").write_bytes(exchange_tones(media, destination, incoming, outgoing, "uas", delay=media_delay))
            if withdraw:
                probe_withdrawal(media, destination, incoming, outgoing, "uas", payload, withdrawn=False)
            if dtmf_info_leg and not reinvite:
                exercise_dtmf(media, destination, incoming, outgoing, payload, connection, stream, address,
                              {**headers, "to": ack["to"]}, caller=False)
            if reinvite in ("compatible", "compatible-change", *TERMINATING_REINVITES, *PEER_REJECT_MODES):
                method, reheaders, reoffer = message(stream)
                if method != "INVITE" or reheaders["call-id"] != headers["call-id"] or reheaders["cseq"] == headers["cseq"]:
                    raise RuntimeError("expected re-INVITE in the established dialog")
                rekey = re.search(r"^a=crypto:(\d+) AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", reoffer, re.M)
                if dtmf_info_leg and dtmf_payload(reoffer) != payload:
                    raise RuntimeError("re-INVITE changed the callee telephone-event mapping")
                report = re.search(rf"^m=audio ([1-9][0-9]*) {protocol} 8{extra}\r?$", reoffer, re.M)
                if bool(rekey) != bool(inbound) or not report or f"c=IN IP4 {sbc}\r\n" not in reoffer:
                    raise RuntimeError(f"expected anchored PCMA re-offer using {protocol}")
                peer_rejects = reinvite in PEER_REJECT_MODES
                if not peer_rejects and rekey and rekey[2] != inbound[2]:
                    incoming = Session(Policy(base64.b64decode(rekey[2], validate=True), Policy.SSRC_ANY_INBOUND))
                reanswer = re.sub(r"^o=(\w+) 1 1 ", r"o=\1 1 2 ", answer, flags=re.M)
                if rekey:
                    reanswer = reanswer.replace(f"a=crypto:{inbound[1]} ", f"a=crypto:{rekey[1]} ")
                if reinvite in BAD_ANSWERS:
                    reanswer = incompatible_answer(reanswer, reinvite)
                elif reinvite == "compatible-change":
                    media, reanswer, outgoing = change_media(resources, media, reanswer, outgoing)
                    if dtmf_info_leg:
                        # Hold the answer briefly so the PCAP can observe in-flight old-port audio.
                        time.sleep(0.12)
                answer_timeout = reinvite == "answer-timeout"
                if reinvite != "answer-silent":
                    with suspend_lab_relay() if answer_timeout else nullcontext():
                        if peer_rejects:
                            reply(connection, reheaders, address, status="488 Not Acceptable Here")
                        elif reinvite == "answer-481":
                            reply(connection, reheaders, address, status="481 Call/Transaction Does Not Exist")
                        else:
                            reply(connection, reheaders, address, reanswer)
                        method, ack, _ = message(stream)
                    if method != "ACK" or ack["cseq"].split()[0] != reheaders["cseq"].split()[0]:
                        raise RuntimeError("expected ACK for the re-INVITE")
                if reinvite not in TERMINATING_REINVITES:
                    next_destination = destination if peer_rejects else (sbc, int(report[1]))
                    first_sequence = 300 if dtmf_info_leg else 200
                    media_after = exchange_tones(media, next_destination, incoming, outgoing, "uas",
                                                  first_sequence, delay=media_delay, mark_start=bool(dtmf_info_leg))
                    Path("received-uas-reinvite.alaw").write_bytes(media_after)
                    if dtmf_info_leg:
                        exercise_dtmf(media, next_destination, incoming, outgoing, payload, connection, stream,
                                      address, {**reheaders, "to": ack["to"], "contact": headers["contact"]},
                                      caller=False, reinvite=reinvite)
                    if peer_rejects:
                        print("PASS: destination rejected re-INVITE, received ACK and decrypted 200 more PCMA packets")
                    else:
                        print(f"PASS: destination received and acknowledged re-INVITE and received 200 more PCMA packets over {protocol}")
            elif reinvite in REVERSE_REINVITES:
                origin = headers["to"] + ";tag=sdes-lab"
                target = headers["contact"].split("<", 1)[1].split(">", 1)[0]
                contact = f"<sips:7000@{address}:5061>"
                reoffer = re.sub(r"^o=(\w+) 1 1 ", r"o=\1 1 2 ", answer, flags=re.M)
                if withdraw:
                    reoffer = without_dtmf(reoffer, payload)
                old_media, old_outgoing = media, outgoing
                if reinvite == "reverse-change":
                    media, reoffer, outgoing = change_media(resources, media, reoffer, outgoing,
                                                           keep_old=bool(dtmf_info_leg))
                flow_closed = reinvite == "reverse-flow-closed"
                if flow_closed:
                    for _ in range(60):
                        if Path("caller-flow-closed.txt").exists():
                            break
                        time.sleep(.05)
                    else:
                        raise RuntimeError("caller did not close its TLS connection")
                    time.sleep(.25)
                expected = "503" if flow_closed else "488" if reinvite in REVERSE_BAD_ANSWERS else "200"
                with rekey_audio(old_media, destination, old_outgoing, "uas") if dtmf_info_leg else nullcontext():
                    branch = send_request(connection, address, origin, contact, headers["call-id"],
                                          "INVITE", target, headers["from"], 20, reoffer)
                    reheaders, reanswer = final_response(stream, expected=expected)
                if reheaders["cseq"] != "20 INVITE" or reheaders["call-id"] != headers["call-id"]:
                    raise RuntimeError("expected response to the destination's re-INVITE")
                if expected != "200":
                    if reanswer:
                        raise RuntimeError(f"expected {expected} without SDP")
                    send_request(connection, address, origin, contact, headers["call-id"],
                                 "ACK", target, reheaders["to"], 20, branch=branch)
                    if flow_closed:
                        print(f"Call-ID: {headers['call-id']}")
                        print("PASS: destination acknowledged 503 without SDP after the pinned TLS flow closed")
                        return
                else:
                    if dtmf_info_leg and dtmf_payload(reanswer) != payload:
                        raise RuntimeError("re-INVITE changed the callee telephone-event mapping")
                    if withdraw and dtmf_payload(reanswer) is not None:
                        raise RuntimeError("destination re-INVITE answer retained telephone-event")
                    updated_payloads = "" if withdraw else extra
                    report = re.search(rf"^m=audio ([1-9][0-9]*) {protocol} 8{updated_payloads}\r?$", reanswer, re.M)
                    rekey = re.search(r"^a=crypto:\d+ AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", reanswer, re.M)
                    if not report or bool(rekey) != bool(inbound) or f"c=IN IP4 {sbc}\r\n" not in reanswer:
                        raise RuntimeError(f"expected anchored {protocol} answer to destination re-INVITE")
                    if rekey and rekey[1] != inbound[2]:
                        incoming = Session(Policy(base64.b64decode(rekey[1], validate=True), Policy.SSRC_ANY_INBOUND))
                    target = reheaders["contact"].split("<", 1)[1].split(">", 1)[0]
                    send_request(connection, address, origin, contact, headers["call-id"],
                                 "ACK", target, reheaders["to"], 20)
                    next_destination = sbc, int(report[1])
                    first_sequence = 400 if withdraw else 300 if dtmf_info_leg else 200
                    after = exchange_tones(media, next_destination, incoming, outgoing, "uas", first_sequence,
                                           delay=media_delay, mark_start=bool(dtmf_info_leg))
                    Path("received-uas-reinvite.alaw").write_bytes(after)
                    if withdraw:
                        probe_withdrawal(media, next_destination, incoming, outgoing, "uas", payload, withdrawn=True)
                    if dtmf_info_leg:
                        exercise_dtmf(media, next_destination, incoming, outgoing, payload, connection, stream,
                                      address, {**headers, "to": origin}, caller=False, reinvite=reinvite)
                    print(f"PASS: destination initiated re-INVITE and received 200 more PCMA packets over {protocol}")
            elif reinvite in LOCAL_REJECT_MODES:
                # Start the second burst only after the caller's next media packet arrives.
                ready, _, _ = select.select([connection, media], [], [], 6)
                if connection in ready:
                    method, _, _ = message(stream)
                    raise RuntimeError(f"unexpected SIP request to the destination before media resumed: {method}")
                if media not in ready:
                    raise RuntimeError("media did not resume after rejection")
                media_after = exchange_tones(media, destination, incoming, outgoing, "uas", 200)
                Path("received-uas-reinvite.alaw").write_bytes(media_after)
            method, bye, _ = message(stream)
            if reinvite == "answer-silent" and method == "CANCEL":
                reply(connection, bye, address)
                method, bye, _ = message(stream)
            if method != "BYE" or bye["call-id"] != headers["call-id"]:
                raise RuntimeError("expected BYE")
            if expected_from:
                if bye["from"] != headers["from"]:
                    raise RuntimeError("expected the same egress From in BYE")
                print("PASS: authorized From URI and tag preserved in egress INVITE, ACK and BYE")
            reply(connection, bye, address)
            if reinvite == "answer-silent":
                print("PASS: silent destination received BYE after re-INVITE timed out")
            elif reinvite in TERMINATING_REINVITES:
                print("PASS: destination received ACK and BYE after the answer was rejected")
            elif reinvite in REVERSE_BAD_ANSWERS:
                print("PASS: destination acknowledged re-INVITE 488 without SDP and received BYE")
            print(f"Call-ID: {headers['call-id']}")
            print(f"PASS: received 200 PCMA packets over {protocol}" if answer_mode == "rtp"
                  else "PASS: authenticated and decrypted 200 PCMA packets over SRTP")


CALLER_ID_DENIALS = {
    "number": ("403", ()),
    "privacy": ("500", ("Privacy: id;critical",)),
    "require": ("420", ("Require: privacy", "Privacy: id;critical")),
    "proxy-require": ("420", ("Proxy-Require: privacy", "Privacy: id;critical")),
}


def run_caller(address, sbc, signaling_port, expect_rejection, offer_mode, reinvite, plain, tls_dir,
               caller_id_rejection=None, dtmf_info_leg=None):
    target = f"sips:7000@{sbc}:5061"
    call_id = os.urandom(16).hex() + "@" + address
    from_user = os.environ.get("LUMINOR_LAB_SIP_FROM_USER")
    if caller_id_rejection == "number":
        from_user = "99999"
    origin = f"<sips:{from_user or 'caller'}@{address}>;tag=caller"
    contact = f"<sips:caller@{address}:5061>"
    protocol = "RTP/AVP" if plain else "RTP/SAVP"

    def send(connection, method, uri, destination, sequence, body="", *, branch=None, extra_headers=()):
        return send_request(connection, address, origin, contact, call_id,
                            method, uri, destination, sequence, body, branch=branch, extra_headers=extra_headers)

    key = os.urandom(30)
    offer = "\r\n".join(("v=0", f"o=sdes 1 1 IN IP4 {address}", "s=SDES lab",
                         f"c=IN IP4 {address}", "t=0 0", "m=audio 21000 RTP/SAVP 8",
                         "a=rtpmap:8 PCMA/8000", "a=sendrecv",
                         f"a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:{base64.b64encode(key).decode()}", ""))
    if plain or offer_mode in ("plain", "no-key"):
        offer = re.sub(r"^a=crypto:[^\r\n]*\r\n", "", offer, flags=re.M)
        if plain or offer_mode == "plain":
            offer = offer.replace("RTP/SAVP", "RTP/AVP")
    elif offer_mode == "bad-key":
        offer = re.sub(r"inline:[A-Za-z0-9+/=]+", "inline:" + "!" * 40, offer)
    elif offer_mode == "mixed":
        offer += "m=video 21002 RTP/AVP 31\r\na=rtpmap:31 H261/90000\r\n"
    elif offer_mode == "empty":
        offer = ""
    withdraw = reinvite == "reverse-withdraw"
    if dtmf_info_leg == "callee" or withdraw:
        offer = with_dtmf(offer, 101)
    with ExitStack() as resources, socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as media:
        connection = resources.enter_context(socket.create_connection((sbc, signaling_port), 10))
        if tls_dir:
            connection = resources.enter_context(tls_context(tls_dir, "uac").wrap_socket(connection, server_hostname="sbc"))
            print(f"TLS: {connection.version()} to {connection.getpeername()[0]}", flush=True)
        stream = resources.enter_context(connection.makefile("rb"))
        listener = None
        if not tls_dir and reinvite in (*TERMINATING_REINVITES, *REVERSE_REINVITES):
            listener = resources.enter_context(socket.socket())
            listener.settimeout(8)
            listener.bind((address, 5071))
            listener.listen(1)
        media.bind((address, 21000))
        media.settimeout(6)
        if caller_id_rejection is not None:
            expected, extensions = CALLER_ID_DENIALS[caller_id_rejection]
            branch = send(connection, "INVITE", target, f"<{target}>", 1, offer, extra_headers=extensions)
            headers, body = final_response(stream, expected=expected)
            if (headers["call-id"] != call_id or headers["from"] != origin or headers["cseq"] != "1 INVITE"
                    or body or (expected == "420" and headers.get("unsupported", "").lower() != "privacy")):
                raise RuntimeError("unexpected Caller ID rejection on the ingress leg")
            send(connection, "ACK", target, headers["to"], 1, branch=branch)
            print(f"PASS: Caller ID {caller_id_rejection} received and acknowledged {expected}")
            return
        branch = send(connection, "INVITE", target, f"<{target}>", 1, offer)
        if expect_rejection or offer_mode != "secure":
            headers, body = final_response(stream, expected="488")
            if expect_rejection and (headers["call-id"], headers["from"], headers["cseq"], body) != (
                    call_id, origin, "1 INVITE", ""):
                raise RuntimeError("expected 488 without SDP in the caller dialog")
            send(connection, "ACK", target, headers["to"], 1, branch=branch)
            print("PASS: caller received and acknowledged final 488")
            return
        headers, answer = final_response(stream)
        if from_user is not None:
            if headers["from"] != origin:
                raise RuntimeError("expected the original From and tag on the ingress leg")
            print("PASS: ingress response preserved the original From URI and tag")
        ip = re.search(r"^c=IN IP4 ([0-9.]+)\r?$", answer, re.M)
        payload = dtmf_payload(answer) if dtmf_info_leg or withdraw else None
        if ((dtmf_info_leg == "callee" or withdraw) and payload != 101) or (dtmf_info_leg == "caller" and payload is not None):
            raise RuntimeError("unexpected telephone-event negotiation in caller answer")
        extra = "" if payload is None else f" {payload}"
        port = re.search(rf"^m=audio ([1-9][0-9]*) {protocol} 8{extra}\r?$", answer, re.M)
        crypto = re.search(r"^a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", answer, re.M)
        if not ip or ip[1] != sbc or not port or bool(crypto) == plain:
            raise RuntimeError(f"expected anchored {protocol} answer")
        destination = sbc, int(port[1])
        incoming = Session(Policy(base64.b64decode(crypto[1], validate=True), Policy.SSRC_ANY_INBOUND)) if crypto else None
        outgoing = None if plain else Session(Policy(key, Policy.SSRC_ANY_OUTBOUND))
        uri = headers["contact"].split("<", 1)[1].split(">", 1)[0]
        send(connection, "ACK", uri, headers["to"], 1)
        Path("received-uac.alaw").write_bytes(exchange_tones(media, destination, incoming, outgoing, "uac"))
        if withdraw:
            probe_withdrawal(media, destination, incoming, outgoing, "uac", payload, withdrawn=False)
        if reinvite == "reverse-flow-closed":
            raw = resources.enter_context(socket.create_connection((sbc, signaling_port), 3))
            alternate = resources.enter_context(tls_context(tls_dir, "uac").wrap_socket(raw, server_hostname="sbc"))
            alternate_stream = resources.enter_context(alternate.makefile("rb"))
            send(alternate, "BYE", uri, headers["to"], 9)
            denial, body = final_response(alternate_stream, expected="481")
            if denial["call-id"] != call_id or denial["cseq"] != "9 BYE" or body:
                raise RuntimeError("expected 481 for the established dialog on the alternate TLS connection")
            stream.close()
            connection.shutdown(socket.SHUT_RDWR)
            connection.close()
            Path("caller-flow-closed.txt").touch()
            alternate.settimeout(2)
            try:
                received = alternate.recv(4096)
            except TimeoutError:
                print(f"Call-ID: {call_id}")
                print("PASS: authenticated and decrypted 200 PCMA packets over SRTP")
                print("PASS: alternate TLS connection rejected the dialog and received no fallback request")
                return
            raise RuntimeError(f"unexpected data or close on alternate TLS connection ({len(received)} bytes)")
        bye_sequence = 2
        if dtmf_info_leg and not reinvite:
            exercise_dtmf(media, destination, incoming, outgoing, payload, connection, stream, address,
                          headers, caller=True)
            bye_sequence += 1
        if reinvite in TERMINATING_REINVITES:
            reoffer = offer.replace("o=sdes 1 1 ", "o=sdes 1 2 ")
            if reinvite == "answer-silent":
                reoffer = reoffer.replace("m=audio 21000 ", "m=audio 21010 ")
            branch = send(connection, "INVITE", uri, headers["to"], 2, reoffer)
            expected = {"answer-timeout": "503", "answer-silent": "408", "answer-481": "481"}.get(reinvite, "488")
            reheaders, reanswer = final_response(stream, expected=expected)
            if reheaders["call-id"] != call_id or reheaders["cseq"] != "2 INVITE" or reanswer:
                raise RuntimeError(f"expected {expected} without SDP for this re-INVITE")
            send(connection, "ACK", uri, reheaders["to"], 2, branch=branch)
            terminating, _ = listener.accept()
            with terminating, terminating.makefile("rb") as terminating_stream:
                terminating.settimeout(5)
                method, bye, _ = message(terminating_stream)
                if method != "BYE" or bye["call-id"] != call_id:
                    raise RuntimeError("expected BYE for the established dialog")
                reply(terminating, bye, address)
            print(f"Call-ID: {call_id}")
            print("PASS: authenticated and decrypted 200 PCMA packets over SRTP")
            print(f"PASS: caller acknowledged re-INVITE {expected} without SDP and received BYE")
            return
        if reinvite in ("compatible", "compatible-change"):
            reoffer = offer.replace("o=sdes 1 1 ", "o=sdes 1 2 ")
            old_media, old_outgoing = media, outgoing
            if reinvite == "compatible-change":
                media, reoffer, outgoing = change_media(resources, media, reoffer, outgoing, keep_old=bool(dtmf_info_leg))
            with rekey_audio(old_media, destination, old_outgoing, "uac") if dtmf_info_leg else nullcontext():
                send(connection, "INVITE", uri, headers["to"], 2, reoffer)
                reheaders, reanswer = final_response(stream)
            rekey = re.search(r"^a=crypto:1 AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", reanswer, re.M)
            if dtmf_info_leg and dtmf_payload(reanswer) != payload:
                raise RuntimeError("re-INVITE changed the caller telephone-event mapping")
            report = re.search(rf"^m=audio ([1-9][0-9]*) {protocol} 8{extra}\r?$", reanswer, re.M)
            if reheaders["cseq"] != "2 INVITE" or reheaders["call-id"] != call_id or bool(rekey) == plain or not report or f"c=IN IP4 {sbc}\r\n" not in reanswer:
                raise RuntimeError(f"expected anchored {protocol} answer in the established dialog")
            if rekey and rekey[1] != crypto[1]:
                incoming = Session(Policy(base64.b64decode(rekey[1], validate=True), Policy.SSRC_ANY_INBOUND))
            uri = reheaders["contact"].split("<", 1)[1].split(">", 1)[0]
            send(connection, "ACK", uri, reheaders["to"], 2)
            next_destination = sbc, int(report[1])
            first_sequence = 300 if dtmf_info_leg else 200
            media_after = exchange_tones(media, next_destination, incoming, outgoing, "uac", first_sequence,
                                         mark_start=bool(dtmf_info_leg))
            Path("received-uac-reinvite.alaw").write_bytes(media_after)
            print(f"PASS: caller acknowledged re-INVITE and received 200 more PCMA packets over {protocol}")
            bye_sequence = 3
            if dtmf_info_leg:
                exercise_dtmf(media, next_destination, incoming, outgoing, payload, connection, stream, address,
                              reheaders, caller=True, reinvite=reinvite)
                bye_sequence += 1
        elif reinvite in REVERSE_REINVITES:
            sockets = [connection, listener] if listener else [connection]
            ready, _, _ = select.select(sockets, [], [], 8)
            if not ready:
                raise RuntimeError("expected re-INVITE from destination")
            renegotiation, dialog_stream = connection, stream
            if listener in ready:
                renegotiation, _ = listener.accept()
                resources.enter_context(renegotiation)
                renegotiation.settimeout(8)
                dialog_stream = resources.enter_context(renegotiation.makefile("rb"))
            method, reheaders, reoffer = message(dialog_stream)
            if dtmf_info_leg and dtmf_payload(reoffer) != payload:
                raise RuntimeError("re-INVITE changed the caller telephone-event mapping")
            if withdraw and dtmf_payload(reoffer) is not None:
                raise RuntimeError("caller re-INVITE offer retained telephone-event")
            updated_payloads = "" if withdraw else extra
            report = re.search(rf"^m=audio ([1-9][0-9]*) {protocol} 8{updated_payloads}\r?$", reoffer, re.M)
            rekey = re.search(r"^a=crypto:(\d+) AES_CM_128_HMAC_SHA1_80 inline:([A-Za-z0-9+/=]+)", reoffer, re.M)
            if method != "INVITE" or reheaders["call-id"] != call_id or not report or bool(rekey) == plain or f"c=IN IP4 {sbc}\r\n" not in reoffer:
                raise RuntimeError(f"expected anchored {protocol} offer in the caller dialog")
            if rekey and rekey[2] != crypto[1]:
                incoming = Session(Policy(base64.b64decode(rekey[2], validate=True), Policy.SSRC_ANY_INBOUND))
            reanswer = offer.replace("o=sdes 1 1 ", "o=sdes 1 2 ")
            if withdraw:
                reanswer = without_dtmf(reanswer, payload)
            if rekey:
                reanswer = reanswer.replace("a=crypto:1 ", f"a=crypto:{rekey[1]} ")
            if reinvite == "reverse-change":
                media, reanswer, outgoing = change_media(resources, media, reanswer, outgoing)
                if dtmf_info_leg:
                    time.sleep(0.12)
            elif reinvite in REVERSE_BAD_ANSWERS:
                reanswer = incompatible_answer(reanswer, reinvite.removeprefix("reverse-"))
            reply(renegotiation, reheaders, address, reanswer)
            method, ack, _ = message(dialog_stream)
            if method != "ACK" or ack["call-id"] != call_id or ack["cseq"].split()[0] != reheaders["cseq"].split()[0]:
                raise RuntimeError("expected ACK to the caller's SDP answer")
            if reinvite in REVERSE_BAD_ANSWERS:
                method, bye, _ = message(dialog_stream)
                if method != "BYE" or bye["call-id"] != call_id:
                    raise RuntimeError("expected BYE for the caller dialog")
                reply(renegotiation, bye, address)
                print(f"Call-ID: {call_id}")
                print("PASS: caller received ACK and BYE after the answer was rejected")
                print("PASS: authenticated and decrypted 200 PCMA packets over SRTP")
                return
            next_destination = sbc, int(report[1])
            first_sequence = 400 if withdraw else 300 if dtmf_info_leg else 200
            after = exchange_tones(media, next_destination, incoming, outgoing, "uac", first_sequence,
                                   mark_start=bool(dtmf_info_leg))
            Path("received-uac-reinvite.alaw").write_bytes(after)
            if withdraw:
                probe_withdrawal(media, next_destination, incoming, outgoing, "uac", payload, withdrawn=True)
            if dtmf_info_leg:
                exercise_dtmf(media, next_destination, incoming, outgoing, payload, connection, stream,
                              address, headers, caller=True, reinvite=reinvite)
                bye_sequence += 1
            print(f"PASS: caller answered destination re-INVITE and received 200 more PCMA packets over {protocol}")
        elif reinvite in (*LOCAL_REJECT_MODES, *PEER_REJECT_MODES):
            reoffer = offer.replace("o=sdes 1 1 ", "o=sdes 1 2 ")
            relay_timeout = reinvite == "relay-timeout"
            if reinvite == "reject-offer":
                reoffer = re.sub(r"^a=crypto:[^\r\n]*\r\n", "", reoffer, flags=re.M).replace("RTP/SAVP", "RTP/AVP")
            elif reinvite == "reject-codec":
                reoffer = reoffer.replace("RTP/SAVP 8", "RTP/SAVP 0").replace("a=rtpmap:8 PCMA", "a=rtpmap:0 PCMU")
            elif reinvite == "peer-reject-change":
                new_key = base64.b64encode(os.urandom(30)).decode()
                reoffer = re.sub(r"inline:[A-Za-z0-9+/=]+", f"inline:{new_key}", reoffer)
                reoffer = reoffer.replace("m=audio 21000 ", "m=audio 21010 ")
            with suspend_lab_relay() if relay_timeout else nullcontext():
                branch = send(connection, "INVITE", uri, headers["to"], 2, reoffer)
                reheaders, reanswer = final_response(stream, expected="503" if relay_timeout else "488")
            if reheaders["call-id"] != call_id or reheaders["cseq"] != "2 INVITE" or reanswer:
                raise RuntimeError("expected final response to the re-INVITE in the established dialog")
            send(connection, "ACK", uri, reheaders["to"], 2, branch=branch)
            media_after = exchange_tones(media, destination, incoming, outgoing, "uac", 200)
            Path("received-uac-reinvite.alaw").write_bytes(media_after)
            result = "re-INVITE 503" if relay_timeout else "rejected re-INVITE"
            print(f"PASS: caller acknowledged {result} and decrypted 200 more PCMA packets")
            bye_sequence = 3
        send(connection, "BYE", uri, headers["to"], bye_sequence)
        final_response(stream)
        print(f"Call-ID: {call_id}")
        print("PASS: received 200 PCMA packets over RTP/AVP" if plain
              else "PASS: authenticated and decrypted 200 PCMA packets over SRTP")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("address")
    parser.add_argument("signaling_port", type=int)
    parser.add_argument("sbc")
    parser.add_argument("--answer-mode", choices=("plain", "mixed", "no-key", "bad-key", "secure", "disabled-video", "rtp"), default="secure")
    parser.add_argument("--caller", action="store_true")
    parser.add_argument("--rtp-caller", action="store_true")
    parser.add_argument("--expect-rejection", action="store_true")
    parser.add_argument("--caller-id-rejection", choices=CALLER_ID_DENIALS)
    parser.add_argument("--reinvite", choices=("compatible", "compatible-change", *REVERSE_REINVITES,
                                              *LOCAL_REJECT_MODES, *TERMINATING_REINVITES, *PEER_REJECT_MODES))
    parser.add_argument("--offer-mode", choices=("secure", "plain", "no-key", "bad-key", "mixed", "empty"), default="secure")
    parser.add_argument("--tls-dir", type=Path, help="connect directly using the lab CA and peer certificates")
    parser.add_argument("--media-delay", type=float, default=0, help="delay the destination's RTP burst in seconds")
    parser.add_argument("--dtmf-info-leg", choices=("caller", "callee"))
    args = parser.parse_args()
    if args.caller_id_rejection and (not args.caller or args.expect_rejection or args.offer_mode != "secure"
                                    or args.reinvite or args.rtp_caller):
        parser.error("--caller-id-rejection requires the initial secure caller fixture")
    if not 0 <= args.media_delay <= 1 or (args.caller and args.media_delay):
        parser.error("--media-delay must be between zero and one second on the destination")
    if args.tls_dir and args.reinvite in TERMINATING_REINVITES:
        parser.error("direct TLS fixtures do not exercise caller-initiated terminations")
    if args.reinvite == "reverse-flow-closed" and not args.tls_dir:
        parser.error("reverse-flow-closed requires direct TLS")
    if args.reinvite == "reverse-withdraw" and (args.rtp_caller or args.answer_mode != "secure" or
                                               args.offer_mode != "secure" or args.expect_rejection):
        parser.error("reverse-withdraw requires SDES on both legs")
    if args.rtp_caller and (not args.caller or
                            (args.reinvite not in ("compatible", "reverse", *MEDIA_CHANGE_MODES) and not args.dtmf_info_leg) or
                            args.offer_mode != "secure" or args.expect_rejection):
        parser.error("--rtp-caller requires a compatible re-INVITE fixture")
    if args.dtmf_info_leg and (args.reinvite not in (None, *MEDIA_CHANGE_MODES) or
                              args.expect_rejection or args.caller_id_rejection or
                              args.answer_mode not in ("secure", "rtp") or args.offer_mode != "secure"):
        parser.error("--dtmf-info-leg requires the normal RTP or SDES fixture")
    if args.caller:
        run_caller(args.address, args.sbc, args.signaling_port, args.expect_rejection, args.offer_mode,
                   args.reinvite, args.rtp_caller, args.tls_dir, args.caller_id_rejection, args.dtmf_info_leg)
    else:
        if args.expect_rejection or args.offer_mode != "secure":
            parser.error("--expect-rejection and --offer-mode require --caller")
        run(args.address, args.signaling_port, args.sbc, args.answer_mode, args.reinvite, args.tls_dir,
            args.media_delay, args.dtmf_info_leg)
