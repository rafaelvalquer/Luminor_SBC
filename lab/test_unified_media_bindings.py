"""Exercise the IPv4 media addresses accepted by the unified installer preflight."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


INSTALLER = Path(__file__).resolve().parents[1] / "installer/install-v0.1.sh"


class UnifiedMediaBindingsTest(unittest.TestCase):
    def test_media_bind_and_advertised_address(self):
        block = INSTALLER.read_text(encoding="utf-8").split("\nvalidate_bindings() {\n", 1)[1]
        validator = block.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        with TemporaryDirectory() as folder:
            media, signaling = (Path(folder) / name for name in ("rtpengine.conf", "opensips.cfg"))
            signaling.write_text("socket=udp:192.168.56.20:5060\n", encoding="utf-8")
            for interface, error in (
                ("192.168.56.20", None),
                ("192.168.56.20!198.51.100.50", None),
                ("192.168.56.21!198.51.100.50", "media interface does not match --private-ip"),
                ("192.168.56.20!", "media advertised address must be an IPv4 address"),
                ("192.168.56.20!2001:db8::50", "media advertised address must be an IPv4 address"),
                ("192.168.56.20!224.0.0.1", "media advertised address must be IPv4 unicast"),
                ("192.168.56.20!127.0.0.1", "media advertised address must be IPv4 unicast"),
                ("192.168.56.20!198.51.100.50;192.168.56.21", "media advertised address must be an IPv4 address"),
            ):
                with self.subTest(interface=interface):
                    media.write_text(f"[rtpengine]\ninterface = {interface}\nlisten-ng = 127.0.0.1:2223\n",
                                     encoding="utf-8")
                    result = subprocess.run([sys.executable, "-c", validator, media, signaling, "192.168.56.20", "1"],
                                            capture_output=True, text=True)
                    if error is None:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.strip(), "192.168.56.20:5060")
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(error, result.stderr)
