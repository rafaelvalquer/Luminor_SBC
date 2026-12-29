from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
import json
from pathlib import Path
import socket
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "benchmarks/capacity-cps10/generator"))

from bridge_capture import Packet
from bridge_config import SBC_IP, render_sets
from capacity_config import capacity_layout
from rc1_admission import B2B_INIT, BOUNDARY_CALL, DESTINATION, VARIABLE, WITNESS, render_boundary_witness, render_closed, verify_boundary, read_switch, request_switch
from rc1_revision import MARKER


class RC1AdmissionTest(unittest.TestCase):
    base = Path(__file__).resolve().parents[3] / "engines/opensips/templates/p0.cfg"

    def setUp(self):
        layout = capacity_layout([16, 18, 20, 22], 4, 1500, rc1_ports=True)
        self.artifact = MARKER + render_sets(self.base.read_text(encoding="utf-8"),
                                            layout.daemons, layout.trunk_sets).encode("utf-8")

    @unittest.skipUnless(hasattr(socket, "SO_PASSCRED"), "o MI privado valida credenciais Linux")
    def test_two_mi_clients_have_distinct_reply_sockets(self):
        with TemporaryDirectory() as directory, socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as server:
            endpoint = Path(directory) / "server.sock"
            server.bind(str(endpoint))
            endpoint.chmod(0o600)
            server.settimeout(2)
            with ThreadPoolExecutor(max_workers=2) as executor:
                first = executor.submit(request_switch, endpoint, "first", None)
                second = executor.submit(request_switch, endpoint, "second", None)
                requests = [server.recvfrom(4096) for _ in range(2)]
                self.assertNotEqual(requests[0][1], requests[1][1])
                for packet, reply in reversed(requests):
                    request = json.loads(packet)
                    response = {"jsonrpc": "2.0", "id": request["id"], "result": request["method"]}
                    server.sendto(json.dumps(response).encode(), reply)
                self.assertEqual(first.result(), "first")
                self.assertEqual(second.result(), "second")
            self.assertEqual(list(endpoint.parent.iterdir()), [endpoint])

    def test_gate_is_closed_on_start_and_checks_again_after_tm_registration(self):
        artifact = render_closed(self.artifact).decode("utf-8")
        self.assertTrue(artifact.startswith(MARKER.decode()))
        self.assertIn(f'modparam("cfgutils", "shvset", "{VARIABLE}=i:0")', artifact)
        gate = artifact.split(DESTINATION, 1)[1].split(B2B_INIT, 1)[0]
        tests = f"$shv({VARIABLE}) != 1"
        self.assertEqual(gate.count(tests), 2)
        self.assertLess(gate.index(tests), gate.index("rtp_relay_engage("))
        self.assertLess(gate.rindex("rtp_relay_engage("), gate.index("t_newtran()"))
        self.assertLess(gate.index("t_newtran()"), gate.index("t_was_cancelled()"))
        self.assertLess(gate.index("t_was_cancelled()"), gate.rindex(tests))
        self.assertLess(artifact.index('is_method("CANCEL")'), artifact.index(DESTINATION))

    def test_refuses_unmarked_and_existing_admission_configuration(self):
        for fixture in (self.artifact[len(MARKER):], self.artifact + b"t_newtran();\n",
                        render_closed(self.artifact)):
            with self.subTest(fixture=fixture[:50]), self.assertRaises(ValueError):
                render_closed(fixture)

    def test_boundary_witness_comes_after_the_transaction_and_before_the_recheck(self):
        cfg = render_boundary_witness(self.artifact).decode("utf-8")
        gate = cfg.split(DESTINATION, 1)[1].split(B2B_INIT, 1)[0]
        witness = gate.index(f"$shv({WITNESS}) = 1")
        self.assertIn(f'if ($ci == "{BOUNDARY_CALL.decode()}")', gate)
        self.assertLess(gate.index("t_newtran()"), witness)
        self.assertLess(witness, gate.index('t_reply(503,'))
        self.assertNotIn(WITNESS, render_closed(self.artifact).decode("utf-8"))

    def test_capture_requires_matching_ack_and_no_late_offer(self):
        caller = "192.168.56.10"
        headers = b"Via: SIP/2.0/UDP 192.168.56.10:5060;branch=z9hG4bK1\r\nCall-ID: " + BOUNDARY_CALL + b"\r\n"
        invite = Packet(1, caller, SBC_IP, 5060, 5060,
                        b"INVITE sip:7000 SIP/2.0\r\n" + headers + b"CSeq: 1 INVITE\r\n\r\n")
        final = Packet(2, SBC_IP, caller, 5060, 5060,
                       b"SIP/2.0 503 RC.1 Admission Closed\r\n" + headers +
                       b"To: <sip:7000>;tag=closed\r\nCSeq: 1 INVITE\r\n\r\n")
        ack = Packet(3, caller, SBC_IP, 5060, 5060,
                     b"ACK sip:7000 SIP/2.0\r\n" + headers +
                     b"To: <sip:7000>;tag=closed\r\nCSeq: 1 ACK\r\n\r\n")
        self.assertEqual(verify_boundary([invite, final, ack], (22230,), caller, 4)["ack_at"], 3)
        changed_ack = replace(ack, data=ack.data.replace(b"z9hG4bK1", b"z9hG4bK2"))
        contradictory = replace(final, data=final.data.replace(b"503 RC.1 Admission Closed", b"200 OK"))
        late_offer = Packet(3.5, "127.0.0.1", "127.0.0.1", 31000, 22230, b'1 {"command":"offer"}')
        for packets in ([invite, final, changed_ack], [invite, contradictory, final, ack],
                        [invite, final, ack, late_offer]):
            with self.assertRaises(ValueError):
                verify_boundary(packets, (22230,), caller, 4)

    def test_mi_named_query_replies_with_type_and_value(self):
        server = Path("/tmp/server.sock")
        with patch("rc1_admission.request_switch", return_value={"VAR": {"type": "integer", "value": 0}}) as query:
            self.assertEqual(read_switch(server, VARIABLE), 0)
            query.assert_called_once_with(server, "shv_get", {"name": VARIABLE})
