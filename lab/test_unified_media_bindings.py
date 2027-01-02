"""Exercise the IPv4 media addresses accepted by the unified installer preflight."""

from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


INSTALLER = Path(__file__).resolve().parents[1] / "installer/install-v0.1.sh"


class UnifiedMediaBindingsTest(unittest.TestCase):
    def test_pair_inventory_checks_every_bind_against_linux(self):
        block = INSTALLER.read_text(encoding="utf-8").split("\nvalidate_bindings() {\n", 1)[1]
        validator = block.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        with TemporaryDirectory() as folder:
            media, signaling, pair = (Path(folder) / name for name in ("media", "sip", "pair.json"))
            media.write_text("[rtpengine]\ninterface=inside/192.168.56.20;outside/192.168.56.21!198.51.100.50\n"
                             "listen-ng=127.0.0.1:2223\n", encoding="ascii")
            signaling.write_text("socket=udp:192.168.56.20:5060\n", encoding="ascii")
            pair.write_text('{"media_bind":"192.168.56.20","media_interfaces":['
                            '{"name":"inside","bind":"192.168.56.20","advertised_ip":null},'
                            '{"name":"outside","bind":"192.168.56.21","advertised_ip":"198.51.100.50"}]}',
                            encoding="ascii")
            args = (media, signaling, "192.168.56.20", "192.168.56.20", "0", pair)
            for second in (False, True):
                addresses = '[{"addr_info":[{"local":"192.168.56.20"}' + (
                    ',{"local":"192.168.56.21"}' if second else "") + "]}]"
                stub = f"import subprocess\nsubprocess.check_output = lambda args: {addresses!r}\n"
                result = subprocess.run([sys.executable, "-c", stub + validator, *args], capture_output=True, text=True)
                if second:
                    self.assertEqual(result.returncode, 0, result.stderr)
                else:
                    self.assertIn("media IP must already be configured: 192.168.56.21", result.stderr)
                    self.assertNotEqual(result.returncode, 0)
            offline = subprocess.run([sys.executable, "-c", validator, *args[:4], "1", pair],
                                     capture_output=True, text=True)
            self.assertEqual(offline.returncode, 0, offline.stderr)

    def test_media_bind_and_advertised_address(self):
        block = INSTALLER.read_text(encoding="utf-8").split("\nvalidate_bindings() {\n", 1)[1]
        validator = block.split("<<'PY'\n", 1)[1].split("\nPY\n", 1)[0]
        with TemporaryDirectory() as folder:
            media, signaling = (Path(folder) / name for name in ("rtpengine.conf", "opensips.cfg"))
            signaling.write_text("socket=udp:192.168.56.20:5060\n", encoding="utf-8")
            primary, separate = "192.168.56.20", "192.168.56.21"
            for media_ip, interface, error in (
                (primary, primary, None),
                (primary, primary + "!198.51.100.50", None),
                (separate, separate + "!198.51.100.50", None),
                (primary, separate + "!198.51.100.50", "media interface does not match the selected RTPengine bind address"),
                (separate, primary, "media interface does not match the selected RTPengine bind address"),
                (primary, primary + "!", "media advertised address must be an IPv4 address"),
                (primary, primary + "!2001:db8::50", "media advertised address must be an IPv4 address"),
                (primary, primary + "!224.0.0.1", "media advertised address must be IPv4 unicast"),
                (primary, primary + "!127.0.0.1", "media advertised address must be IPv4 unicast"),
                (primary, primary + "!198.51.100.50;192.168.56.21", "media advertised address must be an IPv4 address"),
            ):
                with self.subTest(media_ip=media_ip, interface=interface):
                    media.write_text(f"[rtpengine]\ninterface = {interface}\nlisten-ng = 127.0.0.1:2223\n",
                                     encoding="utf-8")
                    result = subprocess.run([sys.executable, "-c", validator, media, signaling, primary, media_ip, "1", Path(folder) / "absent.json"],
                                            capture_output=True, text=True)
                    if error is None:
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(result.stdout.strip(), "192.168.56.20:5060")
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertIn(error, result.stderr)
