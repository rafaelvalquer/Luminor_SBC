#!/usr/bin/env python3
"""Exercise static POSIX number rules in a disposable OpenSIPS 3.6.10 process."""

import argparse
from dataclasses import dataclass
import os
from pathlib import Path
from secrets import token_hex
import socket
import subprocess
import sys
import tempfile
import time
from unittest import TestCase


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engines" / "opensips"))

from routing_numbers_v2 import (  # noqa: E402
    MAX_DIGITS, NumberFilter, NumberManipulation, NumberPolicyError, read_egress_number, read_filter, read_manipulation,
    read_original_number, read_pattern, read_substitution,
)
from render_routing_numbers_v2 import (  # noqa: E402
    CALLER_ID_MAX_DIGITS, render_number_filter, render_number_input_guard, render_number_manipulation,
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


def _filter(kind="any", source="original", **fields):
    return read_filter({"kind": kind, "source": source, **fields}, "probe.filter")


def _operation(kind="keep", source="original", **fields):
    return read_manipulation({"kind": kind, "source": source, **fields}, "probe.manipulation")


@dataclass(frozen=True)
class InviteProbe:
    caller: str = "9900"
    called: str = "22040303"
    expected_a: str = "9900"
    expected_b: str = "22040303"
    a_filter: NumberFilter = _filter()
    b_filter: NumberFilter = _filter()
    a_operation: NumberManipulation = _operation()
    b_operation: NumberManipulation = _operation()
    normalize_b: NumberManipulation | None = None
    response: int = 486


def _regular_probe(probe):
    operation = _operation("regex", expression=probe.expression)
    result = probe.expected.removeprefix("no-match:")
    if probe.use_caller:
        return InviteProbe(caller=probe.number, called="7000", expected_a=result, expected_b="7000", a_operation=operation)
    return InviteProbe(called=probe.number, expected_b=result, b_operation=operation,
                       response=484 if result == "invalid" else 486)


INVITES = (
    *(_regular_probe(probe) for probe in PROBES),
    InviteProbe(expected_b="1122040303", b_filter=_filter("length", minimum=8, maximum=8),
                b_operation=_operation("affix", strip=0, prepend="11", append="")),
    InviteProbe(called="0022040303", expected_b="112204030397", b_filter=_filter("prefix", value="0022"),
                b_operation=_operation("affix", strip=2, prepend="11", append="97")),
    InviteProbe(called="00", expected_b="11", b_filter=_filter("length", minimum=1, maximum=3),
                b_operation=_operation("affix", strip=2, prepend="11", append="")),
    InviteProbe(called="00", response=484, b_operation=_operation("affix", strip=2, prepend="", append="")),
    InviteProbe(called="+0022", response=484, b_operation=_operation("affix", strip=2, prepend="11", append="")),
    InviteProbe(called="22", response=484, b_operation=_operation("affix", strip=3, prepend="11", append="")),
    InviteProbe(called="1122040303", expected_b="2122040303", b_filter=_filter("exact", value="1122040303"),
                b_operation=_operation("replace_prefix", prefix="11", value="21")),
    InviteProbe(called="1122040303", expected_b="1122040303", b_operation=_operation("replace_prefix", prefix="21", value="33")),
    InviteProbe(called="11", expected_b="21", b_operation=_operation("replace_prefix", prefix="11", value="21")),
    InviteProbe(called="11", response=484, b_operation=_operation("replace_prefix", prefix="11", value="")),
    InviteProbe(called="00", expected_b="0", b_operation=_operation("replace", value="0")),
    InviteProbe(called="0", expected_b="0", b_filter=_filter("exact", value="00"), response=404),
    InviteProbe(called="1", b_filter=_filter("prefix", value="1234"), response=404),
    InviteProbe(caller="1122040303", a_filter=_filter("regex", pattern=r"^\+55[0-9]{10}$"), response=404),
    InviteProbe(caller="+551122040303", expected_a="1122040303", expected_b="1122040303",
                a_filter=_filter("regex", pattern=r"^\+55[0-9]{10}$"),
                a_operation=_operation("regex", expression=r"/^\+55([0-9]{10})$/$1/"),
                b_operation=_operation("regex", expression=r"/^([0-9]{8})$/11$1/")),
    InviteProbe(called="(11)2204-0303", expected_b="1122040303",
                b_filter=_filter("length", source="original", minimum=13, maximum=13),
                normalize_b=_operation("regex", expression=r"/^\(([0-9]{2})\)([0-9]{4})-([0-9]{4})$/$1$2$3/"),
                b_operation=_operation("keep", source="normalized")),
    InviteProbe(called="(11)2204-0303", expected_b="211122040303",
                b_filter=_filter("prefix", source="normalized", value="11"),
                normalize_b=_operation("regex", expression=r"/^\(([0-9]{2})\)([0-9]{4})-([0-9]{4})$/$1$2$3/"),
                b_operation=_operation("affix", source="normalized", strip=0, prepend="21", append="")),
    InviteProbe(called="(11)2204-0303", response=404,
                b_filter=_filter("prefix", source="original", value="11"),
                normalize_b=_operation("regex", expression=r"/^\(([0-9]{2})\)([0-9]{4})-([0-9]{4})$/$1$2$3/"),
                b_operation=_operation("keep", source="normalized")),
    InviteProbe(called="(11)2204-0303", response=404, b_filter=_filter(source="normalized")),
    InviteProbe(called="(11)2204-0303", response=404, b_filter=_filter("exact", source="normalized", value="0")),
    InviteProbe(called="(11)2204-0303", response=484, b_operation=_operation("replace", source="normalized", value="5")),
    InviteProbe(called="0", expected_b="0", b_filter=_filter("exact", source="normalized", value="0"),
                b_operation=_operation(source="normalized")),
    InviteProbe(called="2204%30", response=484, b_operation=_operation("replace", value="1234")),
    InviteProbe(called="1" * 21, response=484, b_operation=_operation("replace", value="1234")),
    InviteProbe(called="1" + "." * 40, response=484, b_operation=_operation("replace", value="1234")),
    InviteProbe(caller="1" * 16, response=484),
)


def render_config(module_path, port, egress_port):
    lines = [
        "stderror_enabled=yes",
        f"socket=udp:127.0.0.1:{port}",
        f'mpath="{module_path}/"',
        'loadmodule "proto_udp.so"',
        'loadmodule "signaling.so"',
        'loadmodule "sl.so"',
        'loadmodule "tm.so"',
        'loadmodule "b2b_entities.so"',
        'loadmodule "b2b_logic.so"',
        'loadmodule "textops.so"',
        'modparam("b2b_entities", "db_mode", 0)',
        'modparam("b2b_logic", "db_mode", 0)',
        'modparam("b2b_logic", "b2bl_from_spec_param", "$var(egress_from)")',
        'route {',
        '    if ($rm == "ACK") { t_newtran(); exit; }',
        '    if ($rm != "INVITE") { sl_send_reply(405, "Method Not Allowed"); exit; }',
        '    $var(ingress_uri) = $ru;',
        '    $var(original_a) = $fU;',
        '    $var(original_b) = $rU;',
    ]
    a_check = render_number_input_guard("original_a", original=True)
    b_check = render_number_input_guard("original_b", original=True)
    lines.append(f'    if (!{a_check} || !{b_check}) {{ sl_send_reply(484, "Invalid Number"); exit; }}')
    for axis in ("a", "b"):
        canonical = render_number_input_guard(f"original_{axis}", original=False)
        lines += [f"    $var(normalized_{axis}) = NULL;",
                  f"    if ({canonical}) {{ $var(normalized_{axis}) = $var(original_{axis}); }}"]
    for index, probe in enumerate(INVITES):
        lines.append(f'    if ($ci == "posix-v2-{index}") {{')
        if probe.normalize_b:
            lines.extend(f"        {line}" for line in render_number_manipulation(
                probe.normalize_b, "original_b", "normalized_b",
            ))
            check = render_number_input_guard("normalized_b", original=False)
            lines.append(f'        if (!{check}) {{ sl_send_reply(484, "Invalid Normalized Number"); exit; }}')
        a_filter = render_number_filter(probe.a_filter, f"{probe.a_filter.source}_a")
        b_filter = render_number_filter(probe.b_filter, f"{probe.b_filter.source}_b")
        lines.append(f'        if (!({a_filter}) || !({b_filter})) {{ sl_send_reply(404, "No Filter"); exit; }}')
        for axis, limit in (("a", CALLER_ID_MAX_DIGITS), ("b", MAX_DIGITS)):
            operation = getattr(probe, f"{axis}_operation")
            lines.extend(f"        {line}" for line in render_number_manipulation(
                operation, f"{operation.source}_{axis}", f"egress_{axis}", max_digits=limit,
            ))
        lines += [
            '        if ($ru != $var(ingress_uri) || $fU != $var(original_a) || $rU != $var(original_b)) {',
            '            sl_send_reply(500, "Ingress Identity Changed"); exit;',
            '        }',
            '        if ($var(egress_a) == NULL || $var(egress_b) == NULL) { sl_send_reply(484, "Invalid Egress"); exit; }',
            f'        $ru = "sip:" + $var(egress_b) + "@127.0.0.1:{egress_port}";',
            '        $var(egress_from) = "<sip:" + $var(egress_a) + "@127.0.0.1>";',
            '        if (!b2b_init_request("top hiding")) { sl_send_reply(503, "Setup Unavailable"); }',
            '        exit;',
            '    }',
        ]
    lines += ['    sl_send_reply(404, "Unknown Probe");', '}']
    return "\n".join(lines) + "\n"


def _message(first_line, headers):
    return "\r\n".join((first_line, *(f"{key}: {value}" for key, value in headers.items()),
                       "Content-Length: 0", "", "")).encode("ascii")


def _read_message(packet):
    first_line, *head = packet.split(b"\r\n\r\n", 1)[0].decode("ascii").split("\r\n")
    headers = {key.lower(): value.strip() for key, value in (line.split(":", 1) for line in head)}
    return first_line, headers


def send_probe(client, destination, port, index):
    probe = INVITES[index]
    ruri = f"sip:{probe.called}@127.0.0.1:{port};user=phone"
    src_port = client.getsockname()[1]
    nonce = token_hex(6)
    request_headers = {
        "Via": f"SIP/2.0/UDP 127.0.0.1:{src_port};branch=z9hG4bK-v2-{nonce}",
        "Max-Forwards": "70", "From": f"<sip:{probe.caller}@127.0.0.1>;tag={nonce}", "To": f"<{ruri}>",
        "Call-ID": f"posix-v2-{index}", "CSeq": "1 INVITE", "Contact": f"<sip:{probe.caller}@127.0.0.1:{src_port}>",
    }
    engine = ("127.0.0.1", port)
    client.sendto(_message(f"INVITE {ruri} SIP/2.0", request_headers), engine)
    if probe.response == 486:
        packet, sender = destination.recvfrom(8192)
        first_line, headers = _read_message(packet)
        expected_uri = f"sip:{probe.expected_b}@127.0.0.1:{destination.getsockname()[1]}"
        if first_line != f"INVITE {expected_uri} SIP/2.0" or f"<sip:{probe.expected_a}@127.0.0.1>" not in headers["from"]:
            raise AssertionError(f"probe {index}: unexpected egress {first_line!r}, From {headers['from']!r}")
        if headers["call-id"] == request_headers["Call-ID"] or f"tag={nonce}" in headers["from"]:
            raise AssertionError(f"probe {index}: B2BUA reused the ingress Call-ID or From tag")
        reply_headers = {key: headers[key] for key in ("via", "from", "to", "call-id", "cseq")}
        reply_headers["to"] += f";tag=lab-v2-{nonce}"
        destination.sendto(_message("SIP/2.0 486 Busy Here", reply_headers), sender)
        ack, ack_headers = _read_message(destination.recv(8192))
        if ack != f"ACK {expected_uri} SIP/2.0" or ack_headers["call-id"] != headers["call-id"]:
            raise AssertionError(f"probe {index}: unexpected egress ACK {ack!r}")
    response, headers = _read_message(client.recv(8192))
    while response.startswith("SIP/2.0 100 "):
        response, headers = _read_message(client.recv(8192))
    if not response.startswith(f"SIP/2.0 {probe.response} ") or headers["from"] != request_headers["From"]:
        raise AssertionError(f"probe {index}: unexpected ingress {response!r}, From {headers['from']!r}")
    if headers["call-id"] != request_headers["Call-ID"]:
        raise AssertionError(f"probe {index}: B2BUA changed the ingress Call-ID")
    ack_headers = {**request_headers, "To": headers["to"], "CSeq": "1 ACK"}
    client.sendto(_message(f"ACK {ruri} SIP/2.0", ack_headers), engine)
    if probe.response != 486:
        destination.setblocking(False)
        try:
            if destination.recv(8192):
                raise AssertionError(f"probe {index}: rejected INVITE created an egress leg")
        except BlockingIOError:
            pass
        finally:
            destination.settimeout(2)


def verify_invite_simulation():
    from simulate_routing_numbers_v2 import NumberRepresentations, manipulate_number, match_filters

    def representations(original):
        try:
            normalized = read_egress_number(original, "number")
        except NumberPolicyError:
            normalized = None
        return NumberRepresentations(original, normalized)

    for index, probe in enumerate(INVITES):
        status = 486
        try:
            a, b = representations(probe.caller), representations(probe.called)
            if probe.normalize_b:
                b = NumberRepresentations(b.original, manipulate_number(probe.normalize_b, b, "b"))
            if not all(match_filters([(probe.a_filter, a), (probe.b_filter, b)])):
                status = 404
            else:
                output_a = manipulate_number(probe.a_operation, a, "a", max_digits=CALLER_ID_MAX_DIGITS)
                output_b = manipulate_number(probe.b_operation, b, "b")
                if (output_a, output_b) != (probe.expected_a, probe.expected_b):
                    raise AssertionError(f"probe {index}: administrative A/B differ from the SIP fixture")
        except NumberPolicyError:
            status = 484
        if status != probe.response:
            raise AssertionError(f"probe {index}: administrative result {status} != SIP result {probe.response}")
    print(f"V2 simulator and OpenSIPS: {len(INVITES)} matching INVITE outcomes")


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
    with (tempfile.TemporaryDirectory(prefix="luminor-routing-v2-") as temp,
          socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as destination):
        folder = Path(temp)
        destination.bind(("127.0.0.1", 0))
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as reserve:
            reserve.bind(("127.0.0.1", 0))
            port = reserve.getsockname()[1]
        config = folder / "opensips.cfg"
        script = render_config(module_path, port, destination.getsockname()[1])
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
                    destination.settimeout(0.2)
                    for _ in range(20):
                        try:
                            send_probe(client, destination, port, 0)
                        except TimeoutError:
                            if engine.poll() is not None:
                                raise RuntimeError("OpenSIPS exited during startup")
                            time.sleep(0.1)
                        else:
                            break
                    else:
                        raise RuntimeError("OpenSIPS did not answer on loopback")
                    client.settimeout(2)
                    destination.settimeout(2)
                    for index in (*range(1, len(INVITES)), 0, 2, 0):
                        send_probe(client, destination, port, index)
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
    print(f"OpenSIPS 3.6.10: parser, negative fixup, {len(INVITES)} INVITE probes and repeat controls passed")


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
        verify_invite_simulation()
        verify_engine(args.opensips, args.modules)
        if args.compare_sed:
            verify_administrative_reference(args.compare_sed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
