from hashlib import sha256
import ipaddress
import json
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from bridge_internal_latency import Observation
from rc2_direction_probe import DirectionCohortProbe, DirectionProbe, check_chains, lightsail_profile, parse_sdp, render_direction
from rc2_report import CODECS, FRAMES, verify_ng
from rc2_runner import ROOT
from hold_sip import SBC, UAC, UAS


def chain_rows(codec, encoder):
    chains = [f"{codec}/8000 -> G729/8000", f"G729/8000 -> {codec}/8000"]
    return [{"chain": name, "num": 0, "packets": frames, "bytes": frames*size, "samples": frames*160}
            for name, size, frames in zip(chains, (160, 20), (FRAMES, 0) if encoder else (0, FRAMES))]


def record(pair, sport, dport, pt, count, data):
    udp = (struct.pack("!HHHH", sport, dport, len(data)+20, 0)
           + struct.pack("!BBHII", 128, pt, count, count*160, 12) + data)
    header = bytearray(20)
    header[0], header[9] = 0x45, 17
    header[12:20] = b"".join(ipaddress.IPv4Address(host).packed for host in pair)
    packet = bytes(12) + b"\x08\x00" + header + udp
    return struct.pack("<IIII", 1 + count//50, count%50*20000, len(packet), len(packet)) + packet


class DirectionTest(TestCase):
    def test_lightsail_requires_isolated_namespace_two_cpus_no_ipv4_or_ipv6_default(self):
        for routes, cpus, expected in (((b"", b""), {0, 1}, True), ((b"default",), {0, 1}, False),
                                       ((b"", b"default"), {0, 1}, False), ((b"", b""), {1}, False)):
            with self.subTest(routes=routes, cpus=cpus), patch("rc2_direction_probe.check_network",
                return_value="net:[42]") as isolate, patch("rc2_direction_probe.subprocess.check_output",
                side_effect=routes), patch("rc2_direction_probe.os.sched_getaffinity", create=True, return_value=cpus):
                if expected:
                    self.assertEqual(lightsail_profile()["namespace_rede"], "net:[42]")
                else:
                    with self.assertRaises(ValueError):
                        lightsail_profile()
                isolate.assert_called_once_with(False)

    def test_sipp_retains_local_port_and_dialog_without_sending(self):
        for name in ("p0-uac.xml", "p0-uas-g729.xml"):
            text = (ROOT/"lab/sipp"/name).read_text(encoding="utf-8")
            for transmitting in (True, False):
                xml = render_direction(text, transmitting)
                self.assertIn("[rtpstream_audio_port]", xml)
                self.assertIn("a=sendonly" if transmitting else "a=recvonly", xml)
                self.assertEqual(xml.count('exec rtp_stream="'), int(transmitting))
                self.assertIn("BYE", xml)

    def test_sdp_rejects_default_direction_changed_pt_and_connection(self):
        sdp = f"c=IN IP4 {SBC}\na=sendrecv\nm=audio 30002 RTP/AVP 18\na=rtpmap:18 G729/8000\na=sendonly\n"
        self.assertEqual(parse_sdp(sdp, SBC, "G729", "sendonly"), 30002)
        for original, new in (("a=sendonly", ""), (" 18\n", " 18 8\n"), ("G729/8000", "PCMA/8000"),
                              (SBC, UAC), ("30002", "0"), ("a=sendonly", "a=sendonly\na=recvonly")):
            with self.subTest(original=original), self.assertRaises(ValueError):
                parse_sdp(sdp.replace(original, new), SBC, "G729", "sendonly")

    def test_ng_accepts_idle_or_absent_inverse_but_abba_still_requires_both(self):
        for codec in CODECS:
            for encoder in (False, True):
                stats = chain_rows(codec, encoder)
                check_chains(stats, codec, encoder)
                check_chains([r for r in stats if r["packets"]], codec, encoder)
                with self.assertRaises(ValueError):
                    verify_ng(stats, codec, 1)
                with self.assertRaises(ValueError):
                    check_chains([], codec, encoder)
                next(r for r in stats if not r["packets"])["bytes"] = 20
                with self.assertRaises(ValueError):
                    check_chains(stats, codec, encoder)

    def exercise_capture(self, folder, codec, encoder, *, silent_packet=False, drop=False, bad_query=False):
        source, target = (UAC, UAS) if encoder else (UAS, UAC)
        pairs = {(UAC, SBC): (21000, 30000), (SBC, UAC): (30000, 21000),
                 (UAS, SBC): (22000, 30002), (SBC, UAS): (30002, 22000)}
        bodies = []
        for pair, (port, _) in pairs.items():
            leg = codec if UAC in pair else "G729"
            pt = CODECS.get(leg, 18)
            offer = pair in ((UAC, SBC), (SBC, UAS))
            direction = "sendonly" if offer == encoder else "recvonly"
            body = f"c=IN IP4 {pair[0]}\r\nm=audio {port} RTP/AVP {pt}\r\na={direction}\r\n"
            bodies.append((*pair, "INVITE" if offer else "", "" if offer else "200",
                           leg, ("sip\r\n\r\n"+body).encode().hex()))
        active, end = (source, SBC), (SBC, target)
        size = 160 if encoder else 20
        media_in, media_out = bytes([1])*size, bytes([2])*(180-size)
        g711, g729 = (folder/"g711", folder/"g729")
        (g711 if encoder else g729).write_bytes(media_in*FRAMES)
        capture = folder/"record.pcap"
        source_pt, target_pt = (CODECS[codec], 18) if encoder else (18, CODECS[codec])
        with capture.open("wb") as pcap:
            pcap.write(struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1))
            for i in range(FRAMES):
                pcap.write(record(active, *pairs[active], source_pt, i, media_in))
                if not drop or i != 9:
                    pcap.write(record(end, *pairs[end], target_pt, i, media_out))
            if silent_packet:
                pcap.write(record(end[::-1], *pairs[end[::-1]], target_pt, 0, media_out))
        probe = DirectionProbe(encoder)
        probe.ng_call = "test"
        probe.ng_query = {"result": "ok", "tags": {"example": {"medias": [{"streams": [
            {"local port": pairs[(SBC, host)][0], "flags": ["RTP"],
             "stats": {"packets": int(host == source or bad_query)}} for host in (UAC, UAS)]}]}}}
        sip = {"plateau_start_ns": 1_000_000_000, "plateau_end_ns": 5_000_000_000}
        reports = [{**sip, "establishment_extents": {"call_ids": [leg]}} for leg in (codec, "G729")]
        gold = sha256(media_out*FRAMES).hexdigest()
        with patch("rc2_direction_probe.verify", side_effect=reports), patch(
            "rc2_direction_probe.rows", side_effect=(iter(bodies), iter(()))
        ), patch("rc2_direction_probe.OUTPUT", {codec: (gold, gold)}), patch(
            "rc2_direction_probe.verify_audio", return_value=(20, 20)
        ):
            return probe.validate(capture, codec, chain_rows(codec, encoder), g711, g729)

    def test_four_codec_directions_and_rejected_regressions(self):
        with TemporaryDirectory() as temporary:
            folder = Path(temporary)
            for codec in CODECS:
                for encoder in (False, True):
                    result = self.exercise_capture(folder, codec, encoder)
                    self.assertEqual(sorted(r["pacotes"] for r in result["rtp"].values()), [0, 0, FRAMES, FRAMES])
                    for defect in ("silent_packet", "drop", "bad_query"):
                        with self.subTest(codec=codec, encoder=encoder, defect=defect), self.assertRaises(ValueError):
                            self.exercise_capture(folder, codec, encoder, **{defect: True})

    def exercise_cohort(self, folder, encoder, defect=None):
        codec = "PCMA"
        source, target = (UAC, UAS) if encoder else (UAS, UAC)
        probe = DirectionCohortProbe(encoder, 2, 22230)
        probe.samples = {}
        bodies = []
        capture = folder / "cohort.pcap"
        payloads = {UAC: b"a" * 160, UAS: b"b" * 20}
        g711, g729 = folder / "g711", folder / "g729"
        g711.write_bytes(payloads[UAC] * FRAMES)
        g729.write_bytes(payloads[UAS] * FRAMES)
        with capture.open("wb") as stream:
            stream.write(struct.pack("<IHHIIII", 0xa1b2c3d4, 2, 4, 0, 0, 65535, 1))
            for i in range(2):
                relay = {UAC: 30000 + i * 4, UAS: 30002 + i * 4}
                ep = {UAC: 21000 + i * 2, UAS: 22000 + i * 2}
                probe.samples[str(i)] = {"portas": {relay[source]: 20, relay[target]: int(defect == "ng")},
                                         "captured_ns": 2_500_000_000}
                for host in (UAC, UAS):
                    leg = codec if host == UAC else "G729"
                    pt = 8 if host == UAC else 18
                    for src, dst, port in ((host, SBC, ep[host]), (SBC, host, relay[host])):
                        offer = (src, dst) in ((UAC, SBC), (SBC, UAS))
                        direction = "sendonly" if offer == encoder else "recvonly"
                        body = f"c=IN IP4 {src}\r\nm=audio {port} RTP/AVP {pt}\r\na={direction}\r\n"
                        bodies.append((src, dst, "INVITE" if offer else "", "" if offer else "200",
                                       f"{host}-{i}", ("sip\r\n\r\n" + body).encode().hex()))
                for index in range(FRAMES):
                    for host in (source, target):
                        pair = (host, SBC) if host == source else (SBC, host)
                        ports = (ep[host], relay[host]) if host == source else (relay[host], ep[host])
                        if defect == "drop" and host == target and i == 1 and index == 9:
                            continue
                        stream.write(record(pair, *ports, 8 if host == UAC else 18, index, payloads[host]))
                if defect == "silent":
                    stream.write(record((target, SBC), ep[target], relay[target], 8 if target == UAC else 18,
                                        0, payloads[target]))
        requests, replies = {}, {}
        for i in range(2):
            for j, (command, host, port, relay) in enumerate((
                    ("offer", UAC, 21000 + 2*i, 30002 + 4*i),
                    ("answer", UAS, 22000 + 2*i, 30000 + 4*i),
                    ("delete", UAC, 0, 0))):
                cookie = (12345, f"{command}{i}".encode())
                cid = str(1 - i) if defect == "swapped_answer" and command == "answer" else str(i)
                def body(address, media_port):
                    return f"c=IN IP4 {address}\r\nm=audio {media_port} RTP/AVP 8\r\n"
                request = {"command": command, "call-id": cid, "sdp": body(host, port)}
                reply = {"result": "ok", "sdp": body(SBC, relay)}
                requests[cookie] = Observation((2*j+1, 2*j+1), json.dumps(request).encode())
                replies[cookie] = Observation((2*j+2, 2*j+2), json.dumps(reply).encode())
        if defect == "swapped_silent":
            silent0 = 30002 if encoder else 30000
            silent1 = silent0 + 4
            del probe.samples["0"]["portas"][silent0], probe.samples["1"]["portas"][silent1]
            probe.samples["0"]["portas"][silent1] = probe.samples["1"]["portas"][silent0] = 0
        if defect == "swapped_cid":
            probe.samples["0"], probe.samples["1"] = probe.samples["1"], probe.samples["0"]
        reports = [{"plateau_start_ns": 1_000_000_000, "plateau_end_ns": 5_000_000_000,
                    "establishment_extents": {"call_ids": [f"{host}-0", f"{host}-1"]}} for host in (UAC, UAS)]
        stats = chain_rows(codec, encoder)
        for row in stats:
            for key in ("packets", "bytes", "samples"):
                row[key] *= 2
        golden = sha256(payloads[target] * FRAMES).hexdigest()
        if defect == "missing_sdp":
            bodies.pop()
        with patch("rc2_direction_probe.verify", side_effect=reports), patch(
            "rc2_direction_probe.rows", side_effect=(iter(bodies), iter(()))
        ), patch("rc2_direction_probe.OUTPUT", {codec: (golden, golden)}), patch(
            "rc2_direction_probe.verify_audio", return_value=(20, 20)
        ) as tones, patch("cohort_ng.collect", return_value=({}, {}, requests, replies)), patch("bridge_internal_latency.analyze", return_value={"calls": 2}):
            result = probe.validate(capture, codec, stats, g711, g729)
            self.assertEqual(tones.call_count, 2)
            return result

    def test_multi_dialog_direction_and_negative_evidence(self):
        with TemporaryDirectory() as directory:
            for encoder in (False, True):
                result = self.exercise_cohort(Path(directory), encoder)
                self.assertEqual(sorted(map(len, result["rtp"].values())), [0, 0, 2, 2])
                for i in range(2):
                    dialog = result["dialogos_ng"][str(i)]
                    self.assertEqual((dialog["sip_uac_id"], dialog["sip_uas_id"]), (f"{UAC}-{i}", f"{UAS}-{i}"))
                for defect in ("silent", "drop", "ng", "missing_sdp", "swapped_silent", "swapped_cid", "swapped_answer"):
                    with self.subTest(encoder=encoder, defect=defect), self.assertRaises(ValueError):
                        self.exercise_cohort(Path(directory), encoder, defect)
