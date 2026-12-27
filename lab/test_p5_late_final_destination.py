import runpy
import unittest
from pathlib import Path


SCRIPT = runpy.run_path(str(Path(__file__).with_name("check-p5-late-final-destination.py")))
check_capture = SCRIPT["check_capture"]
SBC, PEER, PORT = (SCRIPT[key] for key in ("SBC", "PEER", "PEER_PORT"))
URI = SCRIPT["TARGET_URI"]
ROUTE = f"<sip:{PEER}:{PORT};lr>"


def packet(number, tag="", method="INVITE", status="", cseq="17", branch="invite",
           from_tag="caller", route=""):
    source, destination = (PEER, SBC) if status else (SBC, PEER)
    return {
        "frame.number": str(number), "ip.src": source, "ip.dst": destination,
        "udp.srcport": PORT, "udp.dstport": PORT, "sip.Method": "" if status else method,
        "sip.Status-Code": status, "sip.CSeq.method": method, "sip.Call-ID": "egress",
        "sip.CSeq.seq": cseq, "sip.Via.branch": branch, "sip.from.tag": from_tag,
        "sip.to.tag": tag, "sip.Route": route, "sip.r-uri": "" if status else URI,
    }


def closed_dialog(start, tag, route="", retransmit=False):
    records = [packet(start, tag, status="200")]
    if retransmit:
        # Two finals may enter the capture before the first ACK.
        records.append(packet(start + 1, tag, status="200"))
        records.append(packet(start + 3, tag, "ACK", branch="ack-1", route=route))
    records.extend((
        packet(start + 4, tag, "ACK", branch="ack-2", route=route),
        packet(start + 5, tag, "BYE", cseq="18", branch="bye", route=route),
        packet(start + 6, tag, "BYE", status="200", cseq="18", branch="bye"),
    ))
    return records


class LateFinalCaptureTest(unittest.TestCase):
    def setUp(self):
        self.packets = [packet(1)]
        for number, tag in enumerate(SCRIPT["REJECTED_TAGS"], 2):
            from_tag = "different" if tag == "wrong-from" else "caller"
            self.packets.append(packet(number, tag, status="200", from_tag=from_tag))
        self.packets.extend(closed_dialog(6, "within-wait", retransmit=True))
        self.packets.extend(closed_dialog(13, "after-wait", route=ROUTE))
        self.packets.append(packet(20, "after-retention", status="200"))

    def row(self, number):
        return next(row for row in self.packets if row["frame.number"] == str(number))

    def check_fails(self, message):
        result = check_capture(self.packets)
        self.assertFalse(result["passed"])
        self.assertTrue(any(message in error for error in result["errors"]), result)

    def test_correlates_finals_ack_and_single_bye(self):
        result = check_capture(reversed(self.packets))
        self.assertTrue(result["passed"], result)
        self.assertEqual(result["emitted"], {"within-wait": [9, 10, 11], "after-wait": [17, 18]})

    def test_requires_the_actual_egress_invite(self):
        self.packets.remove(self.row(1))
        self.check_fails("earlier authorized egress INVITE")

    def test_rejects_final_from_wrong_transaction(self):
        self.row(13)["sip.Via.branch"] = "other"
        self.check_fails("final does not match the original INVITE")

    def test_rejects_ack_with_wrong_cseq(self):
        self.row(9)["sip.CSeq.seq"] = "18"
        self.check_fails("ACK at 9 has no matching earlier 2xx")

    def test_rejects_ack_before_its_final(self):
        self.row(9)["frame.number"] = "0"
        self.check_fails("ACK at 0 has no matching earlier 2xx")

    def test_rejects_ack_to_wrong_udp_port(self):
        self.row(17)["udp.dstport"] = "5090"
        self.check_fails("ACK/BYE endpoint")

    def test_requires_the_authorized_route_set(self):
        self.row(17)["sip.Route"] = ""
        self.check_fails("ACK/BYE Route")

    def test_rejects_an_additional_route(self):
        self.row(17)["sip.Route"] = f"{ROUTE},{ROUTE}"
        self.check_fails("ACK/BYE Route")

    def test_accepts_repeat_of_the_same_bye_transaction(self):
        self.row(13)["frame.number"] = "14"
        self.row(12)["frame.number"] = "13"
        repeated = {**self.row(11), "frame.number": "12"}
        self.packets.append(repeated)
        result = check_capture(self.packets)
        self.assertTrue(result["passed"], result)

    def test_rejects_a_second_bye_transaction(self):
        repeated = {**self.row(11), "frame.number": "12", "sip.Via.branch": "other"}
        self.row(13)["frame.number"] = "14"
        self.row(12)["frame.number"] = "13"
        self.packets.append(repeated)
        self.check_fails("one BYE transaction")

    def test_rejects_the_200_from_another_bye(self):
        self.row(12)["sip.Via.branch"] = "other"
        self.check_fails("missing or uncorrelated 200 BYE")

    def test_rejects_the_200_from_a_different_udp_endpoint(self):
        self.row(19)["udp.srcport"] = "5090"
        self.check_fails("missing or uncorrelated 200 BYE")

    def test_rejects_output_for_a_negative_control(self):
        self.packets.append(packet(21, "wrong-route", "ACK", branch="ack"))
        self.check_fails("wrong-route: expected only its 200 INVITE control")

    def test_rejects_output_after_retention(self):
        self.packets.append(packet(21, "after-retention", "ACK", branch="ack"))
        self.check_fails("after-retention: expected only a 200 INVITE")


if __name__ == "__main__":
    unittest.main()
