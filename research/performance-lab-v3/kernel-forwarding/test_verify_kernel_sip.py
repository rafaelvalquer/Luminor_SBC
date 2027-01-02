from types import SimpleNamespace
import unittest

from verify_kernel_sip import Codec, PCMU, negotiated_endpoints


class NegotiatedEndpointsTests(unittest.TestCase):
    def test_static_pcma_and_explicit_mapping(self):
        for mapping in ("", "a=rtpmap:8 pcma/8000\r\n"):
            with self.subTest(mapping=mapping):
                sdp = "c=IN IP4 127.0.0.1\r\nm=audio 30000 RTP/AVP 8\r\n" + mapping
                self.assertEqual(negotiated_endpoints(SimpleNamespace(body=sdp)),
                                 (("127.0.0.1", 30000), ("127.0.0.1", 30001)))

    def test_additional_static_payloads(self):
        for codec in (PCMU, Codec("G729", 18, 20)):
            header = f"c=IN IP4 127.0.0.1\r\nm=audio 30000 RTP/AVP {codec.payload_type}\r\n"
            for mapping in ("", f"a=rtpmap:{codec.payload_type} {codec.name}/8000\r\n"):
                with self.subTest(codec=codec.name, mapping=mapping):
                    self.assertEqual(negotiated_endpoints(SimpleNamespace(body=header + mapping), codec),
                                     (("127.0.0.1", 30000), ("127.0.0.1", 30001)))
            message = SimpleNamespace(body=header + f"a=rtpmap:{codec.payload_type} PCMA/8000\r\n")
            with self.assertRaisesRegex(ValueError, f"SDP PT {codec.payload_type}"):
                negotiated_endpoints(message, codec)

    def test_redefined_and_duplicate_mapping(self):
        for mapping in ("a=rtpmap:8 PCMU/8000\r\n", "a=rtpmap:8 PCMA/8000\r\n" * 2):
            with self.subTest(mapping=mapping):
                sdp = "c=IN IP4 127.0.0.1\r\nm=audio 30000 RTP/AVP 8\r\n" + mapping
                with self.assertRaisesRegex(ValueError, "SDP PT 8"):
                    negotiated_endpoints(SimpleNamespace(body=sdp))
