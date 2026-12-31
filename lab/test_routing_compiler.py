"""Verify a published routing artifact and the local compiler contract."""

from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


OPEN_SIPS = Path(__file__).resolve().parents[1] / "engines/opensips"
COMPILER = OPEN_SIPS / "compile-trunks.py"
EXAMPLE = OPEN_SIPS / "templates/p1-trunks.example.json"
PUBLISHED_SHA256 = "6cadd6ed64ed7403bd17be4c3d869a188c2df0ca19332fa9e021ba4a8e909870"
LEGACY_SECURE_FAILOVER_SHA256 = "2d76f7e956a9c09725e4a58e37b4e7a05bc6b50a2b2e3fcd1fb6f589fff78f5d"


def legacy_secure_failover_profile():
    profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
    for trunk in profile["trunks"]:
        trunk.update(transport="tls", port=5061)
    profile["trunks"][0].update(
        caller_id={"allowed": ["551132451234", "+551132451234"], "replacement": "+551132451234"},
        digest={"username": "pbx", "realm": "lab.invalid", "secret_env": "LUMINOR_SIP_PBX"},
    )
    profile["tls"] = {
        "certificate": "/etc/luminor/sbc/lab.pem",
        "private_key": "/etc/luminor/sbc/lab-key.pem",
        "ingress_ca": "/etc/luminor/sbc/ingress-ca.pem",
        "egress_ca": "/etc/luminor/sbc/egress-ca.pem",
    }
    profile["route_groups"] = {"operators": {
        "strategy": "least_cost", "currency": "BRL", "max_caps": 5, "max_sessions": 10,
        "members": [
            {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10},
            {"trunk": "operator_b", "priority": 2, "cost_micros_per_minute": 20},
        ],
        "failover": {"retries": 1, "responses": [503]},
    }}
    profile["ingress_number_normalization"] = {"pbx": {"remove_characters": "-.()", "e164": {"country": "BR"}}}
    profile["media_profiles"] = {"secure": {"caller": "sdes", "callee": "sdes", "allowed_codecs": ["PCMA"]}}
    profile["routes"] = [{"inbound": "pbx", "prefix": "55", "route_group": "operators", "media_profile": "secure"}]
    profile["header_rules"] = [{
        "name": "lab-invite", "priority": 10, "method": "INVITE", "inbound": "pbx",
        "prefix": "11", "operation": "add", "enabled": True, "direction": "outbound",
        "message": "request", "header": "X-Lab-Invite", "value": "verified",
    }]
    return profile


class RoutingCompilerTest(unittest.TestCase):
    @unittest.skipUnless(sys.platform.startswith("linux"), "requires the Debian Alpha installer")
    def test_alpha_update_smoke_profile_matches_agent_observability(self):
        root = OPEN_SIPS.parents[1]
        installer = (root / "lab/install-alpha-console.sh").read_text(encoding="utf-8")
        start = installer.index("\nng_identity_smoke() (\n") + 1
        end = installer.index("\n)\n", start) + len("\n)\n")
        smoke = installer[start:end]
        smoke = smoke.replace("/etc/luminor/sbc/observability-compiler.env", '"$fixture_env"')
        script = smoke + r'''
set -eu
source=$1
fixture_env=$2/agent.env
compiler=$3
launcher=check_artifact
registrant=0
ng_identity_runtime=1
curl() {
    while [[ $1 != --data-binary ]]; do shift; done
    [[ ${compile_failure:-0} == 0 ]] || return 22
    local options=(--ng-context-identity)
    if grep -q '^LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=.' "$fixture_env"; then
        options+=(--negotiated-v5 --w2-standard-affinity --media-observations)
    fi
    python3 -B "$compiler" "${2#@}" "${options[@]}" --out "$fixture_env.mock.cfg" || return 22
    cat -- "$fixture_env.mock.cfg"
    rm -- "$fixture_env.mock.cfg"
}
check_artifact() {
    [[ $1 == --check-ng-identity-artifact && ${launcher_failure:-0} == 0 ]] &&
        grep -Fxq '# luminor-requires: b2b-ng-context-identity-v1' "$2"
}
: >"$fixture_env"
ng_identity_smoke
printf '%s\n' 'LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=/var/lib/luminor-observability/rtcp-window/events.log' >"$fixture_env"
ng_identity_smoke
if compile_failure=1 ng_identity_smoke; then exit 1; fi
if launcher_failure=1 ng_identity_smoke; then exit 1; fi
'''
        with TemporaryDirectory() as folder:
            workspace = Path(folder)
            (workspace / "fixtures").mkdir()
            (workspace / "fixtures/p1-trunks.example.json").write_bytes(EXAMPLE.read_bytes())
            runtime = {
                "LUMINOR_OBSERVABILITY_NODE": "alpha-smoke",
                "LUMINOR_OBSERVABILITY_GENERATION": "a" * 32,
                "LUMINOR_OBSERVABILITY_CDR_SOCKET": "/run/luminor-sbc-evi/events.sock",
                "LUMINOR_OBSERVABILITY_CDR_JOURNAL": "/var/lib/luminor-observability/cdr/events.log",
                "LUMINOR_OBSERVABILITY_ROUTING_JOURNAL": "/var/lib/luminor-observability/routing/events.log",
            }
            subprocess.run(["bash", "-c", script, "alpha-smoke", workspace, workspace, COMPILER],
                           env=os.environ | runtime, check=True, cwd=workspace)

    def test_w2_standard_draft_selects_secure_profiles_before_relay_engagement(self):
        profile = legacy_secure_failover_profile()
        profile["media_profiles"].update(
            mixed={"caller": "sdes", "callee": "rtp", "allowed_codecs": ["PCMA"]},
            transcode={"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMU"],
                       "transcode_to": "G729", "telephone_event": False},
        )
        profile["routes"] += [
            {"inbound": "pbx", "number": "7001", "outbound": "operator_a", "media_profile": "transcode"},
            {"inbound": "pbx", "number": "7002", "outbound": "operator_b", "media_profile": "mixed"},
        ]
        with TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            output = Path(directory) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            options = [sys.executable, COMPILER, source, "--w2-standard-affinity"]
            command = options + ["--out", output]
            missing = subprocess.run(command, capture_output=True, text=True)
            self.assertNotEqual(missing.returncode, 0)
            self.assertIn("requires negotiated-v5, B2B NG identity", missing.stderr)
            self.assertFalse(output.exists())
            prerequisites = ["--ng-context-identity", "--negotiated-v5"]
            command += prerequisites
            subprocess.run(command, check=True)
            compiled = output.read_text(encoding="utf-8")
            self.assertIn("# luminor-requires: w2-standard-affinity-v1", compiled)
            self.assertIn('modparam("rtpengine", "rtpengine_sock", "udp:127.0.0.1:2223")', compiled)
            self.assertIn('modparam("rtpengine", "rtpengine_sock", "43 == udp:127.0.0.1:2224")', compiled)
            selector = ('$var(media_profile) == "mixed" || $var(media_profile) == "secure")'
                        ' { $b2b_logic.ctx(media_relay_mode) = "standard"; }')
            select_at = compiled.index(selector)
            self.assertLess(select_at, compiled.index("!rtp_relay_select_b2b_standard()", select_at))
            self.assertEqual(compiled.count("rtp_relay_select_b2b_standard()"), 1)
            self.assertIn('        rtp_relay_engage("rtpengine");', compiled)
            decision = json.loads(subprocess.check_output(
                options + prerequisites + ["--simulate", "pbx", "7002"]))
            self.assertEqual(decision["artifact_sha256"], sha256(compiled.encode("utf-8")).hexdigest())
            traced = Path(directory) / "routing.cfg"
            subprocess.run(options + prerequisites + [
                "--out", traced, "--cdr-socket", "/run/luminor-sbc-evi/events.sock",
                "--cdr-node", "fixture", "--cdr-generation", "0" * 32,
                "--cdr-journal", "/var/lib/fixture/cdr/events.log",
                "--routing-trace", "--routing-trace-journal", "/var/lib/fixture/routing/events.log",
            ], check=True)
            routing = traced.read_text(encoding="utf-8")
            self.assertIn("# luminor-requires: routing-relay-affinity-v1", routing)
            self.assertEqual(routing.count('r4|$avp(trace_attempt_row)|$b2b_logic.ctx(media_relay_mode)'), 1)
            self.assertIn('pv_printf($avp(trace_attempt_row), "r1|', routing)
            self.assertIn('$avp(trace_attempt_row) := $var(trace_affinity_row);', routing)

            if sys.platform.startswith("linux"):
                launcher = OPEN_SIPS.parents[1] / "installer/opensips-runtime.sh"
                script = r'''set -eu
source <(sed -n '/^standard_affinity_artifact() {$/,/^}$/p' "$1")
config=$2
standard_affinity=$3
standard_affinity_artifact
'''
                gate = ["bash", "-c", script, "standard-affinity", launcher, output]
                subprocess.run(gate + ["1"], check=True)
                self.assertNotEqual(subprocess.run(gate + ["0"]).returncode, 0)
                output.write_text(compiled.replace("127.0.0.1:2224", "127.0.0.1:2223"),
                                  encoding="utf-8")
                self.assertNotEqual(subprocess.run(gate + ["1"]).returncode, 0)
                output.write_text(compiled + "# luminor-requires: w2-standard-affinity-v1\n",
                                  encoding="utf-8")
                self.assertNotEqual(subprocess.run(gate + ["1"]).returncode, 0)
                output.write_text(compiled.replace("!rtp_relay_select_b2b_standard()", "false"),
                                  encoding="utf-8")
                self.assertNotEqual(subprocess.run(gate + ["1"]).returncode, 0)
                output.unlink()
                subprocess.run([sys.executable, COMPILER, EXAMPLE, "--out", output], check=True)
                subprocess.run(gate + ["0"], check=True)
                self.assertNotEqual(subprocess.run(gate + ["1"]).returncode, 0)
            output.unlink()
            for change in ({"sip_info_to_rtp": True}, {"allowed_codecs": ["PCMA"], "dtmf_info_leg": "caller"}):
                with self.subTest(change=change):
                    candidate = deepcopy(profile)
                    candidate["media_profiles"]["secure"].update(change)
                    source.write_text(json.dumps(candidate), encoding="utf-8")
                    rejected = subprocess.run(command, capture_output=True, text=True)
                    self.assertNotEqual(rejected.returncode, 0)
                    self.assertIn("Standard media requires an explicit codec list", rejected.stderr)
                    self.assertFalse(output.exists())

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires the Debian signaling launcher")
    def test_named_ladder_context_keeps_binds_and_aliases_separate(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["sip_listeners"] = {
            "access": {"bind": profile["listener"], "transport": "udp", "port": 5062,
                       "advertised_ip": "198.51.100.20", "advertised_port": 6062},
            "carrier": {"bind": "192.168.56.21", "transport": "udp", "port": 5072},
        }
        for trunk in profile["trunks"]:
            trunk["listener"] = "access" if trunk["direction"] == "inbound" else "carrier"
        launcher = OPEN_SIPS.parents[1] / "installer/opensips-runtime.sh"
        with TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            output = Path(directory) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run([sys.executable, COMPILER, source, "--out", output, "--cdr-socket", "/tmp/cdr.sock",
                            "--cdr-node", "fixture", "--cdr-generation", "0" * 32,
                            "--sip-ladder-trunk", "pbx"], check=True)
            self.assertIn("# luminor-requires: ladder-bind-context-b2", output.read_text())
            script = r'''set -eu
source <(sed -n '/^ladder_v2_context() {$/,/^}$/p' "$1")
source <(sed -n '/^ladder_correlation=/p' "$1")
config=$2
ladder_v2_context "$ladder_correlation"
'''
            command = ["bash", "-c", script, "named-ladder", launcher, output]
            self.assertEqual(subprocess.check_output(command, text=True).strip(),
                             "b2:u192.168.56.20/5062,u198.51.100.20/6062,u192.168.56.21/5072")
            output.write_text(output.read_text().replace("198.51.100.20:6062", "198.51.100.20:06062"))
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)

    def test_approved_fqdn_compiles_and_simulates_as_the_pinned_ipv4(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        with TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            output = Path(directory) / "direct.cfg"
            command = [sys.executable, COMPILER, source]
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run(command + ["--out", output], check=True)
            direct = output.read_bytes()
            decision = json.loads(subprocess.check_output(command + ["--simulate", "pbx", "7000"]))
            self.assertEqual(decision.pop("profile_sha256"), sha256(source.read_bytes()).hexdigest())

            profile["resolved_endpoints"] = {}
            for trunk in profile["trunks"]:
                hostname = trunk["id"].replace("_", "-") + ".invalid"
                profile["resolved_endpoints"][hostname] = trunk["address"]
                trunk["address"] = hostname
            source.write_text(json.dumps(profile), encoding="utf-8")
            output = Path(directory) / "resolved.cfg"
            subprocess.run(command + ["--out", output], check=True)
            self.assertEqual(output.read_bytes(), direct)
            pinned = json.loads(subprocess.check_output(command + ["--simulate", "pbx", "7000"]))
            self.assertEqual(pinned.pop("profile_sha256"), sha256(source.read_bytes()).hexdigest())
            self.assertEqual(pinned, decision)

    def test_fqdn_requires_a_canonical_approved_nonoverlapping_ipv4(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        ip = profile["trunks"][0]["address"]
        profile["trunks"][0]["address"] = "pbx.invalid"
        cases = [
            ({}, "FQDN requires an approved IPv4 address"),
            ({"PBX.invalid": ip}, "lowercase DNS names"),
            ({"pbx.invalid.": ip}, "lowercase DNS names"),
            ({"1.2.3.4": ip}, "lowercase DNS names"),
            ({"pbx.invalid": "8.8.8.8"}, "outside the private laboratory networks"),
            ({"pbx.invalid": profile["listener"]}, "trunk address overlaps the SBC listener"),
            ({"pbx.invalid": profile["trunks"][1]["address"]}, "inbound and outbound addresses overlap"),
            ({"pbx.invalid": ip, "stale.invalid": "192.168.56.12"}, "must be referenced by a trunk"),
        ]
        with TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            output = Path(directory) / "opensips.cfg"
            for endpoints, message in cases:
                with self.subTest(endpoints=endpoints):
                    profile["resolved_endpoints"] = endpoints
                    source.write_text(json.dumps(profile), encoding="utf-8")
                    result = subprocess.run([sys.executable, COMPILER, source, "--out", output], capture_output=True, text=True)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(message, result.stdout + result.stderr)
                    self.assertFalse(output.exists())

    def test_fqdn_does_not_change_tls_peer_identity(self):
        profile = legacy_secure_failover_profile()
        profile["resolved_endpoints"] = {"pbx.invalid": profile["trunks"][0]["address"]}
        profile["trunks"][0]["address"] = "pbx.invalid"
        with TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            output = Path(directory) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            result = subprocess.run([sys.executable, COMPILER, source, "--out", output], capture_output=True, text=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn("supported only on UDP and TCP trunks", result.stdout + result.stderr)
            self.assertFalse(output.exists())

    def test_named_sip_listeners_scope_the_ingress_and_retry_socket(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["sip_listeners"] = {
            "access": {"bind": profile["listener"], "transport": "udp", "port": 5062},
            "carrier": {"bind": "198.51.100.21", "transport": "udp", "port": 5064,
                        "advertised_ip": "203.0.113.21", "advertised_port": 6064},
        }
        for trunk, listener in zip(profile["trunks"], ("access", "access", "carrier"), strict=True):
            trunk["listener"] = listener
        profile["route_groups"] = legacy_secure_failover_profile()["route_groups"]
        profile["routes"][0] = {"inbound": "pbx", "route_group": "operators", "number": "7000"}

        with TemporaryDirectory() as directory:
            source = Path(directory) / "profile.json"
            artifact = Path(directory) / "opensips.cfg"
            command = [sys.executable, COMPILER, source, "--out", artifact]
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run(command, check=True)
            config = artifact.read_text(encoding="utf-8")
            self.assertIn("socket=udp:198.51.100.21:5064 as 203.0.113.21:6064", config)
            self.assertIn("socket=udp:127.0.0.1:15060", config)
            self.assertIn('$sp == 5060 && $socket_in(ip) == "192.168.56.20" && $socket_in(port) == 5062', config)
            self.assertIn('$rd == "192.168.56.20" && $rp == 5062', config)
            self.assertIn('"carrier#" + "sip:7000"', config)
            retry = config.split("route[luminor_failover_reply] {")[1]
            self.assertLess(retry.index('force_send_socket("udp:198.51.100.21:5064")'),
                            retry.index('b2b_client_new("alternate"'))
            artifact.unlink()

            for issue, listener_changes, trunk_changes, expected in (
                ("loopback", {"bind": "127.0.0.1", "port": 15060}, {}, b"IPv4 unicast"),
                ("nonliteral", {"bind": "carrier.invalid"}, {}, b"IPv4 unicast"),
                ("duplicate", {"bind": profile["listener"], "port": 5062}, {}, b"overlaps another listener"),
                ("unknown", {}, {"listener": "missing"}, b"configured SIP listener"),
                ("mismatch", {}, {"transport": "tcp"}, b"must match its SIP listener"),
                ("remote public", {}, {"address": "198.51.100.31"}, b"outside the private laboratory networks"),
            ):
                with self.subTest(issue=issue):
                    invalid = deepcopy(profile)
                    invalid["sip_listeners"]["carrier"].update(listener_changes)
                    invalid["trunks"][2].update(trunk_changes)
                    source.write_text(json.dumps(invalid), encoding="utf-8")
                    result = subprocess.run(command, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(expected, result.stderr)
                    self.assertFalse(artifact.exists())

    def test_setup_timeout_is_opt_in_for_udp_failover_with_an_initial_offer(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["route_groups"] = legacy_secure_failover_profile()["route_groups"]
        profile["routes"][0] = {"inbound": "pbx", "route_group": "operators", "number": "7000"}
        with TemporaryDirectory() as folder:
            work = Path(folder)
            source, artifact = work / "profile.json", work / "draft.cfg"
            command = [sys.executable, COMPILER, source, "--out", artifact]
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run(command, check=True)
            baseline = artifact.read_text(encoding="utf-8")
            self.assertNotIn("b2b_setup_limited", baseline)
            self.assertNotIn("b2b-setup-retention-v1", baseline)
            artifact.unlink()

            profile["setup_timeout_seconds"] = 3
            profile["header_rules"] = legacy_secure_failover_profile()["header_rules"]
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run(command, check=True)
            enabled = artifact.read_text(encoding="utf-8")
            self.assertIn('# luminor-requires: b2b-setup-retention-v1', enabled)
            self.assertIn('modparam("b2b_logic", "cleanup_period", 1)', enabled)
            self.assertIn('modparam("b2b_logic", "setup_retention", 1)', enabled)
            self.assertEqual(enabled.count('$var(b2b_setup_limited) = 1;'), 1)
            self.assertEqual(enabled.count('"setup-timeout=3"'), 1)
            self.assertIn('!has_body("application/sdp") || $rb == NULL', enabled)
            self.assertIn('!b2b_init_request("luminor_failover", ,', enabled)
            self.assertIn('!b2b_init_request("top hiding")', enabled)

            artifact.unlink()
            for value in (None, True, "3", 0, 2147483648):
                with self.subTest(value=value):
                    profile["setup_timeout_seconds"] = value
                    source.write_text(json.dumps(profile), encoding="utf-8")
                    result = subprocess.run(command, capture_output=True)
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn(b"setup_timeout_seconds", result.stderr)
                    self.assertFalse(artifact.exists())

            profile["setup_timeout_seconds"] = 3
            for trunk in profile["trunks"]:
                trunk["transport"] = "tcp"
            source.write_text(json.dumps(profile), encoding="utf-8")
            result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"requires static UDP trunks", result.stderr)

            profile["route_groups"]["operators"].pop("failover")
            source.write_text(json.dumps(profile), encoding="utf-8")
            result = subprocess.run(command, capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(b"requires an enabled route with failover retries", result.stderr)

    @unittest.skipUnless(os.name == "posix", "OpenSIPS launcher requires POSIX")
    def test_setup_retention_preflight_requires_the_specific_runtime_pair(self):
        launcher = OPEN_SIPS.parents[1] / "installer/opensips-runtime.sh"
        env = {
            "PATH": os.environ["PATH"],
            "LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL": "/var/lib/luminor/rtcp-window/events.log",
            "LUMINOR_RTCP_W2_DEFERRED": "1",
        }
        baseline = (
            'modparam("rtp_relay", "media_observations", 1)\n'
            'startup_route {\n'
            '    subscribe_event("E_LUMINOR_MEDIA_OBSERVATION", "flatstore:/var/lib/luminor/routing/events.log");\n'
            '}\n'
        )
        marker = "# luminor-requires: b2b-setup-retention-v1\n"
        params = ('modparam("b2b_logic", "setup_retention", 1)\n'
                  'modparam("b2b_logic", "cleanup_period", 1)\n')
        with TemporaryDirectory() as folder:
            work = Path(folder)
            runtime, artifact = work / launcher.name, work / "draft.cfg"
            runtime.write_text(launcher.read_text(encoding="utf-8").replace(
                "deferred_pair_release=0", "deferred_pair_release=1", 1,
            ), encoding="utf-8")
            command = ["bash", runtime, "--check-w2-artifact", artifact]
            artifact.write_text(baseline, encoding="utf-8")
            subprocess.run(command, env=env, check=True)
            for prefix in (marker, params, marker + marker + params):
                with self.subTest(prefix=prefix):
                    artifact.write_text(prefix + baseline, encoding="utf-8")
                    result = subprocess.run(command, env=env, capture_output=True)
                    self.assertEqual(result.returncode, 69, result.stderr)
                    self.assertIn(b"canonical timer parameters", result.stderr)
            artifact.write_text(marker + params + baseline, encoding="utf-8")
            result = subprocess.run(command, env=env, capture_output=True)
            self.assertEqual(result.returncode, 69, result.stderr)
            self.assertIn(b"requires the approved OpenSIPS runtime pair", result.stderr)
            recovery = ["bash", runtime, "--check-setup-retention-artifact", artifact]
            recovery_env = {"PATH": os.environ["PATH"]}
            result = subprocess.run(recovery, env=recovery_env, capture_output=True)
            self.assertEqual(result.returncode, 69, result.stderr)
            self.assertIn(b"requires the approved OpenSIPS runtime pair", result.stderr)
            artifact.write_text(baseline, encoding="utf-8")
            subprocess.run(recovery, env=recovery_env, check=True)
            if os.geteuid() == 0 and os.getegid() == 0:
                for name in ("opensips-runtime-v1.sha256", "b2b-setup-retention-v1.sha256"):
                    manifest = work / name
                    manifest.write_text("paired runtime fixture\n", encoding="utf-8")
                    manifest.chmod(0o644)
                verifier = work / "verify-w2-deferred-runtime.sh"
                verifier.write_text('test "$#" = 0\n', encoding="utf-8")
                artifact.write_text(marker + params + "# luminor-requires: routing-provenance-v2\n" + baseline,
                                    encoding="utf-8")
                for recovery_vars in (recovery_env, env):
                    subprocess.run(recovery, env=recovery_vars, check=True)
                verifier.write_text("exit 74\n", encoding="utf-8")
                result = subprocess.run(recovery, env=env, capture_output=True)
                self.assertEqual(result.returncode, 74, result.stderr)

    def test_advertised_ip_changes_public_uri_and_socket_announcements_only(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["advertised_ip"] = "198.51.100.20"
        with TemporaryDirectory() as folder:
            source, artifact = (Path(folder) / name for name in ("profile.json", "opensips.cfg"))
            command = [sys.executable, COMPILER, source, "--out", artifact]
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run(command, check=True)
            compiled = artifact.read_text(encoding="utf-8")
            self.assertIn("socket=udp:192.168.56.20:5060 as 198.51.100.20:5060\n", compiled)
            self.assertIn("socket=udp:127.0.0.1:15060\n", compiled)
            self.assertIn('if ($rd != "192.168.56.20" && $rd != "198.51.100.20") {', compiled)
            self.assertIn('if ($rd == "192.168.56.20" || $rd == "198.51.100.20") {', compiled)
            self.assertIn('$ru = "sip:7000@192.168.56.30:5060";', compiled)
            for address in (None, "0.0.0.0", "127.0.0.1", "224.0.0.1", "169.254.10.20", "2001:db8::20",
                            "host.example", "192.168.56.30"):
                with self.subTest(address=address):
                    source.write_text(json.dumps({**profile, "advertised_ip": address}), encoding="utf-8")
                    self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
                    self.assertEqual(artifact.read_text(encoding="utf-8"), compiled)

    @unittest.skipUnless(os.name == "posix", "OpenSIPS launcher requires POSIX")
    def test_ladder_listener_context_is_rendered_only_for_compatible_collector(self):
        launcher = OPEN_SIPS.parents[1] / "installer/opensips-runtime.sh"
        with TemporaryDirectory() as folder:
            work = Path(folder)
            runtime, artifact, output = (work / name for name in (launcher.name, "saved.cfg", "active.cfg"))
            opensips, marker, systemctl = (work / name for name in ("opensips", "listener-context", "systemctl"))
            source = launcher.read_text(encoding="utf-8")
            runtime.write_text(source.replace("/usr/sbin/opensips", str(opensips))
                               .replace("/usr/lib/luminor/sbc/opensips", str(work / "engine"))
                               .replace("/run/luminor-sbc-sip-trace/listener-context", str(marker))
                               .replace("{1..15}", "{1..2}").replace("attempt < 15", "attempt < 2"),
                               encoding="utf-8")
            opensips.write_text('#!/bin/sh\n[ "$2" = -f ] && cat "$3"\n', encoding="utf-8")
            systemctl.write_text('#!/bin/sh\nprintf "%s\\n" "$COLLECTOR_PID"\n', encoding="utf-8")
            opensips.chmod(0o755)
            systemctl.chmod(0o755)
            modules = work / "engine/modules"
            modules.mkdir(parents=True)
            names = ("tm.so", "rtp_relay.so", "b2b_logic.so")
            for name in names:
                (modules / name).touch()
            (modules / "module-sha256.txt").write_text(
                "".join(f"{sha256(b'').hexdigest()}  {name}\n" for name in names), encoding="utf-8")
            correlation = '    pv_printf($var(ladder_correlation), "fixture:$shv(cdr_generation):$var(ladder_call)");\n'
            trace = '    trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation));\n'
            sockets = "socket=udp:192.0.2.20:5060\nsocket=tls:192.0.2.20:5061\nsocket=udp:127.0.0.1:15060\n"
            env = {"PATH": f"{work}:{os.environ['PATH']}", "LUMINOR_SIP_LADDER_BIND_CONTEXT": "1"}
            for pid, marker_contents, case_mode, suffix in (
                ("23", "b1 23\n", "--start", True),
                ("23", "b1 22\n", "--start", False),
                ("0", "b1 22\n", "--start", True),
                ("23", "", "--check", True),
            ):
                with self.subTest(pid=pid, marker=marker_contents, mode=case_mode):
                    artifact.write_text(sockets + correlation + trace, encoding="utf-8")
                    marker.write_text(marker_contents, encoding="utf-8")
                    command = ["bash", runtime, case_mode, artifact]
                    if case_mode == "--start":
                        command.append(output)
                    result = subprocess.run(command, env={**env, "COLLECTOR_PID": pid},
                                            capture_output=True, text=True)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(":b1:192.0.2.20:5" in result.stdout, suffix)
                    self.assertNotIn(":b1:", artifact.read_text(encoding="utf-8"))
            announced = sockets.replace("192.0.2.20:5060", "192.0.2.20:5060 as 198.51.100.20:5060").replace(
                "192.0.2.20:5061", "192.0.2.20:5061 as 198.51.100.20:5061")
            for declarations, expected in ((announced, True),
                                            (announced.replace("198.51.100.20:5061", "198.51.100.21:5061"), False),
                                            (announced.replace("198.51.100.20:5061", "198.51.100.20:5090"), False)):
                with self.subTest(declarations=declarations):
                    artifact.write_text(declarations + correlation + trace, encoding="utf-8")
                    result = subprocess.run(["bash", runtime, "--check", artifact], env=env,
                                            capture_output=True, text=True, check=True)
                    self.assertEqual("b1:198.51.100.20:5" in result.stdout, expected)
                    self.assertNotIn("b1:192.0.2.20", result.stdout)

    @unittest.skipUnless(os.name == "posix", "OpenSIPS launcher requires POSIX")
    def test_w2_deferred_runtime_requires_paired_fixed_transcode_capability(self):
        launcher = OPEN_SIPS.parents[1] / "installer/opensips-runtime.sh"
        env = {
            "PATH": os.environ["PATH"],
            "LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL": "/var/lib/luminor/rtcp-window/events.log",
            "LUMINOR_RTCP_W2_DEFERRED": "1",
        }
        baseline = (
            'modparam("rtp_relay", "media_observations", 1)\n'
            'startup_route {\n'
            '    subscribe_event("E_LUMINOR_MEDIA_OBSERVATION", "flatstore:/var/lib/luminor/routing/events.log");\n'
            '}\n'
        )
        with TemporaryDirectory() as folder:
            work = Path(folder)
            runtime = work / launcher.name
            runtime.write_text(launcher.read_text(encoding="utf-8").replace(
                "deferred_pair_release=0", "deferred_pair_release=1", 1,
            ), encoding="utf-8")
            artifact = work / "draft.cfg"
            command = ["bash", str(runtime)]
            preflight = ["--check-w2-artifact", str(artifact)]
            artifact.write_text(baseline, encoding="utf-8")
            subprocess.run([*command, *preflight], env=env, check=True)
            for addition in (
                "# luminor-requires: fixed-transcode-policy-v1\n",
                "route {\n    b2b_reject_policy_answer();\n}\n",
            ):
                with self.subTest(addition=addition):
                    artifact.write_text(addition + baseline, encoding="utf-8")
                    active = work / "active.cfg"
                    active.write_text(baseline, encoding="utf-8")
                    for options in (preflight, ["--check", str(artifact)],
                                    ["--activate", str(artifact), str(active)]):
                        result = subprocess.run([*command, *options], env=env, capture_output=True)
                        self.assertEqual(result.returncode, 78, result.stderr)
                        self.assertIn(b"Fixed transcoding profiles require support", result.stderr)
                        self.assertEqual(active.read_text(encoding="utf-8"), baseline)
                    subprocess.run([*command, *preflight], env={**env, "LUMINOR_RTCP_W2_DEFERRED": "0"}, check=True)
            for enabled in (False, True):
                with self.subTest(fixed_codec_pair=enabled):
                    if enabled:
                        runtime.write_text(runtime.read_text(encoding="utf-8").replace(
                            "fixed_codec_deferred_release=0", "fixed_codec_deferred_release=1", 1,
                        ), encoding="utf-8")
                    artifact.write_text("# luminor-requires: fixed-transcode-policy-v1\n" + baseline,
                                        encoding="utf-8")
                    result = subprocess.run([*command, *preflight],
                                            env={**env, "fixed_codec_deferred_release": "1"},
                                            capture_output=True)
                    self.assertEqual(result.returncode, 0 if enabled else 78, result.stderr)

    @unittest.skipUnless(os.name == "posix", "OpenSIPS launcher requires POSIX")
    def test_w2_reliable_activation_owns_prack_parameters(self):
        launcher = OPEN_SIPS.parents[1] / "installer/opensips-runtime.sh"
        env = {**os.environ, "LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL": "/var/lib/luminor/rtcp-window/events.log",
               "LUMINOR_RTCP_W2_DEFERRED": "1", "fixed_codec_deferred_release": "2"}
        module = 'loadmodule "b2b_entities.so"\n'
        baseline = ('modparam("rtp_relay", "media_observations", 1)\n'
                    'startup_route {\n'
                    '    subscribe_event("E_LUMINOR_MEDIA_OBSERVATION", "flatstore:/var/lib/luminor/routing/events.log");\n'
                    '}\n')
        with TemporaryDirectory() as folder:
            runtime = Path(folder) / launcher.name
            artifact = runtime.with_name("draft.cfg")
            source = launcher.read_text(encoding="utf-8").replace("deferred_pair_release=0", "deferred_pair_release=1", 1)
            for version in (1, 2, 3, 4, 5):
                runtime.write_text(source.replace("fixed_codec_deferred_release=0",
                                                  f"fixed_codec_deferred_release={version}", 1), encoding="utf-8")
                reliable_guard = 69 if version >= 2 else 0
                cases = (("canonical module", module, 0),
                         ("missing module", "", reliable_guard),
                         ("duplicate module", module * 2, reliable_guard),
                         ("manual PRACK", module + 'modparam("b2b_entities", "passthru_prack", 0)\n',
                          reliable_guard),
                         ("codec transition", module + 'modparam("rtp_relay", "codec_transition_reoffers", 1)\n',
                          reliable_guard),
                         ("manual reliable media", module + 'modparam("rtp_relay", "codec_reliable_reoffers", 1)\n', 69),
                         ("manual recovery", module + 'modparam("rtp_relay", "codec_recovery_reoffers", 1)\n', 69))
                for scenario, prefix, expected in cases:
                    with self.subTest(version=version, scenario=scenario):
                        artifact.write_text(prefix + baseline, encoding="utf-8")
                        result = subprocess.run(["bash", str(runtime), "--check-w2-artifact", str(artifact)],
                                                env=env, capture_output=True)
                        self.assertEqual(result.returncode, expected, result.stderr)

    def test_fixed_opus_capability_and_leg_selection(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["routes"][0]["media_profile"] = "voice"
        base = {"caller": "rtp", "callee": "rtp", "telephone_event": False}
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            artifact = source.with_name("opensips.cfg")
            command = [sys.executable, COMPILER, source, "--out", artifact]
            for caller, callee in (("PCMA", "opus"), ("opus", "PCMA")):
                with self.subTest(caller=caller):
                    voice = {**base, "allowed_codecs": [caller], "transcode_to": callee}
                    profile["media_profiles"] = {"voice": voice}
                    source.write_text(json.dumps(profile), encoding="utf-8")
                    self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
                    subprocess.run([*command, "--negotiated-v3"], check=True)
                    cfg = artifact.read_text(encoding="utf-8")
                    self.assertIn("# luminor-requires: fixed-transcode-opus-v3\n", cfg)
                    self.assertIn(f'$b2b_logic.ctx(transcode_target) = "{callee}";', cfg)
                    self.assertIn(f'$b2b_logic.ctx(transcode_source) = "{caller}";', cfg)
                    self.assertEqual(cfg.count('$var(transcode_offer_codec) = $b2b_logic.ctx(transcode_target);'), 2)
                    self.assertIn('b2b_has_fixed_audio_codec($var(transcode_offer_codec))', cfg)
                    self.assertIn('codec-except-PCMA codec-mask-PCMA codec-transcode-opus/48000/2"', cfg)
                    self.assertIn('codec-except-opus codec-mask-opus codec-transcode-PCMA"', cfg)
                    before = artifact.read_bytes()
                    artifact.unlink()
                    subprocess.run([*command, "--negotiated-v5"], check=True)
                    self.assertEqual(artifact.read_bytes(), before)
                    artifact.unlink()
                    for changes in ({"strict_rtp_payloads": False}, {"telephone_event": True}, {"callee": "sdes"},
                                    {"allowed_codecs": ["PCMU"]}, {"allowed_codecs": [caller, callee]}):
                        profile["media_profiles"]["voice"] = {**voice, **changes}
                        source.write_text(json.dumps(profile), encoding="utf-8")
                        self.assertNotEqual(subprocess.run([*command, "--negotiated-v3"], capture_output=True).returncode, 0)
                        self.assertFalse(artifact.exists())
            for caller in ("PCMA", "PCMU"):
                profile["media_profiles"] = {"voice": {**base, "allowed_codecs": [caller], "transcode_to": "G729"}}
                source.write_text(json.dumps(profile), encoding="utf-8")
                subprocess.run(command, check=True)
                legacy = artifact.read_bytes()
                artifact.unlink()
                subprocess.run([*command, "--negotiated-v3"], check=True)
                self.assertEqual(artifact.read_bytes(), legacy)
                artifact.unlink()

    def test_fixed_g722_uses_v5_and_keeps_other_transcode_routes(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        base = {"caller": "rtp", "callee": "rtp", "telephone_event": False}
        pairs = (("PCMA", "G722"), ("PCMU", "G722"), ("G722", "PCMA"), ("G722", "PCMU"),
                 ("PCMA", "G729"), ("PCMA", "opus"))
        route = profile["routes"][0]
        profile["routes"] = [{**route, "number": str(7000 + index), "media_profile": f"pair_{index}"}
                             for index in range(len(pairs))]
        profile["media_profiles"] = {f"pair_{index}": {**base, "allowed_codecs": [caller], "transcode_to": callee}
                                     for index, (caller, callee) in enumerate(pairs)}
        profile["media_profiles"]["pair_0"]["transcoding_engine"] = "standard"
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            artifact = source.with_name("opensips.cfg")
            source.write_text(json.dumps(profile), encoding="utf-8")
            command = [sys.executable, COMPILER, source, "--out", artifact]
            self.assertNotEqual(subprocess.run([*command, "--negotiated-v3"], capture_output=True).returncode, 0)
            subprocess.run([*command, "--negotiated-v5", "--rc2-draft"], check=True)
            cfg = artifact.read_text(encoding="utf-8")
            self.assertIn("# luminor-requires: fixed-transcode-g722-v5\n", cfg)
            self.assertIn("# luminor-requires: fixed-transcode-opus-v3\n", cfg)
            self.assertNotIn("# luminor-requires: rc2-media-draft-v1", cfg)
            for caller, callee in pairs:
                target = "opus/48000/2" if callee == "opus" else callee
                self.assertIn(f'codec-except-{caller} codec-mask-{caller} codec-transcode-{target}"', cfg)
                self.assertIn(f'$b2b_logic.ctx(transcode_target) = "{callee}";', cfg)
            result = subprocess.check_output([sys.executable, COMPILER, source, "--negotiated-v5",
                                              "--simulate", route["inbound"], "7000"])
            self.assertEqual(json.loads(result)["selected"]["media_profile"], "pair_0")
            for options in ({"strict_rtp_payloads": False}, {"telephone_event": True},
                            {"callee": "sdes"}, {"transcoding_engine": "luminor_optimized"}):
                profile["media_profiles"]["pair_0"].update(options)
                source.write_text(json.dumps(profile), encoding="utf-8")
                self.assertNotEqual(subprocess.run([*command, "--negotiated-v5"], capture_output=True).returncode, 0)
                profile["media_profiles"]["pair_0"] = {**base, "allowed_codecs": ["PCMA"], "transcode_to": "G722"}

    def test_transcode_policy_is_directional_and_fails_closed(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        transcode = {"caller": "rtp", "callee": "rtp", "allowed_codecs": ["PCMU"],
                     "telephone_event": False, "transcode_to": "G729"}
        profile["media_profiles"] = {"voice": transcode}
        profile["routes"][0]["media_profile"] = "voice"
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            artifact = Path(folder) / "opensips.cfg"
            command = [sys.executable, COMPILER, source, "--out", artifact]
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run(command, check=True)
            generated = artifact.read_text(encoding="utf-8")
            self.assertTrue(generated.startswith("# luminor-requires: fixed-transcode-policy-v1\n"))
            self.assertIn('codec-strip-full codec-except-PCMU codec-mask-PCMU codec-transcode-G729"', generated)
            self.assertIn('codec-strip-full codec-except-G729 codec-mask-G729 codec-transcode-PCMU"', generated)
            self.assertIn('$rtp_relay = $b2b_logic.ctx(transcode_callee_flags);', generated)
            self.assertIn('$rtp_relay_peer = $b2b_logic.ctx(transcode_caller_flags);', generated)
            self.assertIn('b2b_reject_policy_answer();', generated)
            self.assertIn('b2b_init_request("luminor_failover"', generated)
            invalid = (
                {"transcode_to": None}, {"transcode_to": "opus"}, {"allowed_codecs": ["PCMU", "PCMA"]},
                {"allowed_codecs": ["G729"]}, {"telephone_event": True}, {"callee": "sdes"},
                {"sip_info_to_rtp": True}, {"dtmf_info_leg": "caller"},
            )
            for changes in invalid:
                with self.subTest(changes=changes):
                    profile["media_profiles"]["voice"] = {**transcode, **changes}
                    source.write_text(json.dumps(profile), encoding="utf-8")
                    failed = subprocess.run(command, capture_output=True)
                    self.assertNotEqual(failed.returncode, 0, failed.stderr)
                    self.assertEqual(artifact.read_text(encoding="utf-8"), generated)
            profile["media_profiles"]["voice"] = {**transcode, "transcoding_engine": "luminor_optimized"}
            source.write_text(json.dumps(profile), encoding="utf-8")
            instrumented = artifact.with_name("opensips-observed.cfg")
            subprocess.run([
                *command[:-1], instrumented, "--rc2-affinity", "--cdr-socket", "/tmp/luminor-cdr.sock",
                "--cdr-node", "lab", "--cdr-generation", "1" * 32,
            ], check=True)
            observed = instrumented.read_text(encoding="utf-8")
            self.assertIn('route(luminor_cdr_policy_final, 488);\n                b2b_reject_policy_answer();', observed)
            self.assertIn('if ($var(media_profile) == "voice") { $var(rc2_set) = "44"; }', observed)

    def test_rc2_requires_opt_in_and_renders_pinned_retry_and_dtmf_sets(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["media_profiles"] = {
            "reference": {"caller": "rtp", "callee": "rtp"},
            "optimized": {"caller": "rtp", "callee": "rtp", "sip_info_to_rtp": True,
                          "transcoding_engine": "luminor_optimized"},
        }
        profile["routes"][0]["media_profile"] = "reference"
        profile["routes"][1]["media_profile"] = "optimized"
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            artifact = Path(folder) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            command = [sys.executable, COMPILER, source, "--out", artifact]
            rejected = subprocess.run(command, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertFalse(artifact.exists())
            subprocess.run([*command, "--rc2-affinity"], check=True)
            generated = artifact.read_text(encoding="utf-8")
            profile["media_profiles"]["optimized"]["transcoding_engine"] = "automatic"
            source.write_text(json.dumps(profile), encoding="utf-8")
            rejected = subprocess.run([*command, "--rc2-affinity"], capture_output=True)
            self.assertIn(b"transcoding_engine must be standard or luminor_optimized", rejected.stderr)
        self.assertIn('43 == udp:127.0.0.1:22230', generated)
        self.assertIn('44 == udp:127.0.0.1:22231', generated)
        self.assertNotIn('udp:127.0.0.1:2223"', generated)
        self.assertIn('$b2b_logic.ctx(rc2_set) = $var(rc2_set)', generated)
        self.assertIn('$var(media_profile) == "optimized") { $var(rc2_set) = "44"; }', generated)
        for identifier in (43, 44):
            self.assertIn(f'rtp_relay_engage("rtpengine", {identifier})', generated)
            self.assertIn(f'$b2b_logic.ctx(rc2_set) == "{identifier}" && rtpengine_use_set({identifier})', generated)
        self.assertNotIn('rtp_relay_engage("rtpengine")', generated)
        self.assertIn('!route(luminor_rc2_set) || !rtpengine_play_dtmf', generated)

    def test_rc2_engine_caps_join_existing_session_quotas(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["trunks"][0]["max_sessions"] = 11
        profile["ip_groups"] = {"ingress": {"members": ["pbx"], "max_sessions": 12}}
        profile["route_groups"] = {"operators": {
            "strategy": "priority", "currency": "BRL", "max_sessions": 13,
            "members": [{"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 1}],
        }}
        profile["direction_limits"] = {"inbound": {"max_sessions": 14}}
        profile["media_profiles"] = {
            "optimized": {"caller": "rtp", "callee": "rtp", "transcoding_engine": "luminor_optimized"},
        }
        profile["routes"][0] = {
            "inbound": "pbx", "number": "7000", "route_group": "operators",
            "call_direction": "inbound", "media_profile": "optimized",
        }
        profile["routes"][1]["call_direction"] = "inbound"
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            artifact = Path(folder) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            command = [sys.executable, COMPILER, source, "--out", artifact]
            limits = ["--rc2-standard-max-sessions", "16", "--rc2-optimized-max-sessions", "15"]
            rejected = subprocess.run([*command, *limits], capture_output=True)
            self.assertIn(b"engine session limits require --rc2-affinity", rejected.stderr)
            rejected = subprocess.run([
                *command, "--rc2-affinity", "--rc2-standard-max-sessions", "2147483648",
            ], capture_output=True)
            self.assertIn(b"positive signed 32-bit integer", rejected.stderr)
            self.assertFalse(artifact.exists())
            subprocess.run([*command, "--rc2-affinity", *limits], check=True)
            generated = artifact.read_text(encoding="utf-8")
        self.assertIn('modparam("b2b_logic", "local_session_buckets", 6)', generated)
        self.assertIn('b2b_reserve_session_vector("0:11,1:12,2:13,3:14,4:15")', generated)
        self.assertIn('b2b_reserve_session(0, 11, 1, 12, 3, 14, 5, 16)', generated)
        self.assertIn('t_reply(503, "Luminor Optimized Engine Session Capacity Unavailable")', generated)
        self.assertIn('t_reply(503, "Standard Engine Session Capacity Unavailable")', generated)
        self.assertLess(generated.index('b2b_reserve_session_vector('), generated.index('rtp_relay_engage('))

    def test_legacy_artifact_and_simulation_are_bound(self):
        with TemporaryDirectory() as folder:
            artifact = Path(folder) / "opensips.cfg"
            subprocess.run([sys.executable, COMPILER, EXAMPLE, "--out", artifact], check=True)
            self.assertEqual(sha256(artifact.read_bytes()).hexdigest(), PUBLISHED_SHA256)
            reply = subprocess.check_output([sys.executable, COMPILER, EXAMPLE, "--simulate", "pbx", "7000"])
        decision = json.loads(reply)
        self.assertEqual(decision["artifact_sha256"], PUBLISHED_SHA256)
        self.assertEqual(decision["profile_sha256"], sha256(EXAMPLE.read_bytes()).hexdigest())
        self.assertEqual(decision["selected"]["outbound"], "operator_a")
        self.assertEqual(decision["selected"]["uri"], "sip:7000@192.168.56.30:5060")
        self.assertNotIn("route_id", decision["selected"])

    def test_sip_inventory_route_id_matches_the_legacy_artifact(self):
        with TemporaryDirectory() as folder:
            artifact = Path(folder) / "opensips.cfg"
            command = [sys.executable, COMPILER, EXAMPLE, "--sip-inventory"]
            subprocess.run([*command, "--out", artifact], check=True)
            config = artifact.read_text(encoding="utf-8")
            decision = json.loads(subprocess.check_output([*command, "--simulate", "pbx", "7001"]))
            self.assertEqual(decision["artifact_sha256"], sha256(artifact.read_bytes()).hexdigest())
        self.assertEqual(decision["selected"]["route_id"], "legacy-2")
        self.assertEqual(decision["selected"]["outbound"], "operator_b")
        self.assertEqual(config.count('$b2b_logic.ctx(trace_route) = "legacy-2";'), 1)
        self.assertNotIn('$b2b_logic.ctx(trace_ingress)', config)
        self.assertNotIn('subscribe_event("E_LUMINOR_ROUTING_ATTEMPT"', config)

    def test_legacy_secure_failover_artifact_keeps_its_published_semantics(self):
        profile = legacy_secure_failover_profile()
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            source.write_text(json.dumps(profile), encoding="utf-8")
            artifact = Path(folder) / "opensips.cfg"
            subprocess.run([sys.executable, COMPILER, source, "--out", artifact], check=True)
            decision = json.loads(subprocess.check_output(
                [sys.executable, COMPILER, source, "--simulate", "pbx", "(11)3245-1234"]
            ))
            self.assertEqual(sha256(artifact.read_bytes()).hexdigest(), LEGACY_SECURE_FAILOVER_SHA256)
        self.assertEqual(decision["artifact_sha256"], LEGACY_SECURE_FAILOVER_SHA256)
        self.assertEqual(decision["normalized_number"], "+551132451234")
        self.assertEqual(decision["selected"]["outbound"], "operator_a")
        self.assertEqual(decision["selected"]["uri"], "sips:+551132451234@192.168.56.30:5061")
        self.assertEqual(decision["selected"]["group"]["failover"]["trunks"], ["operator_b"])

    def test_normalization_rejects_invalid_operators_configuration(self):
        with TemporaryDirectory() as folder:
            profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
            profile["ingress_number_normalization"] = {"operator_a": {"e164": {"country": "BR"}}}
            path = Path(folder) / "profile.json"
            path.write_text(json.dumps(profile), encoding="utf-8")
            artifact = Path(folder) / "opensips.cfg"
            result = subprocess.run([sys.executable, COMPILER, path, "--out", artifact], capture_output=True)
            self.assertEqual(result.returncode, 1)
            self.assertIn(b"requires a configured inbound trunk", result.stderr)
            self.assertFalse(artifact.exists())

    def test_caller_id_policy_checks_identity_after_digest_and_before_admission(self):
        profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
        profile["trunks"][0].update(
            caller_id={"allowed": ["5511", "+5512"], "replacement": "5511"},
            digest={"username": "pbx", "realm": "lab.invalid", "secret_env": "LUMINOR_SIP_PBX"},
            max_caps=5,
            max_sessions=5,
        )
        profile["trunks"].append({
            "id": "plain", "direction": "inbound", "address": "192.168.56.11", "port": 5060,
        })
        profile["routes"].append({"inbound": "plain", "outbound": "operator_a", "number": "7000"})
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            artifact = Path(folder) / "opensips.cfg"
            source.write_text(json.dumps(profile), encoding="utf-8")
            subprocess.run([sys.executable, COMPILER, source, "--out", artifact], check=True)
            config = artifact.read_text(encoding="utf-8")
        self.assertIn('modparam("b2b_logic", "b2bl_from_spec_param", "$var(caller_id_from)")', config)
        self.assertIn('b2b_init_request("top hiding")', config)
        extension = config.index('if (list_hdr_has_option("Proxy-Require", "privacy") || list_hdr_has_option("Require", "privacy"))')
        guard = config.index('if (is_present_hf("Privacy")')
        decision = config.index('switch ($fU)')
        assignment = config.index('$var(caller_id_from) = "<sip:5511@192.168.56.20>";')
        self.assertTrue(config.index('$var(caller_id_from) = 0;') < config.index('consume_credentials()') < extension)
        self.assertLess(extension, guard)
        self.assertTrue(guard < decision < assignment < config.index('rl_check('))
        self.assertLess(config.index('b2b_reserve_session('), config.index('rtp_relay_engage('))
        self.assertLess(assignment, config.index('b2b_reserve_session('))
        self.assertIn('if ($var(ingress_trunk) == "pbx") {\n        if (list_hdr_has_option(', config)
        self.assertIn('case "+5512":\n        case "5511":', config)
        self.assertIn('send_reply(500, "Privacy Service Unavailable");', config)
        self.assertIn('send_reply(403, "Caller ID Not Allowed");', config)

    def test_caller_id_rejects_invalid_profile_without_writing_artifact(self):
        cases = [
            (0, {"allowed": []}, b"caller_id.allowed"),
            (0, {"allowed": ["5511", "5511"]}, b"caller_id.allowed"),
            (0, {"allowed": ["+" + "1" * 16]}, b"caller_id.allowed"),
            (0, {"allowed": ["+５５"]}, b"caller_id.allowed"),
            (0, {"allowed": [5511]}, b"caller_id.allowed"),
            (0, {"allowed": ["5511;user=phone"]}, b"caller_id.allowed"),
            (0, {"allowed": [str(number) for number in range(65)]}, b"caller_id.allowed"),
            (0, {"allowed": ["5511"], "replacement": "+5511"}, b"caller_id.replacement"),
            (0, {"allowed": ["5511"], "replacement": None}, b"caller_id.replacement"),
            (0, {"allowed": ["5511"], "domain": "lab.invalid"}, b"expected exactly these fields"),
            (1, {"allowed": ["5511"]}, b"only on inbound trunks"),
        ]
        with TemporaryDirectory() as folder:
            source = Path(folder) / "profile.json"
            artifact = Path(folder) / "opensips.cfg"
            for trunk, policy, diagnostic in cases:
                with self.subTest(trunk=trunk, policy=policy):
                    profile = json.loads(EXAMPLE.read_text(encoding="utf-8"))
                    profile["trunks"][trunk]["caller_id"] = policy
                    source.write_text(json.dumps(profile), encoding="utf-8")
                    result = subprocess.run([sys.executable, COMPILER, source, "--out", artifact], capture_output=True)
                    self.assertEqual(result.returncode, 1)
                    self.assertIn(diagnostic, result.stderr)
                    self.assertFalse(artifact.exists())
