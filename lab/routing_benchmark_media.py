"""Pace and verify bidirectional synthetic PCMA in the offline routing lab."""

from selectors import DefaultSelector, EVENT_READ
from struct import Struct
from time import monotonic_ns


RTP = Struct("!BBHII")
PERIOD_NS = 20_000_000
FIRST_SEQUENCE = 1000
SSRC_BASE = 0x195A0000


def packet(flow, sequence):
    payload = bytes((0x55 ^ flow, 0xD5 ^ (sequence % 16))) * 80
    return RTP.pack(0x80, 8, sequence, sequence * 160, SSRC_BASE + flow) + payload


def stream_pcma(calls, sbc, frames, start_refusals):
    legs = [leg for call in calls for leg in call.legs]
    received = [set() for _ in legs]
    total = frames * len(legs)
    first_send = last_send = max_gap = 0
    last_sequence = FIRST_SEQUENCE - 1

    with DefaultSelector() as selector:
        for index, leg in enumerate(legs):
            selector.register(leg.rtp, EVENT_READ, index)

        def drain(until, remaining):
            while (timeout_ns := until - monotonic_ns()) > 0:
                for key, _ in selector.select(timeout_ns / 1_000_000_000):
                    index = key.data
                    data, source = key.fileobj.recvfrom(2048)
                    expected_source = (sbc, legs[index].relay_port)
                    if source != expected_source or len(data) != RTP.size + 160:
                        raise AssertionError(f"unexpected RTP source or frame size on flow {index}")
                    sequence = RTP.unpack_from(data)[2]
                    if not FIRST_SEQUENCE <= sequence <= last_sequence or data != packet(index ^ 1, sequence):
                        raise AssertionError(f"unexpected RTP identity or payload on flow {index}, sequence {sequence}")
                    if sequence in received[index]:
                        raise AssertionError(f"duplicate RTP on flow {index}, sequence {sequence}")
                    received[index].add(sequence)
                    remaining -= 1
            return remaining

        remaining = total
        for frame in range(frames):
            sent_at = monotonic_ns()
            if frame == 0:
                first_send = sent_at
            else:
                max_gap = max(max_gap, sent_at - last_send)
            last_send = sent_at
            last_sequence += 1
            for index, leg in enumerate(legs):
                leg.rtp.sendto(packet(index, last_sequence), (sbc, leg.relay_port))
            if frame == frames // 2:
                start_refusals()
            window_end = sent_at + PERIOD_NS
            # Keep pacing even if every packet expected so far is received.
            remaining = drain(window_end, remaining)
        tail_packets = remaining
        if remaining:
            remaining = drain(window_end + 250_000_000, remaining)

    if remaining:
        raise AssertionError(f"missing RTP frames: expected {frames} per direction, got {list(map(len, received))}")
    return {
        "packets": total,
        "tail_packets": tail_packets,
        "span_ms": (last_send - first_send) / 1_000_000,
        "max_gap_ms": max_gap / 1_000_000,
    }, last_send
