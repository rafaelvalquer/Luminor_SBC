"""Regressões de cardinalidade, reconstrução TCP e pareamento das pernas SIP."""
import ipaddress
from dataclasses import replace
from hashlib import sha256
from pathlib import Path
import shutil
import struct
import tempfile
import unittest
from unittest.mock import patch

from hold_sip import SBC, UAC, UAS, Packet
from transport_cohort import capture_profile, elf_global_objects, module_evidence, runtime_identity, verify_compiler
from rc2_routed_media import Stream
from transport_cohort_proof import media_window, messages, pair_dialogs, signaling, verify_forwarding


def leg(origin, peer, call, seq, start, offset):
    for index, (request, status, method, number) in enumerate([
            ("INVITE", None, "INVITE", seq), ("", 200, "INVITE", seq), ("ACK", None, "ACK", seq),
            ("BYE", None, "BYE", seq + 1), ("", 200, "BYE", seq + 1)]):
        at = start + [0, 50_000_000, 100_000_000, 4_100_000_000, 4_200_000_000][index]
        packet = Packet(at, peer if status else origin, call, number, method, request, status, f"orig-{call}",
                        "" if index == 0 else f"dest-{call}", f"branch-{method}")
        yield origin if status else peer, packet, (20000 + offset if index == 0 else 30000 + offset) if index < 2 else None


def cohort():
    events = []
    for i in range(2):
        events.extend(leg(UAC, SBC, f"in-{i}", 1, 10_000_000*i, 2*i))
        events.extend(leg(SBC, UAS, f"out-{i}", 37, 10_000_000*i+1_000_000, 100+2*i))
    return sorted(events, key=lambda row: row[1].at)


def wire(call, direction=None):
    body = (f"v=0\r\no=lab 1 1 IN IP4 {UAC}\r\ns=lab\r\nc=IN IP4 {UAC}\r\nt=0 0\r\n"
            "m=audio 21000 RTP/AVP 8\r\na=rtpmap:8 PCMA/8000\r\n")
    if direction is not None:
        body += f"a={direction}\r\n"
    return (f"INVITE sip:7000@{SBC} SIP/2.0\r\nVia: SIP/2.0/TCP {UAC}:5060;branch=z9hG4bK-{call}\r\n"
            f"From: <sip:6000@{UAC}>;tag=a-{call}\r\nTo: <sip:7000@{SBC}>\r\nCall-ID: {call}\r\n"
            f"CSeq: 1 INVITE\r\nContent-Type: application/sdp\r\nContent-Length: {len(body)}\r\n\r\n{body}").encode()


def capture_tcp(path, chunks):
    with path.open("wb") as target:
        target.write(struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1))
        seq = 101
        for i, chunk in enumerate(chunks):
            tcp = struct.pack("!HHIIBBHHH", 5060, 5060, seq, 17, 80, 24, 65535, 0, 0)
            ip = struct.pack("!BBHHHBBH4s4s", 69, 0, 40+len(chunk), i, 0, 64, 6, 0,
                             ipaddress.ip_address(UAC).packed, ipaddress.ip_address(SBC).packed)
            frame = bytes(12) + b"\x08\x00" + ip + tcp + chunk
            target.write(struct.pack("<IIII", 1+i, 0, len(frame), len(frame)) + frame)
            seq += len(chunk)


def elf_fixture(*, table_type=11, machine=62, info=0x11, owner=1, size=184, label=b"proto_tcp_exports", link=2, owner_type=8, owner_offset=0):
    strings = b"\0" + label + b"\0"
    entries = bytes(24) + struct.pack("<IBBHQQ", 1, info, 0, owner, 0x1000, size)
    shoff = 64 + len(strings) + len(entries)
    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    header = struct.pack("<16sHHIQQQIHHHHHH", ident, 3, machine, 1, 0, 0, shoff, 0, 64, 0, 0, 64, 4, 0)
    sections = [bytes(64), struct.pack("<IIQQQQIIQQ", 0, owner_type, 3, 0x1000, owner_offset, 184, 0, 0, 8, 0),
                struct.pack("<IIQQQQIIQQ", 0, 3, 0, 0, 64, len(strings), 0, 0, 1, 0),
                struct.pack("<IIQQQQIIQQ", 0, table_type, 0, 0, 64+len(strings), len(entries), link, 0, 8, 24)]
    return header + strings + entries + b"".join(sections)


class TransportCohortTests(unittest.TestCase):
    def test_pairs_via_ng_not_call_order(self):
        report, ports, offers = signaling(cohort(), 2)
        self.assertEqual(report["min_established"], 2)
        sessions = {str(i): {"porta_uac": 20000+2*i, "relay_uac": 30000+2*i,
                             "relay_uas": 20100+2*i, "porta_uas": 30100+2*i} for i in (1, 0)}
        self.assertEqual(pair_dialogs(sessions, ports, offers)["ms"]["p99"], 1)
        self.assertEqual(sessions["1"]["call_id_uas"], "out-1")
        offers["uas", "out-1"] = (20102, 0)
        with self.assertRaisesRegex(ValueError, "temporal"):
            pair_dialogs(sessions, ports, offers)

    def test_rejects_reused_dialog_and_missing_ack(self):
        data = cohort()
        with self.assertRaises(ValueError):
            signaling([row for row in data if not (row[1].call_id == "out-1" and row[1].method == "ACK")], 2)
        with self.assertRaisesRegex(ValueError, "B2BUA"):
            signaling([(dst, replace(p, call_id="in-0") if p.call_id == "out-0" else p, port)
                       for dst, p, port in data], 2)

    def test_rejects_answer_without_sdp(self):
        data = [(dst, p, None if p.status == 200 else port) for dst, p, port in cohort()]
        with self.assertRaisesRegex(ValueError, "SDP"):
            signaling(data, 2)

    def test_elf_fallback_and_bounds(self):
        name = "proto_tcp_exports"
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp)
            (runtime / "bin").mkdir()
            binary = runtime / "bin/opensips"
            for table_type in (2, 11):
                binary.write_bytes(elf_fixture(table_type=table_type))
                with patch("transport_cohort.subprocess.check_output", side_effect=FileNotFoundError):
                    result = module_evidence(runtime, ["proto_tcp.so"])["modulos_embutidos"]["proto_tcp.so"]
                self.assertEqual(result["metodo"], "python_elf64_le_x86_64")
                self.assertEqual(result["elf_sha256"], sha256(binary.read_bytes()).hexdigest())
                self.assertEqual(result["simbolo"], name)
            for changes in (dict(info=0x12), dict(info=1), dict(owner=0), dict(owner=4), dict(size=0),
                            dict(size=185), dict(label=b"proto_tcp_exports_extra")):
                with self.subTest(changes=changes):
                    binary.write_bytes(elf_fixture(**changes))
                    self.assertEqual(elf_global_objects(binary, [name]), set())
            for corrupt in (elf_fixture()[:-5], elf_fixture(link=5), elf_fixture(link=1), elf_fixture(machine=3), elf_fixture(owner_type=1, owner_offset=99999)):
                binary.write_bytes(corrupt)
                with self.assertRaises(ValueError):
                    elf_global_objects(binary, [name])

    def test_capture_buffering_by_cohort(self):
        self.assertEqual(capture_profile(10), (["--immediate-mode", "-U"], .25))
        for calls in (11, 25, 50):
            self.assertEqual(capture_profile(calls), ([], 2.0))

    def test_module_provenance(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = Path(temp)
            (runtime / "bin").mkdir()
            (runtime / "modules").mkdir()
            (runtime / "bin/opensips").write_bytes(b"ELF-lab")
            (runtime / "modules/tm.so").write_bytes(b"module")
            table = ("   1: 0000001000   184 OBJECT  GLOBAL DEFAULT   22 proto_tcp_exports\n"
                     "   2: 0000002000   184 OBJECT  GLOBAL DEFAULT   22 proto_udp_exports\n")
            with patch("transport_cohort.subprocess.check_output", return_value=table) as readelf:
                proof = module_evidence(runtime, ("proto_tcp.so", "proto_udp.so", "tm.so"))
                self.assertEqual(set(proof["modulos_sha256"]), {"tm.so"})
                self.assertEqual(set(proof["modulos_embutidos"]), {"proto_tcp.so", "proto_udp.so"})
                for name, item in proof["modulos_embutidos"].items():
                    self.assertEqual(item["simbolo"], name[:-3] + "_exports")
                    self.assertEqual(item["elf_sha256"], sha256(b"ELF-lab").hexdigest())
                readelf.assert_called_once()
                with self.assertRaises(FileNotFoundError):
                    module_evidence(runtime, ("b2b_logic.so",))
            for invalid in (table.replace("22 proto_tcp", "UND proto_tcp"), table.replace("GLOBAL", "LOCAL"),
                            table.replace("OBJECT", "FUNC"), table.replace("tcp_exports", "tcp_exports_other")):
                with self.subTest(table=invalid), patch("transport_cohort.subprocess.check_output", return_value=invalid):
                    with self.assertRaisesRegex(ValueError, "sem definição global"):
                        module_evidence(runtime, ("proto_tcp.so",))

    def test_runtime_requires_binaries_and_independent_compiler(self):
        baseline = {"bin/opensips": "sip", "bin/rtpengine": "rtp", "opensips-example.cfg": "lightsail"}
        local = dict(baseline, **{"opensips-example.cfg": "hostinger"})
        self.assertEqual(runtime_identity(local, baseline)["exemplo_bancada_sha256"], "hostinger")
        for name in ("bin/opensips", "bin/rtpengine"):
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, "binário"):
                runtime_identity(dict(local, **{name: "outro"}), baseline)
        self.assertEqual(len(verify_compiler()), 64)

    @unittest.skipUnless(shutil.which("tshark"), "requer tshark")
    def test_sdp_direction(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "stream.pcap"
            for direction in ("sendrecv", "inactive", "sendonly", "recvonly"):
                with self.subTest(direction=direction):
                    capture_tcp(path, [wire("fixture", direction)])
                    if direction == "sendrecv":
                        self.assertEqual(len(list(messages(path))), 1)
                    else:
                        with self.assertRaisesRegex(ValueError, "bidirecional"):
                            list(messages(path))

    def test_media_window_during_active_audio(self):
        sip = {"plateau_start_ns": 0, "plateau_end_ns": 5_500_000_000}
        samples = {"a": {"captured_ns": 356_475_000}, "b": {"captured_ns": 359_000_000}}
        window = media_window(sip, samples)
        self.assertEqual(window, (356_475_000, 2_356_475_000))
        for first_ns in (91_570_000, 123_689_000):
            stream = Stream(0, 0, 1, 200)
            count_from_ack = 0
            for i in range(200):
                at = first_ns + i*20_000_000
                count_from_ack += at < 2_000_000_000
                stream.add(i, i*160, 1, bytes(160), at, window[0] <= at < window[1])
            self.assertLess(count_from_ack, 98)
            self.assertEqual(stream.finish(window)["window_frames"], 100)
        self.assertEqual(media_window(dict(sip, plateau_start_ns=400_000_000), samples)[0], 400_000_000)
        with self.assertRaisesRegex(ValueError, "patamar SIP"):
            media_window(dict(sip, plateau_end_ns=2_350_000_000), samples)

    def test_swapped_audio_with_same_tone(self):
        sessions = {}
        streams = {}
        for i in (0, 1):
            uac, uas = (21000+2*i, 30000+2*i), (22000+2*i, 31000+2*i)
            sessions[i] = dict(porta_uac=uac[0], porta_uas=uas[0], relay_uac=uac[1], relay_uas=uas[1])
            streams[(UAC, SBC), uac] = streams[(SBC, UAS), uas[::-1]] = (100+i, 0, 640)
            streams[(UAS, SBC), uas] = streams[(SBC, UAC), uac[::-1]] = (200+i, 0, 640)
        verify_forwarding(sessions, streams)
        a, b = ((SBC, UAS), (31000, 22000)), ((SBC, UAS), (31002, 22002))
        streams[a], streams[b] = streams[b], streams[a]
        with self.assertRaisesRegex(ValueError, "cruzada"):
            verify_forwarding(sessions, streams)

    @unittest.skipUnless(shutil.which("tshark"), "requer tshark")
    def test_tshark_split_and_coalesced_pdus(self):
        first, second = wire("call-a"), wire("call-b")
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "stream.pcap"
            capture_tcp(path, [first[:-27], first[-27:] + second])
            result = list(messages(path))
        self.assertEqual([(p.call_id, p.at, port) for _, p, port in result],
                         [("call-a", 2_000_000_000, 21000), ("call-b", 2_000_000_000, 21000)])


if __name__ == "__main__":
    unittest.main()
