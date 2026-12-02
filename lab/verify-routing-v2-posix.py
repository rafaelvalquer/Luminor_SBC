#!/usr/bin/env python3
"""Exercise static POSIX number rules in a disposable OpenSIPS 3.6.10 process."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engines" / "opensips"))

from routing_numbers_v2 import (  # noqa: E402
    NumberPolicyError, read_egress_number, read_filter, read_manipulation,
    read_original_number, read_pattern, read_substitution,
)


class ContractTests(TestCase):
    def test_easy_fields_and_exact_equivalence(self):
        policy = read_filter({"source": "original", "kind": "exact", "value": "+5(51).0-1"}, "a.filter")
        self.assertEqual(policy.equivalent_pattern(), r"^\+5\(51\)\.0-1$")
        form = {"source": "normalized", "kind": "affix", "strip": 0, "prepend": "11", "append": ""}
        policy = read_manipulation(form, "b.manipulation")
        self.assertEqual((policy.strip, policy.prepend, policy.append), (0, "11", ""))
        with self.assertRaisesRegex(NumberPolicyError, r"b\.manipulation\.strip"):
            read_manipulation({**form, "strip": True}, "b.manipulation")

    def test_input_and_output_bounds(self):
        self.assertEqual(read_original_number("+55(11)2204-0303", "a"), "+55(11)2204-0303")
        self.assertEqual(read_egress_number("+" + "1" * 20, "b"), "+" + "1" * 20)
        for value in ("", "+", "1" * 21, "+1+1", "１１", "1\n", "11;transport=udp", "(1)"):
            with self.subTest(value=value), self.assertRaises(NumberPolicyError):
                read_egress_number(value, "a")

    def test_regex_preservation_and_native_literal(self):
        expression = r"/^\+55([0-9]{10})$/$1/"
        parsed = read_substitution(expression, "a.manipulation.expression")
        self.assertEqual(parsed.expression, expression)
        self.assertEqual(parsed.native_literal(), r"'/^\+55([0-9]{10})$/\1/'")

    def test_invalid_regex_and_injection(self):
        for pattern in (
            "(1)$", "^1", "^()$", "^1|2$", "^(1|)$", "^(1$", "^[9-1]$", "^[0-9]{9,8}$",
            "^[0-9]{41}$", "^[0-9]{1,}$", "^(1)*$", "^1**$", "^" + "(1)" * 10 + "$",
            r"^\d$", r"^(1)\1$", "^(?:1)$", "^1/2$", "^1'2$", "^1\n2$", '^1"2$', "^１$",
        ):
            with self.subTest(pattern=pattern), self.assertRaises(NumberPolicyError):
                read_pattern(pattern, "a.filter.pattern")
        for expression in ("/^1$/$1/", "/^(1)$/$0/", "/^(1)$/$2/", "/^1$/2/g", "/^1$//", "/^1$/+/",
                           r"/^1$/\1/", "/^1$/123;transport=udp/", "/^1$/2\r\n/"):
            with self.subTest(expression=expression), self.assertRaises(NumberPolicyError):
                read_substitution(expression, "a.manipulation.expression")


@dataclass(frozen=True)
class Probe:
    number: str
    expression: str
    expected: str
    use_caller: bool = False


PROBES = (
    Probe("22040303", r"/^([0-9]{8})$/11$1/", "1122040303"),
    Probe("922040303", r"/^([0-9]{9})$/11$1/", "11922040303"),
    Probe("+551122040303", r"/^\+55([0-9]{10})$/$1/", "1122040303"),
    Probe("+5511922040303", r"/^\+55([0-9]{11})$/$1/", "11922040303"),
    Probe("1122040303", r"/^([0-9]{10})$/+55$1/", "+551122040303"),
    Probe("1038555522040303", r"/^10385555([0-9]{8})$/$1/", "22040303"),
    Probe("1122040303", r"/^11([0-9]{8})$/21$1/", "2122040303"),
    Probe("22040303", r"/^([0-9]{8})$/$197/", "2204030397"),
    Probe("+55(11)2204-0303", r"/^\+55\(([0-9]{2})\)([0-9]{4})-([0-9]{4})$/$1$2$3/", "1122040303", True),
    Probe("704", r"/^(70|71)?([0-9])$/$2$1/", "470"),
    Probe("4", r"/^(70|71)?([0-9])$/$2$1/", "4"),
    Probe("4", r"/^(70|71)?([0-9])$/$1/", "invalid"),
    Probe("1234", r"/^([0-9]+)([0-9]{1,3})$/$2$1/", "4123"),
    Probe("22040303", r"/^([0-9]{10})$/11$1/", "no-match:22040303"),
    Probe("1" * 20, r"/^([0-9]{20})$/9$1/", "invalid"),
)


def render_config(module_path, port):
    lines = [
        "stderror_enabled=yes",
        f"socket=udp:127.0.0.1:{port}",
        f'mpath="{module_path}/"',
        'loadmodule "proto_udp.so"',
        'loadmodule "sl.so"',
        'loadmodule "textops.so"',
        'route {',
        '    $var(saved_uri) = $ru;',
        '    $var(outcome) = "unhandled";',
    ]
    for index, probe in enumerate(PROBES):
        rule = read_substitution(probe.expression, "probe")
        guard = f"'{rule.pattern}'"
        source = "$fU" if probe.use_caller else "$rU"
        filter_value = "7000" if probe.use_caller else probe.number
        filter_rule = read_filter({"kind": "exact", "value": filter_value, "source": "original"}, "probe")
        lines.extend([
            f'    if ($ci == "posix-v2-{index}" && $rU =~ \'{filter_rule.equivalent_pattern()}\') {{',
            f'        $var(number) = {source};',
            '        $var(outcome) = "no-match:" + $var(number);',
            f'        if ($var(number) =~ {guard}) {{',
            '            $ru = "sip:" + $var(number) + "@127.0.0.1";',
            f'            if (subst_user({rule.native_literal()})) {{',
            '                if ($rU =~ "^[+]?[0-9]{1,20}$") {',
            '                    $var(outcome) = $rU;',
            '                } else {',
            '                    $var(outcome) = "invalid";',
            '                }',
            '            } else {',
            '                $var(outcome) = "engine-error";',
            '            }',
            '            $ru = $var(saved_uri);',
            '        }',
            '    }',
        ])
    lines += ['    $var(reason) = $var(outcome) + " | " + $ru;', '    sl_send_reply(200, $var(reason));', '}']
    return "\n".join(lines) + "\n"


def send_probe(client, port, index):
    probe = PROBES[index]
    ruri = f"sip:{'7000' if probe.use_caller else probe.number}@127.0.0.1:{port};user=phone"
    caller = probe.number if probe.use_caller else "9900"
    request = "\r\n".join([
        f"OPTIONS {ruri} SIP/2.0", f"Via: SIP/2.0/UDP 127.0.0.1:{client.getsockname()[1]};branch=z9hG4bK-v2-{index}",
        "Max-Forwards: 70", f"From: <sip:{caller}@127.0.0.1>;tag=v2-sender", f"To: <{ruri}>",
        f"Call-ID: posix-v2-{index}", "CSeq: 1 OPTIONS", "Content-Length: 0", "", "",
    ]).encode("ascii")
    client.sendto(request, ("127.0.0.1", port))
    response = client.recv(8192).split(b"\r\n", 1)[0].decode("ascii")
    expected = f"SIP/2.0 200 {probe.expected} | {ruri}"
    if response != expected:
        raise AssertionError(f"probe {index}: {response!r} != {expected!r}")


def verify_administrative_reference(sed):
    """Check a Debian POSIX tool as a candidate for simulator equivalence."""
    for index, probe in enumerate(PROBES):
        substitution = read_substitution(probe.expression, "probe")
        rule = "s" + substitution.native_literal()[1:-1] + "p"
        output = subprocess.check_output(
            [sed, "-En", "-e", rule], input=(probe.number + "\n").encode("ascii"),
            env={**os.environ, "LC_ALL": "C"},
        )
        if not output:
            actual = f"no-match:{probe.number}"
        else:
            if output.count(b"\n") != 1 or not output.endswith(b"\n"):
                raise AssertionError(f"probe {index}: unexpected administrative output")
            candidate = output[:-1].decode("ascii")
            try:
                actual = read_egress_number(candidate, "probe")
            except NumberPolicyError:
                actual = "invalid"
        if actual != probe.expected:
            raise AssertionError(f"probe {index}: administrative result {actual!r} != {probe.expected!r}")
    print(f"Debian sed -E: {len(PROBES)} POSIX fixture results match the engine")


def verify_engine(opensips, module_path):
    version = subprocess.run([opensips, "-V"], capture_output=True, text=True, check=True).stdout
    if not version.startswith("version: opensips 3.6.10 "):
        raise RuntimeError("OpenSIPS 3.6.10 is required")
    if Path("/proc/self/ns/net").stat().st_ino == Path("/proc/1/ns/net").stat().st_ino:
        raise RuntimeError("run the SIP probes in a separate network namespace")
    links = subprocess.check_output(["ip", "-o", "link", "show"], text=True).splitlines()
    if len(links) != 1 or ": lo:" not in links[0] or subprocess.check_output(["ip", "route", "show", "default"]):
        raise RuntimeError("the network namespace must contain only loopback and no default route")
    with tempfile.TemporaryDirectory(prefix="luminor-routing-v2-") as temp:
        folder = Path(temp)
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        config = folder / "opensips.cfg"
        script = render_config(module_path, port)
        config.write_text(script, encoding="ascii")
        subprocess.run([opensips, "-C", "-f", str(config)], capture_output=False, check=True)
        invalid = folder / "invalid.cfg"
        invalid.write_text(
            script.replace("route {", "route {\n    subst_user('/^([0-9]$/\\1/');", 1),
            encoding="ascii",
        )
        with subprocess.Popen([opensips, "-F", "-n", "1", "-f", str(invalid)],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                              start_new_session=True) as invalid_engine:
            try:
                diagnostics, _ = invalid_engine.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                os.killpg(invalid_engine.pid, 9)
                invalid_engine.communicate()
                raise AssertionError("OpenSIPS started with an invalid static substitution") from None
        if not invalid_engine.returncode or "bad subst. re" not in diagnostics:
            raise AssertionError("invalid static substitution was not rejected by the fixup\n" + diagnostics)
        log_path = folder / "engine.log"
        with log_path.open("w", encoding="utf-8") as log:
            engine = subprocess.Popen([opensips, "-F", "-n", "1", "-f", str(config)],
                                      stdout=log, stderr=log, start_new_session=True)
            try:
                with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as client:
                    client.bind(("127.0.0.1", 0))
                    client.settimeout(0.2)
                    for _ in range(20):
                        try:
                            send_probe(client, port, 0)
                        except TimeoutError:
                            if engine.poll() is not None:
                                raise RuntimeError("OpenSIPS exited during startup")
                            time.sleep(0.1)
                        else:
                            break
                    else:
                        raise RuntimeError("OpenSIPS did not answer on loopback")
                    client.settimeout(2)
                    for index in (*range(1, len(PROBES)), 0, 2, 0):
                        send_probe(client, port, index)
            except (AssertionError, RuntimeError, OSError):
                print(log_path.read_text(encoding="utf-8", errors="replace"), file=sys.stderr)
                raise
            finally:
                engine.terminate()
                try:
                    engine.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    os.killpg(engine.pid, 9)
                    engine.wait(timeout=5)
    print(f"OpenSIPS 3.6.10: parser, negative fixup, {len(PROBES)} SIP probes and repeat controls passed")


def main():
    from unittest import TextTestRunner, defaultTestLoader

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--opensips", default="/usr/sbin/opensips")
    parser.add_argument("--modules", type=Path, default=Path("/usr/lib/x86_64-linux-gnu/opensips/modules"))
    parser.add_argument("--contract-only", action="store_true")
    parser.add_argument("--compare-sed", help="check the Debian administrative reference after SIP probes")
    args = parser.parse_args()
    result = TextTestRunner(verbosity=2).run(defaultTestLoader.loadTestsFromTestCase(ContractTests))
    if not result.wasSuccessful():
        return 1
    if not args.contract_only:
        verify_engine(args.opensips, args.modules)
        if args.compare_sed:
            verify_administrative_reference(args.compare_sed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
