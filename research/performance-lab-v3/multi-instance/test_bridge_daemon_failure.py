from dataclasses import replace
import signal
import struct
import subprocess
import unittest
from unittest.mock import Mock, patch

from bridge_capture import Packet
from bridge_config import SBC_IP
from bridge_daemon_failure import observe_cleanup, stop_owned_daemon, verify_failure
from test_bridge_lifecycle_wire import ng, sdp, sip


def fixture(*, cleanup=False):
    evidence = {"fault_marker": {"port": 34000, "payload_hex": b"fault".hex()}}
    packets = [Packet(30, "127.0.0.1", "127.0.0.1", 34000, 34000, b"fault")]
    for index, (name, start, port, relay_port) in enumerate(
            (("lost", 1, 22230, 30000), ("survivor", 12, 22231, 30100), ("new", 40, 22231, 30120))):
        ids = [f"{name}-in", f"{name}-out"]
        uac, uas = f"192.168.56.{100 + index}", f"192.168.56.{150 + index}"
        lane = evidence[name] = {"ng_call_id": name, "ng_port": port,
                                 "pool": [30000 if port == 22230 else 30100, 30199],
                                 "sip_call_ids": ids, "peer_addresses": [uac, uas],
                                 "rtp_ports": [21000, 22000], "relay_ports": [relay_port + 2, relay_port],
                                 "ssrcs": [1234, 1235], "probe_sequence": 1008}

        def leg(at, side, method, seq, branch, tag, status=0, body=b""):
            packet = sip(at, ids[side], method, seq, branch, tag, status, body)
            old, new = ("192.168.56.31", uas) if side else ("192.168.56.11", uac)
            return replace(packet, src=packet.src.replace(old, new), dst=packet.dst.replace(old, new),
                           data=packet.data.replace(old.encode(), new.encode()))

        offer, answer = sdp(uac, 21000), sdp(uas, 22000)
        offer_r, answer_r = sdp(SBC_IP, relay_port), sdp(SBC_IP, relay_port + 2)
        packets.extend([leg(start, 0, "INVITE", 1, "invite", "", body=offer),
                        *ng(start + 1, name, "offer", offer, offer_r, port),
                        leg(start + 2, 1, "INVITE", 1, "invite", "", body=offer_r),
                        leg(start + 3, 1, "INVITE", 1, "invite", ";tag=dest", 200, answer),
                        *ng(start + 4, name, "answer", answer, answer_r, port),
                        leg(start + 5, 0, "INVITE", 1, "invite", ";tag=dest", 200, answer_r),
                        leg(start + 6, 0, "ACK", 1, "ack", ";tag=dest"),
                        leg(start + 7, 1, "ACK", 1, "ack", ";tag=dest")])
        if name == "lost":
            for address, rtp, target, ssrc in zip(lane["peer_addresses"], lane["rtp_ports"],
                                                   lane["relay_ports"], lane["ssrcs"], strict=True):
                header = struct.pack("!BBHII", 0x80, 8, 1008, 1008 * 160, ssrc)
                packets.append(Packet(31, address, SBC_IP, rtp, target, header + bytes(160)))
                report = struct.pack("!BBHI", 0x80, 201, 1, ssrc)
                packets.append(Packet(31.1, address, SBC_IP, rtp + 1, target + 1, report))
            if cleanup:
                packets.extend([leg(52, 0, "BYE", 2, "bye", ";tag=dest"),
                                leg(53, 1, "BYE", 2, "bye", ";tag=dest"),
                                leg(54, 1, "BYE", 2, "bye", ";tag=dest", 200),
                                leg(55, 0, "BYE", 2, "bye", ";tag=dest", 200),
                                ng(53.5, name, "delete", port=port)[0]])
        else:
            bye = 50 + 10 * index
            packets.extend([leg(bye, 0, "BYE", 2, "bye", ";tag=dest"),
                            leg(bye + 1, 1, "BYE", 2, "bye", ";tag=dest"),
                            leg(bye + 2, 1, "BYE", 2, "bye", ";tag=dest", 200),
                            leg(bye + 3, 0, "BYE", 2, "bye", ";tag=dest", 200),
                            *ng(bye + 4, name, "delete", port=port)])
    evidence["rejected_sip"] = {"call_id": "denied-in", "caller": "192.168.56.11",
                                "target": "192.168.56.31", "status": 503}
    packets.extend([sip(32, "denied-in", "INVITE", 1, "denied", ""),
                    sip(33, "denied-in", "INVITE", 1, "denied", ";tag=dest", 503),
                    sip(34, "denied-in", "ACK", 1, "denied", ";tag=dest")])
    if cleanup:
        def inventory(names):
            return {"b2be_list": [{"callid": call_id, "logic_key": name} for name in names
                                 for call_id in evidence[name]["sip_call_ids"]],
                    "b2b_list": {"Tuples": [{"key": name} for name in names]}}

        evidence["lost"]["sip_cleanup"] = {"before": inventory(("lost", "survivor", "new")),
                                            "after": inventory(("survivor", "new"))}
    return packets, evidence


class DaemonFailureTests(unittest.TestCase):
    def test_replays_isolation_and_new_call(self):
        packets, evidence = fixture()
        self.assertEqual(verify_failure(packets, evidence, 80)["fault_at"], 30)

    def test_rejects_output_in_dead_set_and_forwarded_denial(self):
        packets, evidence = fixture()
        for wrong, reason in (
                (Packet(31.5, SBC_IP, "192.168.56.100", 30002, 21000, b"leaked"), "egresso observado"),
                (sip(32.5, "denied-out", "INVITE", 1, "forwarded", ""), "INVITE de egresso"),
                (sip(35, "denied-out", "INVITE", 1, "forwarded", ""), "INVITE de egresso")):
            with self.subTest(reason=reason), self.assertRaisesRegex(ValueError, reason):
                verify_failure([*packets, wrong], evidence, 80)

    def test_requires_ng_confirmation_on_live_set(self):
        packets, evidence = fixture()
        with self.assertRaisesRegex(ValueError, "sem resposta"):
            verify_failure([p for p in packets if p.time != 41.1], evidence, 80)

    def test_rejected_call_cannot_touch_other_sessions_on_live_set(self):
        packets, evidence = fixture()
        unexpected = ng(32.5, "unknown-call", "offer", sdp("192.168.56.11", 21000),
                        sdp(SBC_IP, 30150), 22231)
        with self.assertRaisesRegex(ValueError, "operação NG de sessão no set saudável"):
            verify_failure([*packets, *unexpected], evidence, 80)

    def test_requires_bye_before_delete_on_live_set(self):
        packets, evidence = fixture()
        early_delete = [replace(p, time=p.time - 10) if p.time in (64, 64.1) else p for p in packets]
        with self.assertRaisesRegex(ValueError, "DELETE NG sem BYE"):
            verify_failure(early_delete, evidence, 80)

    def test_requires_fault_probe_in_both_rtp_and_rtcp_captures(self):
        packets, evidence = fixture()
        for port, protocol in ((21000, "RTP"), (21001, "RTCP"), (22000, "RTP"), (22001, "RTCP")):
            clipped = [p for p in packets if not 30 < p.time < 32 or p.sport != port]
            with self.subTest(port=port), self.assertRaisesRegex(ValueError, f"sonda {protocol}"):
                verify_failure(clipped, evidence, 80)

    def test_proves_affected_bye_and_inventory_without_ok_from_dead_daemon(self):
        packets, evidence = fixture(cleanup=True)
        cleanup = verify_failure(packets, evidence, 80)["lost"]["sip_cleanup"]
        self.assertEqual(cleanup["status"], "PASS")
        self.assertEqual(cleanup["wire_bye_at"], [52, 53])
        self.assertEqual(cleanup["ng_delete_attempts_to_failed_daemon"], 1)

    def test_incomplete_affected_bye_remains_a_failure_with_inventory_proof(self):
        packets, evidence = fixture(cleanup=True)
        packets = [p for p in packets if p.time != 55]
        cleanup = verify_failure(packets, evidence, 80)["lost"]["sip_cleanup"]
        self.assertEqual(cleanup["status"], "FAIL")
        self.assertEqual(cleanup["wire_final_statuses"], [[], [200]])
        self.assertIn("wire_error", cleanup)

    def test_inventory_requires_identity_before_and_no_residue_with_survivors_after(self):
        for case in ("identity", "leg", "tuple", "healthy"):
            packets, evidence = fixture(cleanup=True)
            cleanup = evidence["lost"]["sip_cleanup"]
            before, after = cleanup["before"], cleanup["after"]
            if case == "identity":
                before["b2be_list"].pop(0)
            elif case == "leg":
                after["b2be_list"].append({"callid": "lost-out", "logic_key": "lost"})
            elif case == "tuple":
                after["b2b_list"]["Tuples"].append({"key": "lost"})
            else:
                after["b2be_list"].pop()
            with self.subTest(case=case):
                result = verify_failure(packets, evidence, 80)["lost"]["sip_cleanup"]
                self.assertEqual(result["status"], "FAIL")
                self.assertIn("inventory_error", result)
                self.assertNotIn("wire_error", result)

    def test_observes_inventory_even_after_bye_timeout(self):
        _, evidence = fixture(cleanup=True)
        start = evidence["lost"]["sip_cleanup"]["before"]
        end = evidence["lost"]["sip_cleanup"]["after"]
        call = Mock()
        call.hangup.side_effect = TimeoutError("sem resposta da outra perna")
        with patch("bridge_daemon_failure.b2b_inventory", side_effect=(start, end)) as snapshot:
            result = observe_cleanup(call, "/socket", evidence["lost"], (evidence["survivor"], evidence["new"]))
        self.assertEqual(snapshot.call_count, 2)
        self.assertEqual(result["sip_error"]["type"], "TimeoutError")
        self.assertEqual(result["before"], start)
        self.assertEqual(result["after"], end)
        self.assertNotIn("inventory_error", result)

    def test_signals_only_owned_identity(self):
        proc = Mock(spec=subprocess.Popen)
        proc.pid = 42
        sigkill = 9  # Número no Linux, inclusive ao rodar o teste offline no Windows.
        proc.wait.return_value = -sigkill
        identity = {"pid": 42, "start_ticks": 15, "inode": "7", "netns": "net:[6]"}
        with (patch("bridge_daemon_failure.daemon_identity") as read,
              patch("bridge_daemon_failure.os.pidfd_open", create=True, return_value=11),
              patch("bridge_daemon_failure.os.close") as close,
              patch("bridge_daemon_failure.signal.SIGKILL", create=True, new=sigkill),
              patch("bridge_daemon_failure.signal.pidfd_send_signal", create=True) as kill,
              patch("bridge_daemon_failure.assert_closed_ng") as closed):
            read.return_value = {**identity, "inode": "8"}
            with self.assertRaisesRegex(ValueError, "identidade"):
                stop_owned_daemon(proc, 22230, identity)
            kill.assert_not_called()
            close.assert_called_once_with(11)
            read.return_value = identity
            stop_owned_daemon(proc, 22230, identity)
            kill.assert_called_once_with(11, signal.SIGKILL)
            closed.assert_called_once_with(22230)
