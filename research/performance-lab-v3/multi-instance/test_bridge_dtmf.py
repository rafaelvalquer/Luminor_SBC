from dataclasses import replace
import unittest

from bridge_capture import Packet, media_address
from bridge_config import PEERS, SBC_IP, make_layout
from bridge_dtmf import DIGITS, directions_for, verify_dtmf
from test_bridge_lifecycle_wire import UAC, UAS, ng, sdp, sip


def event_sdp(address, port):
    return sdp(address, port).replace(b"RTP/AVP 8\r\n", b"RTP/AVP 8 101\r\n") + (
        b"a=rtpmap:8 PCMA/8000\r\na=rtpmap:101 telephone-event/8000\r\na=fmtp:101 0-15\r\n")


def fixture():
    packets, lanes = [], []
    for index, (daemon, (uac, uas, _)) in enumerate(zip(make_layout("2x2", (16, 18, 20, 22)), PEERS)):
        call = f"dtmf-{index}"
        ng_port, relay_port = daemon.ng_port, daemon.port_min
        ids = [call + "-in", call + "-out"]
        lanes.append({"ng_port": ng_port, "ng_call_id": call, "pool": [daemon.port_min, daemon.port_max],
                      "sip_call_ids": ids, "peers": [uac, uas], "ports": [21000, 22000],
                      "relay_ports": [relay_port + 2, relay_port], "ssrcs": [9000 + 2 * index, 9001 + 2 * index],
                      "samples": [index + 10, index + 120], "sequence": 1000, "width": 8, "digits": DIGITS[index]})

        def leg(at, side, method, seq, branch, tag, status=0, body=b""):
            item = sip(at, ids[side], method, seq, branch, tag, status, body)
            old, new = (UAS, uas) if side else (UAC, uac)
            return replace(item, src=item.src.replace(old, new), dst=item.dst.replace(old, new),
                           data=item.data.replace(old.encode(), new.encode()))

        start = 1 + 10 * index
        offer, answer = event_sdp(uac, 21000), event_sdp(uas, 22000)
        offer_r, answer_r = event_sdp(SBC_IP, relay_port), event_sdp(SBC_IP, relay_port + 2)
        bye = 50 + 10 * index
        packets.extend([leg(start, 0, "INVITE", 1, "invite", "", body=offer),
                        *ng(start + 1, call, "offer", offer, offer_r, ng_port),
                        leg(start + 2, 1, "INVITE", 1, "invite", "", body=offer_r),
                        leg(start + 3, 1, "INVITE", 1, "invite", ";tag=dest", 200, answer),
                        *ng(start + 4, call, "answer", answer, answer_r, ng_port),
                        leg(start + 5, 0, "INVITE", 1, "invite", ";tag=dest", 200, answer_r),
                        leg(start + 6, 0, "ACK", 1, "ack", ";tag=dest"),
                        leg(start + 7, 1, "ACK", 1, "ack", ";tag=dest"),
                        leg(bye, 0, "BYE", 2, "bye", ";tag=dest"),
                        leg(bye + 1, 1, "BYE", 2, "bye", ";tag=dest"),
                        leg(bye + 2, 1, "BYE", 2, "bye", ";tag=dest", 200),
                        leg(bye + 3, 0, "BYE", 2, "bye", ";tag=dest", 200),
                        *ng(bye + 4, call, "delete", port=ng_port)])
    for direction in directions_for(lanes):
        for number, body in enumerate(direction.expected):
            at = 30 + number * 0.020
            for offset, (src, sport, dst, dport) in enumerate((direction.ingress, direction.egress)):
                packets.append(Packet(at + offset * 0.001, src, dst, sport, dport, body))
    return sorted(packets, key=lambda packet: packet.time), lanes


class DtmfTests(unittest.TestCase):
    def test_sdp_opt_in_preserves_strict_default(self):
        body = event_sdp(SBC_IP, 30000)
        with self.assertRaisesRegex(ValueError, "seção de áudio"):
            media_address(body)
        self.assertEqual(media_address(body, telephone_event=True), (SBC_IP, 30000))
        with self.assertRaisesRegex(ValueError, "telephone-event"):
            media_address(body.replace(b"/8000", b"/16000"), telephone_event=True)

    def test_two_sets_with_distinct_digits_and_complete_media(self):
        packets, lanes = fixture()
        report = verify_dtmf(packets, lanes, 70)
        self.assertEqual([row["digito"] for row in report["directions"]], [5, 9, 3, 7])
        self.assertTrue(all(row["duracao_ms"] == 100 and row["pacotes_evento"] == 7
                            and row["pacotes_pcma"] == 16 for row in report["directions"]))

    def test_rejects_crossed_media(self):
        packets, lanes = fixture()
        index = next(i for i, item in enumerate(packets) if item.time > 30 and item.dst == PEERS[0][1]
                     and item.dport == 22000)
        packets[index] = replace(packets[index], dst=PEERS[1][1])
        with self.assertRaisesRegex(ValueError, "tupla negociada"):
            verify_dtmf(packets, lanes, 70)

    def test_rejects_lost_or_changed_event(self):
        packets, lanes = fixture()
        index = next(i for i, item in enumerate(packets) if item.dport == 22000 and len(item.data) == 16)
        with self.assertRaisesRegex(ValueError, "mídia PCMA/RFC 4733"):
            verify_dtmf(packets[:index] + packets[index + 1:], lanes, 70)
        altered = replace(packets[index], data=packets[index].data[:-1] + b"\x00")
        with self.assertRaisesRegex(ValueError, "mídia PCMA/RFC 4733"):
            verify_dtmf(packets[:index] + [altered] + packets[index + 1:], lanes, 70)

    def test_rejects_event_copy_on_an_unnegotiated_destination_port(self):
        packets, lanes = fixture()
        event = next(p for p in packets if p.src == SBC_IP and p.dport == 22000 and len(p.data) == 16)
        leaked = replace(event, dst=PEERS[1][1], dport=22010)
        with self.assertRaisesRegex(ValueError, "tupla negociada"):
            verify_dtmf([*packets, leaked], lanes, 70)

    def test_rejects_ng_operations_on_wrong_set(self):
        packets, lanes = fixture()
        lanes[0]["ng_port"], lanes[1]["ng_port"] = lanes[1]["ng_port"], lanes[0]["ng_port"]
        with self.assertRaisesRegex(ValueError, "set esperado"):
            verify_dtmf(packets, lanes, 70)

    def test_rejects_shared_ng_set(self):
        packets, lanes = fixture()
        lanes[1]["ng_port"] = lanes[0]["ng_port"]
        with self.assertRaisesRegex(ValueError, "dois sets NG distintos"):
            verify_dtmf(packets, lanes, 70)
