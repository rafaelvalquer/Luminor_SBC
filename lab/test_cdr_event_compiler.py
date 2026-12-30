"""Contrato do opt-in CDR no mesmo compilador usado pelas revisÃµes."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ENGINE = Path(__file__).resolve().parents[1] / "engines/opensips"
PROFILE = ENGINE / "templates/p1-trunks.example.json"
OPTIONS = ["--cdr-node", "local-opensips", "--cdr-generation", "a" * 32,
           "--cdr-socket", "/run/luminor/cdr.sock"]


OBSERVABILITY_RUNTIME = {
    "LUMINOR_OBSERVABILITY_NODE": "fixture-node",
    "LUMINOR_OBSERVABILITY_GENERATION": "b" * 32,
    "LUMINOR_OBSERVABILITY_CDR_SOCKET": "/run/luminor/observability.sock",
    "LUMINOR_OBSERVABILITY_CDR_JOURNAL": "/var/lib/luminor/cdr.log",
    "LUMINOR_OBSERVABILITY_ROUTING_JOURNAL": "/var/lib/luminor/routing.log",
}


class CDRCompilerTests(unittest.TestCase):
    def invoke(self, directory, options, profile, runtime):
        source = PROFILE
        if profile is not None:
            source = Path(directory) / "profile.json"
            source.write_text(json.dumps(profile), encoding="utf-8")
        environment = {key: value for key, value in os.environ.items()
                       if not key.startswith("LUMINOR_OBSERVABILITY_")}
        environment.update(runtime or {})
        command = [sys.executable, "-B", ENGINE / "compile-trunks.py", source, *options]
        return subprocess.run(command, capture_output=True, text=True, env=environment)

    def compile(self, options, profile=None, runtime=None):
        with TemporaryDirectory() as directory:
            artifact = Path(directory) / "opensips.cfg"
            result = self.invoke(directory, ["--out", artifact, *options], profile, runtime)
            return result, artifact.read_text(encoding="utf-8") if artifact.exists() else None

    def test_registrant_unix_preserves_observability_and_simulation_hash(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["observability"] = {"level": "standard", "sip_ladder_trunks": ["pbx"]}
        baseline, original = self.compile([], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(baseline.returncode, 0, baseline.stderr)
        compiled, artifact = self.compile(["--register-unix"], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        self.assertNotIn("uac_registrant", original)
        self.assertNotIn("# luminor-requires: registrant", original)
        self.assertEqual(artifact.splitlines().count("# luminor-requires: registrant-unix-v1"), 1)
        self.assertEqual(artifact.count('loadmodule "uac_registrant.so"'), 1)
        self.assertIn('loadmodule "proto_hep.so"', artifact)
        self.assertIn('subscribe_event("E_LUMINOR_CDR_JOURNAL", "flatstore:/var/lib/luminor/cdr.log")', artifact)
        self.assertIn('subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", "flatstore:/var/lib/luminor/routing.log")', artifact)
        self.assertIn('postgres://luminor_registrant@%2Fvar%2Frun%2Fpostgresql/luminor_registrant', artifact)
        with TemporaryDirectory() as folder:
            simulation = self.invoke(folder, ["--register-unix", "--simulate", "pbx", "7000"],
                                     profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(simulation.returncode, 0, simulation.stderr)
        self.assertEqual(json.loads(simulation.stdout)["artifact_sha256"], sha256(artifact.encode()).hexdigest())

    def test_legacy_registrant_retains_tcp_dsn_without_managed_requirement(self):
        compiled, artifact = self.compile(["--register"])
        self.assertEqual(compiled.returncode, 0, compiled.stderr)
        self.assertIn("postgres://luminor_registrant@127.0.0.1/luminor_registrant", artifact)
        self.assertNotIn("# luminor-requires: registrant", artifact)

    @unittest.skipUnless(sys.platform == "linux" and os.geteuid() == 0 and os.getegid() == 0,
                         "requires a root-owned REGISTER endpoint contract on Linux")
    def test_registrant_reports_changed_endpoint_in_compiler_diagnostics(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["trunks"][1]["address"] = "192.168.56.32"
        with TemporaryDirectory() as folder:
            bindings = Path(folder) / "bindings.json"
            bindings.write_text(json.dumps({
                "operator_a": ["sip:192.168.56.30:5060", "192.168.56.20:5060", "192.168.56.20:5060"],
            }), encoding="utf-8")
            bindings.chmod(0o600)
            result, artifact = self.compile(
                ["--register-unix", "--registrant-bindings", bindings], profile,
                {"LUMINOR_COMPILER_DIAGNOSTICS": "1"},
            )
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertIsNone(artifact)
        self.assertEqual(json.loads(result.stdout)["diagnostics"], [{
            "field": "trunks",
            "code": "registered_endpoint_changed",
            "message": "published profile must preserve registered SIP endpoints",
        }])

    @unittest.skipUnless(sys.platform == "linux", "requires the Linux launcher")
    def test_registrant_launcher_requires_canonical_preflight_artifact(self):
        result, baseline = self.compile([])
        self.assertEqual(result.returncode, 0, result.stderr)
        result, registrant = self.compile(["--register-unix"])
        self.assertEqual(result.returncode, 0, result.stderr)
        launcher = ENGINE.parents[1] / "installer/opensips-runtime.sh"
        with TemporaryDirectory() as directory:
            config = Path(directory) / "opensips.cfg"
            for artifact, message in (
                (baseline, "SIP registrant preflight requires a registrant-unix-v1 artifact"),
                (registrant.replace("%2Fvar%2Frun%2Fpostgresql", "127.0.0.1"),
                 "Invalid SIP registrant artifact contract"),
                (registrant + "# luminor-requires: registrant-unix-v1\n",
                 "Invalid SIP registrant artifact contract"),
            ):
                config.write_text(artifact, encoding="utf-8")
                check = subprocess.run(
                    ["bash", launcher, "--check-registrant-artifact", config],
                    capture_output=True, text=True,
                )
                self.assertEqual(check.returncode, 69, check.stderr)
                self.assertIn(message, check.stderr)

    def test_observability_runtime_preserves_undeclared_profiles(self):
        for options in ([], OPTIONS):
            original, baseline = self.compile(options)
            with_runtime, artifact = self.compile(options, runtime=OBSERVABILITY_RUNTIME)
            self.assertEqual(original.returncode, 0, original.stderr)
            self.assertEqual(with_runtime.returncode, 0, with_runtime.stderr)
            self.assertEqual(artifact, baseline)

    def test_observability_policy_and_simulation_share_the_artifact(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        for policy in ({"level": "essential"}, {"level": "standard"},
                       {"level": "standard", "sip_ladder_trunks": ["pbx"]}):
            with self.subTest(policy=policy), TemporaryDirectory() as directory:
                profile["observability"] = policy
                runtime = OBSERVABILITY_RUNTIME.copy()
                standard = policy["level"] == "standard"
                if not standard:
                    runtime.pop("LUMINOR_OBSERVABILITY_ROUTING_JOURNAL")
                result, artifact = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertIn('subscribe_event("E_LUMINOR_P7_CDR", "unix:/run/luminor/observability.sock")', artifact)
                self.assertIn('subscribe_event("E_LUMINOR_CDR_JOURNAL", "flatstore:/var/lib/luminor/cdr.log")', artifact)
                self.assertIn("fixture-node", artifact)
                self.assertIn("b" * 32, artifact)
                self.assertEqual("E_LUMINOR_ROUTING_ATTEMPT" in artifact, standard)
                if standard:
                    self.assertIn('subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", "flatstore:/var/lib/luminor/routing.log")',
                                  artifact)
                self.assertEqual("socket=hep_udp:127.0.0.1:9061" in artifact, bool(policy.get("sip_ladder_trunks")))

                result = self.invoke(directory, ["--simulate", "pbx", "7000"], profile, runtime)
                self.assertEqual(result.returncode, 0, result.stderr)
                simulation = json.loads(result.stdout)
                self.assertEqual(simulation["artifact_sha256"], sha256(artifact.encode("utf-8")).hexdigest())
                self.assertEqual(simulation["selected"]["outbound"], "operator_a")

    def test_media_attempt_binding_is_opt_in_and_uses_cdr_attempt(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        legacy = (OPTIONS, None, None, "local-opensips")
        profile["observability"] = {"level": "standard"}
        standard = ([], profile, OBSERVABILITY_RUNTIME, "fixture-node")
        for options, declared, runtime, node in (legacy, standard):
            with self.subTest(node=node):
                result, baseline = self.compile(options, declared, runtime)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("rtp_relay_media_attempt", baseline)
                result, bound = self.compile([*options, "--media-attempt-binding"], declared, runtime)
                self.assertEqual(result.returncode, 0, result.stderr)
                line = (
                    f'        if (!rtp_relay_media_attempt("{node}", $shv(cdr_generation), '
                    '$var(cdr_call), $var(cdr_attempt))) {\n'
                    '            xlog("L_DBG", "CDR media attempt binding unavailable\\n");\n'
                    '        }\n'
                )
                self.assertEqual(bound.count(line), 1)
                self.assertEqual(bound.replace(line, ""), baseline)
                end = bound.index(line)
                initial_invite = bound.rfind('    if (is_method("INVITE"))', 0, end)
                self.assertIn('cache_add("local", "cdr.count.', bound[initial_invite:end])
        result, artifact = self.compile(["--media-attempt-binding"])
        self.assertEqual(result.returncode, 2)
        self.assertIsNone(artifact)

    def test_native_media_observations_require_standard_and_share_the_routing_journal(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["observability"] = {"level": "standard"}
        result, baseline = self.compile(["--media-attempt-binding"], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        result, artifact = self.compile(["--media-observations"], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        process = 'modparam("rtp_relay", "media_observations", 1)\n'
        subscriber = ('    subscribe_event("E_LUMINOR_MEDIA_OBSERVATION", '
                      '"flatstore:/var/lib/luminor/routing.log");\n')
        self.assertEqual(artifact.count(process), 1)
        self.assertEqual(artifact.count(subscriber), 1)
        self.assertEqual(artifact.replace(process, "").replace(subscriber, ""), baseline)

        profile["observability"] = {"level": "essential"}
        result, artifact = self.compile(["--media-observations"], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 2)
        self.assertIsNone(artifact)

    def test_media_observation_simulations_attest_the_compiled_r2_artifact(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["observability"] = {"level": "standard", "routing_journal_format": "r2"}
        flags = ["--media-observations", "--ng-context-identity", "--rc2-draft"]
        result, artifact = self.compile(flags, profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        digest = sha256(artifact.encode("utf-8")).hexdigest()
        with TemporaryDirectory() as directory:
            request = Path(directory) / "invite.sip"
            request.write_bytes(
                b"INVITE sip:7000@192.168.56.20 SIP/2.0\r\n"
                b"From: <sip:6000@192.168.56.10>;tag=fixture\r\n"
                b"To: <sip:7000@192.168.56.20>\r\nCSeq: 1 INVITE\r\n"
                b"Call-ID: fixture\r\nContent-Length: 0\r\n\r\n"
            )
            response = Path(directory) / "response.sip"
            response.write_bytes(
                b"SIP/2.0 200 OK\r\nFrom: <sip:6000@192.168.56.10>;tag=fixture\r\n"
                b"To: <sip:7000@192.168.56.20>;tag=peer\r\nCSeq: 1 INVITE\r\n"
                b"Call-ID: fixture\r\nContent-Length: 0\r\n\r\n"
            )
            for mode in (["--simulate", "pbx", "7000"], ["--simulate-headers", "pbx", request],
                         ["--simulate-response-headers", "pbx", "7000", response]):
                with self.subTest(mode=mode[0]):
                    result = self.invoke(directory, [*mode, *flags], profile, OBSERVABILITY_RUNTIME)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertEqual(json.loads(result.stdout)["artifact_sha256"], digest)
            profile["observability"] = {"level": "essential"}
            result = self.invoke(directory, ["--simulate", "pbx", "7000", *flags], profile, OBSERVABILITY_RUNTIME)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("requires a declared Standard profile", result.stderr)

    @unittest.skipUnless(sys.platform.startswith("linux"), "requires the Debian signaling launcher")
    def test_codec_history_compiles_with_the_shared_runtime_journal(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        runtime = dict(OBSERVABILITY_RUNTIME,
                       LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="/var/lib/luminor/routing/events.log")
        launcher = ENGINE.parents[1] / "installer/opensips-runtime.sh"
        policy = profile["observability"] = {"level": "standard"}
        result, baseline = self.compile([], profile, runtime)
        self.assertEqual(result.returncode, 0, result.stderr)
        policy["media_codec_history"] = False
        result, disabled = self.compile([], profile, runtime)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(disabled, baseline)
        policy["media_codec_history"] = True
        with TemporaryDirectory() as directory:
            config = Path(directory) / "opensips.cfg"
            for version in ("r1", "r3"):
                policy["routing_journal_format"] = version
                result, enabled = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(enabled.count("# luminor-requires: media-observation-m3"), 1)
                self.assertEqual(enabled.count('modparam("rtp_relay", "media_audio_codec", 1)'), 1)
                self.assertIn("rtp_relay_media_attempt(", enabled)
                env = dict(os.environ, LUMINOR_OBSERVABILITY_RTCP_WINDOW_JOURNAL=
                           "/var/lib/luminor/rtcp-window/events.log", LUMINOR_RTCP_W2_DEFERRED="0")
                command = ["bash", launcher, "--check-w2-artifact", config]
                config.write_text(enabled, encoding="utf-8")
                check = subprocess.run(command, env=env, capture_output=True, text=True)
                self.assertEqual(check.returncode, 0, check.stderr)
                subscriber = ('    subscribe_event("E_LUMINOR_MEDIA_OBSERVATION", '
                              '"flatstore:/var/lib/luminor/routing/events.log");')
                for changed in (enabled.replace(subscriber, subscriber.replace("/luminor/", "/other/")),
                                enabled.replace(subscriber, subscriber + "\n " + subscriber)):
                    config.write_text(changed, encoding="utf-8")
                    check = subprocess.run(command, env=env, capture_output=True, text=True)
                    self.assertEqual(check.returncode, 69)
                    self.assertIn("shared media and routing journal", check.stderr)
        policy.update(level="essential", routing_journal_format="r1")
        result, artifact = self.compile([], profile, runtime)
        self.assertEqual(result.returncode, 1)
        self.assertIn("observability.media_codec_history", result.stderr)
        self.assertIsNone(artifact)

    def test_offer_refusal_history_is_independent_of_codec_history(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        journal = "/var/lib/luminor/routing/events.log"
        runtime = dict(OBSERVABILITY_RUNTIME, LUMINOR_OBSERVABILITY_ROUTING_JOURNAL=journal)
        marker = "# luminor-requires: media-offer-refusal-mf1"
        parameter = 'modparam("rtp_relay", "media_offer_refusal", 1)'
        codec_marker = "# luminor-requires: media-observation-m3"
        codec_parameter = 'modparam("rtp_relay", "media_audio_codec", 1)'
        subscription = f'    subscribe_event("E_LUMINOR_MEDIA_OBSERVATION", "flatstore:{journal}");'
        for codec_history in (False, True):
            with self.subTest(codec_history=codec_history), TemporaryDirectory() as directory:
                policy = profile["observability"] = {"level": "standard", "media_codec_history": codec_history}
                result, baseline = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 0, result.stderr)
                policy["media_offer_refusal_history"] = False
                result, disabled = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(disabled, baseline)
                policy["media_offer_refusal_history"] = True
                for version in ("r1", "r3"):
                    with self.subTest(version=version):
                        policy["routing_journal_format"] = version
                        result, artifact = self.compile([], profile, runtime)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        lines = artifact.splitlines()
                        self.assertEqual(lines.count(marker), 1)
                        self.assertEqual(lines.count(parameter), 1)
                        self.assertEqual(lines.count(codec_marker), int(codec_history))
                        self.assertEqual(lines.count(codec_parameter), int(codec_history))
                        self.assertEqual(lines.count(subscription), 1)
                        self.assertEqual(lines.count(f'    subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", '
                                                     f'"flatstore:{journal}");'), 1)
                        self.assertEqual(lines.count('modparam("rtp_relay", "media_observations", 1)'), 1)
                        self.assertEqual(artifact.count("rtp_relay_media_attempt("), 1)
                        result = self.invoke(directory, ["--simulate", "pbx", "7000"], profile, runtime)
                        self.assertEqual(result.returncode, 0, result.stderr)
                        self.assertEqual(json.loads(result.stdout)["artifact_sha256"],
                                         sha256(artifact.encode("utf-8")).hexdigest())

    def test_offer_refusal_history_rejects_invalid_policy_or_journal(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        runtime = dict(OBSERVABILITY_RUNTIME,
                       LUMINOR_OBSERVABILITY_ROUTING_JOURNAL="/var/lib/luminor/routing/events.log")
        for level, value in (("essential", True), ("standard", "true"), ("standard", 1), ("standard", None)):
            with self.subTest(level=level, value=value):
                profile["observability"] = {"level": level, "media_offer_refusal_history": value}
                result, artifact = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIn("observability.media_offer_refusal_history", result.stderr)
                self.assertIsNone(artifact)

        profile["observability"] = {"level": "standard", "media_offer_refusal_history": True}
        for journal in ("/var/lib/luminor/routing.log", "/var/lib/luminor/../routing/events.log"):
            with self.subTest(journal=journal):
                runtime["LUMINOR_OBSERVABILITY_ROUTING_JOURNAL"] = journal
                result, artifact = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 69, result.stderr)
                self.assertIn("requires the canonical routing journal", result.stderr)
                self.assertIsNone(artifact)

    def test_declared_cdr_formats_preserve_legacy_and_only_change_the_journal(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        for policy in ({"level": "essential"}, {"level": "standard", "sip_ladder_trunks": ["pbx"]}):
            with self.subTest(policy=policy), TemporaryDirectory() as directory:
                profile["observability"] = policy
                result, legacy = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 0, result.stderr)

                profile["observability"] = dict(policy, cdr_journal_format="v1")
                result, explicit = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(explicit, legacy)

                profile["observability"] = dict(policy, cdr_journal_format="v2")
                result, framed = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 0, result.stderr)
                marker = "# luminor-requires: cdr-journal-frame-v2\n"
                self.assertTrue(framed.startswith(marker))
                self.assertEqual(framed.count(marker), 1)
                v2_emit = (
                    '    $var(cdr_frame_sum) = $(avp(cdr_row){s.sha256});\n'
                    '    pv_printf($avp(cdr_frame), "@LUMINOR-CDR/2@|$var(cdr_frame_sum)|$avp(cdr_row)|@END!");\n'
                    '    raise_event("E_LUMINOR_CDR_JOURNAL", , $avp(cdr_frame));\n'
                    '    $avp(cdr_frame) := NULL;\n'
                )
                self.assertEqual(framed.count(v2_emit), 1)
                self.assertEqual(
                    framed.removeprefix(marker).replace(
                        v2_emit, '    raise_event("E_LUMINOR_CDR_JOURNAL", , $avp(cdr_row));\n', 1),
                    legacy,
                )
                simulation = self.invoke(directory, ["--simulate", "pbx", "7000"], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(simulation.returncode, 0, simulation.stderr)
                proof = json.loads(simulation.stdout)
                self.assertEqual(proof["artifact_sha256"], sha256(framed.encode("utf-8")).hexdigest())
                self.assertEqual(proof["selected"]["outbound"], "operator_a")

    def test_invalid_cdr_journal_format_cannot_compile_or_simulate(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        for value in (None, [], "V2", "v3", 2):
            with self.subTest(value=value), TemporaryDirectory() as directory:
                profile["observability"] = {"level": "essential", "cdr_journal_format": value}
                result, artifact = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIsNone(artifact)
                preview = self.invoke(directory, ["--simulate", "pbx", "7000"], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(preview.returncode, 1, preview.stderr)
                self.assertIn("observability.cdr_journal_format", preview.stdout + preview.stderr)

    def test_standard_routing_provenance_is_explicit_and_simulator_shares_artifact(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["observability"] = {"level": "standard"}
        result, legacy = self.compile([], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        profile["observability"]["routing_journal_format"] = "r1"
        result, explicit = self.compile([], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(explicit, legacy)
        for journal_format in ("v1", "v2"):
            with self.subTest(cdr_journal_format=journal_format), TemporaryDirectory() as directory:
                profile["observability"].update(routing_journal_format="r2", cdr_journal_format=journal_format)
                result, artifact = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertTrue(artifact.startswith("# luminor-requires: routing-provenance-v2\n"))
                self.assertEqual(artifact.count('"r2|fixture-node|'), 1)
                self.assertNotIn('"r1|fixture-node|', artifact)
                source_hash = sha256(json.dumps(profile).encode("utf-8")).hexdigest()
                self.assertIn(f'$var(trace_egress)|{source_hash}");', artifact)
                self.assertEqual(artifact.count('    subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", "flatstore:/var/lib/luminor/routing.log");'), 1)
                self.assertEqual('cdr-journal-frame-v2' in artifact, journal_format == "v2")
                result = self.invoke(directory, ["--simulate", "pbx", "7000"], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual(json.loads(result.stdout)["artifact_sha256"], sha256(artifact.encode("utf-8")).hexdigest())

    def test_routing_provenance_rejects_invalid_or_essential_format(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        for level, value in (("standard", None), ("standard", []), ("standard", "R2"),
                             ("standard", "r4"), ("standard", 2), ("essential", "r2"), ("essential", "r3")):
            with self.subTest(level=level, routing_journal_format=value):
                profile["observability"] = {"level": level, "routing_journal_format": value}
                result, artifact = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 1)
                self.assertIsNone(artifact)
                self.assertIn("observability.routing_journal_format", result.stderr)

        profile["observability"] = {"level": "standard", "routing_journal_format": "r2"}
        result, artifact = self.compile(OPTIONS + ["--cdr-journal", "/run/luminor/cdr.log",
                                                 "--routing-trace", "--routing-trace-provenance"],
                                        profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 1)
        self.assertIsNone(artifact)
        self.assertIn("cannot combine a declared profile with instrumentation options", result.stderr)

    def test_standard_r3_records_existing_successful_admission_once(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["trunks"][0]["max_sessions"] = 2
        profile["global_max_caps"] = 3
        profile["observability"] = {"level": "standard", "routing_journal_format": "r2", "routing_admission": True}
        result, legacy = self.compile([], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        profile["observability"]["routing_journal_format"] = "r3"
        result, artifact = self.compile([], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("trace_admissions", legacy)
        self.assertIn("# luminor-requires: routing-evaluation-v3\n", artifact)
        self.assertIn("# luminor-requires: routing-provenance-v2\n", artifact)
        self.assertIn("$var(cdr_attempt) == 1", artifact)
        self.assertIn("$b2b_logic.ctx(trace_admissions) = $var(trace_admissions);", artifact)
        checks = ('rl_check("luminor_global_ingress", 3, "SBT")', "b2b_reserve_session(0, 2)")
        for check in checks:
            self.assertEqual(legacy.count(check), 1)
            self.assertEqual(artifact.count(check), 1)
        self.assertIn("rate:global", artifact)
        self.assertIn("session:trunk", artifact)
        for row in ('"r3|fixture-node|', '"r2|fixture-node|', '"a1|fixture-node|'):
            self.assertEqual(artifact.count(row), 1)
        self.assertEqual(artifact.count('raise_event("E_LUMINOR_ROUTING_ATTEMPT", , $avp(trace_attempt_row));'), 1)
        with TemporaryDirectory() as directory:
            result = self.invoke(directory, ["--simulate", "pbx", "7000"], profile, OBSERVABILITY_RUNTIME)
            self.assertEqual(result.returncode, 0, result.stderr)
            simulation = json.loads(result.stdout)
            self.assertEqual(simulation["selected"]["outbound"], "operator_a")
            self.assertEqual(simulation["artifact_sha256"], sha256(artifact.encode("utf-8")).hexdigest())

    def test_standard_r2_can_enable_admission_without_replacing_attempts(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["trunks"][0]["max_sessions"] = 1
        policy = profile["observability"] = {"level": "standard", "routing_journal_format": "r2"}
        result, baseline = self.compile([], profile, OBSERVABILITY_RUNTIME)
        self.assertEqual(result.returncode, 0, result.stderr)
        for admission in (False, True):
            policy["routing_admission"] = admission
            result, artifact = self.compile([], profile, OBSERVABILITY_RUNTIME)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('"r2|fixture-node|', artifact)
            if not admission:
                source_hash = lambda value: sha256(json.dumps(value).encode("utf-8")).hexdigest()
                original = dict(profile, observability={"level": "standard", "routing_journal_format": "r2"})
                self.assertEqual(artifact.replace(source_hash(profile), source_hash(original)), baseline)
                continue
            self.assertIn("# luminor-requires: routing-admission-a1", artifact)
            self.assertIn('"a1|fixture-node|', artifact)
            self.assertIn('route(luminor_routing_admission, "session", "trunk", "reservation_denied");', artifact)
            self.assertEqual(artifact.count('subscribe_event("E_LUMINOR_ROUTING_ADMISSION", '
                                            '"flatstore:/var/lib/luminor/routing.log");'), 1)
            with TemporaryDirectory() as directory:
                simulated = self.invoke(directory, ["--simulate", "pbx", "7000"], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(simulated.returncode, 0, simulated.stderr)
                self.assertEqual(json.loads(simulated.stdout)["artifact_sha256"],
                                 sha256(artifact.encode("utf-8")).hexdigest())

    def test_routing_admission_rejects_invalid_policies(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        for level, format, value in (("standard", "r2", None), ("standard", "r2", "true"),
                                     ("standard", "r2", 1), ("standard", "r1", True),
                                     ("essential", "r1", True)):
            with self.subTest(level=level, format=format, value=value):
                profile["observability"] = {"level": level, "routing_journal_format": format,
                                            "routing_admission": value}
                result, artifact = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 1)
                self.assertIsNone(artifact)
                self.assertIn("observability.routing_admission", result.stderr)

    def test_observability_rejects_invalid_policies_without_an_artifact(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        for policy in (None, [], {}, {"level": "diagnostic"}, {"level": []},
                       {"level": "standard", "routing_journal": "/tmp/injected.log"},
                       {"level": "standard", "sip_ladder_trunks": "pbx"},
                       {"level": "standard", "sip_ladder_trunks": [{}]},
                       {"level": "standard", "sip_ladder_trunks": ["pbx", "pbx"]},
                       {"level": "standard", "sip_ladder_trunks": ["missing"]},
                       {"level": "standard", "sip_ladder_trunks": ["operator_a"]},
                       {"level": "essential", "sip_ladder_trunks": ["pbx"]}):
            with self.subTest(policy=policy):
                profile["observability"] = policy
                result, artifact = self.compile([], profile, OBSERVABILITY_RUNTIME)
                self.assertEqual(result.returncode, 1, result.stderr)
                self.assertIsNone(artifact)

    def test_observability_requires_complete_trusted_runtime(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["observability"] = {"level": "standard"}
        for key in OBSERVABILITY_RUNTIME:
            with self.subTest(missing=key):
                runtime = OBSERVABILITY_RUNTIME.copy()
                runtime.pop(key)
                result, artifact = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 69, result.stderr)
                self.assertIsNone(artifact)

    def test_observability_runtime_rejects_reserved_or_oversized_paths(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["observability"] = {"level": "standard"}
        for key, value in (("CDR_SOCKET", "/var/lib/luminor/cdr.log.sealed"),
                           ("ROUTING_JOURNAL", "/var/lib/luminor/cdr.log.pending"),
                           ("CDR_JOURNAL", "/var/lib/luminor/" + "a" * 249),
                           ("NODE", "fixture node")):
            with self.subTest(key=key, value=value):
                runtime = dict(OBSERVABILITY_RUNTIME)
                runtime["LUMINOR_OBSERVABILITY_" + key] = value
                result, artifact = self.compile([], profile, runtime)
                self.assertEqual(result.returncode, 69, result.stderr)
                self.assertIsNone(artifact)

    def test_observability_rejects_legacy_telemetry_options(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["observability"] = {"level": "standard", "sip_ladder_trunks": ["pbx"]}
        for options in (OPTIONS, [*OPTIONS, "--cdr-journal", "/var/lib/luminor/legacy.log", "--routing-trace"],
                        [*OPTIONS, "--sip-ladder-trunk", "pbx"]):
            with self.subTest(options=options):
                result, artifact = self.compile(options, profile, OBSERVABILITY_RUNTIME)
                self.assertNotEqual(result.returncode, 0, result.stderr)
                self.assertIsNone(artifact)

    def test_opt_in(self):
        default, baseline = self.compile([])
        self.assertEqual(default.returncode, 0, default.stderr)
        self.assertNotIn("E_LUMINOR_P7_CDR", baseline)
        self.assertNotIn("event_datagram.so", baseline)
        enabled, candidate = self.compile(OPTIONS)
        self.assertEqual(enabled.returncode, 0, enabled.stderr)
        self.assertIn('subscribe_event("E_LUMINOR_P7_CDR", "unix:/run/luminor/cdr.sock")', candidate)
        self.assertEqual(candidate.count('loadmodule "cfgutils.so"'), 1)
        self.assertEqual(candidate.count("local_route {"), 1)
        self.assertIn('t_on_reply("luminor_cdr_reply")', candidate)
        self.assertNotIn('loadmodule "tracer.so"', candidate)

    def test_sip_ladder_requires_cdr_and_a_configured_ingress(self):
        for options in (["--sip-ladder-trunk", "pbx"], [*OPTIONS, "--sip-ladder-trunk", "operator_a"],
                        [*OPTIONS, "--sip-ladder-trunk", "missing"]):
            result, artifact = self.compile(options)
            self.assertNotEqual(result.returncode, 0, result.stderr)
            self.assertIsNone(artifact)

    def test_sip_ladder_shares_identity_without_suppressing_the_first_cdr(self):
        result, config = self.compile([*OPTIONS, "--sip-ladder-trunk", "pbx", "--sip-ladder-trunk", "pbx"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(config.count("socket=hep_udp:127.0.0.1:9061"), 1)
        self.assertEqual(config.count('trace("luminor_ladder", "b", "sip", , , $var(ladder_correlation))'), 1)
        self.assertLess(config.index("# END destination policy"), config.index("$b2b_logic.ctx(ladder_call) ="))
        self.assertLess(config.index("$b2b_logic.ctx(ladder_call) ="), config.index('b2b_init_request("top hiding")'))
        self.assertRegex(config, r'(?s)\$var\(cdr_call\) == NULL\).*?\$var\(cdr_call\) = \$b2b_logic.ctx\(ladder_call\);.*?cdr\.started')

    def test_journal_precedes_the_datagram_and_requires_distinct_local_path(self):
        result, artifact = self.compile([*OPTIONS, "--cdr-journal", "/var/lib/luminor/cdr.log"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('modparam("event_flatstore", "file_permissions", "640")', artifact)
        self.assertIn('modparam("event_flatstore", "suppress_event_name", 1)', artifact)
        self.assertLess(artifact.index('raise_event("E_LUMINOR_CDR_JOURNAL"'),
                        artifact.index('raise_event("E_LUMINOR_P7_CDR"'))
        for options in (["--cdr-journal", "/tmp/cdr.log"], [*OPTIONS, "--cdr-journal", OPTIONS[-1]],
                        [*OPTIONS, "--cdr-journal", "/tmp/../cdr.log"]):
            result, artifact = self.compile(options)
            self.assertNotEqual(result.returncode, 0)
            self.assertIsNone(artifact)

    def test_custom_policy_records_mapped_replies_and_native_media_guards(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        for trunk in profile["trunks"]:
            trunk.update(transport="tls", port=5061)
        profile["tls"] = {"certificate": "/tmp/cert.pem", "private_key": "/tmp/key.pem",
                          "ingress_ca": "/tmp/ca.pem", "egress_ca": "/tmp/ca.pem"}
        profile["response_code_map"] = {"503": 502}
        profile["media_profiles"] = {"secure": {"caller": "rtp", "callee": "sdes", "allowed_codecs": ["PCMA"]}}
        profile["routes"][0]["media_profile"] = "secure"
        result, artifact = self.compile(OPTIONS, profile)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(artifact, r'route\(luminor_cdr_policy_final, 502\);\s+b2b_handle_reply\("map-502"\);')
        for transport in ("sdes", "rtp"):
            self.assertRegex(artifact, rf'if \(b2b_has_valid_{transport}\(\)\) .+?\n'
                                       rf'\s+else .+?488.+?\n\s+b2b_handle_reply\("require-{transport}-answer"\);')

    def test_routing_trace_has_a_separate_journal_and_retry_hook(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["routes"][0] = {"inbound": "pbx", "route_group": "carriers", "number": "7000"}
        profile["route_groups"] = {"carriers": {
            "strategy": "least_cost", "currency": "BRL", "failover": {"retries": 1, "responses": [503]},
            "members": [{"trunk": f"operator_{name}", "priority": i, "cost_micros_per_minute": i}
                        for i, name in enumerate(("a", "b"), 1)],
        }}
        options = [*OPTIONS, "--cdr-journal", "/var/lib/luminor/cdr.log"]
        result, default = self.compile(options, profile)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("E_LUMINOR_ROUTING_ATTEMPT", default)
        result, artifact = self.compile([*options, "--routing-trace"], profile)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", "flatstore:/var/lib/luminor/cdr.log.routing")', artifact)
        setup, callback = artifact.split("route[luminor_failover_reply]", 1)
        self.assertNotIn("ctx(trace_retry) = $rs;", setup)
        self.assertIn("ctx(trace_retry) = $rs;", callback)
        explicit = [*options, "--routing-trace-journal", "/srv/routing/events"]
        result, artifact = self.compile([*explicit, "--routing-trace"], profile)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn('subscribe_event("E_LUMINOR_ROUTING_ATTEMPT", "flatstore:/srv/routing/events")', artifact)
        for invalid in (explicit, *([*options, "--routing-trace", "--routing-trace-journal", path]
                                    for path in ("/var/lib/luminor/cdr.log", "/var/lib/luminor/cdr.log.sealed",
                                                 "/srv/../routing/events"))):
            with self.subTest(options=invalid):
                result, artifact = self.compile(invalid, profile)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(artifact)
        result, artifact = self.compile([*OPTIONS, "--routing-trace"], profile)
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(artifact)

    def test_partial_and_invalid_settings_leave_no_artifact(self):
        for options in (OPTIONS[:2], [*OPTIONS[:-1], "../cdr.sock"], [*OPTIONS[:-1], "/run/../cdr.sock"],
                        [*OPTIONS[:-1], "/run/" + "s" * 103], [*OPTIONS[:-1], '/run/"socket'],
                        [*OPTIONS[:3], "0" * 31, *OPTIONS[4:]], [OPTIONS[0], "node\nname", *OPTIONS[2:]]):
            with self.subTest(options=options):
                result, artifact = self.compile(options)
                self.assertNotEqual(result.returncode, 0)
                self.assertIsNone(artifact)

    def test_routing_admission_requires_an_explicit_journal_and_preserves_sip_replies(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["trunks"][0]["max_sessions"] = 2
        profile["global_max_caps"] = 3
        profile["routes"][0] = {"inbound": "pbx", "route_group": "carriers", "number": "7000"}
        profile["route_groups"] = {"carriers": {
            "strategy": "priority", "currency": "BRL", "max_sessions": 1,
            "members": [{"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10}],
        }}
        common = [*OPTIONS, "--cdr-journal", "/var/lib/luminor/cdr.log", "--routing-trace"]
        result, baseline = self.compile(common, profile)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn("luminor_routing_admission", baseline)
        result, _ = self.compile([*common, "--routing-trace-admission"], profile)
        self.assertNotEqual(result.returncode, 0)
        result, candidate = self.compile([*common, "--routing-trace-journal", "/srv/trace/admission",
                                         "--routing-trace-admission"], profile)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertRegex(candidate, r't_reply\(503, "Route Group Session Capacity Unavailable"\);\s+'
                         r'route\(luminor_routing_admission, "session", "route_group", "quota_exhausted"\);')
        self.assertRegex(candidate, r't_reply\(503, "Trunk Session Capacity Unavailable"\);\s+'
                         r'route\(luminor_routing_admission, "session", "trunk", "reservation_denied"\);')
        self.assertIn('route(luminor_routing_admission, "rate", "global", "check_denied");', candidate)

    def test_unmatched_trace_instruments_only_the_destination_selector_fallback(self):
        options = [*OPTIONS, "--cdr-journal", "/var/lib/luminor/cdr.log", "--routing-trace",
                   "--routing-trace-journal", "/var/lib/luminor/routing.log"]
        result, _ = self.compile([*options, "--routing-trace-unmatched"])
        self.assertNotEqual(result.returncode, 0)
        result, baseline = self.compile([*options, "--routing-trace-admission"])
        self.assertEqual(result.returncode, 0, result.stderr)
        result, candidate = self.compile([*options, "--routing-trace-admission", "--routing-trace-unmatched"])
        self.assertEqual(result.returncode, 0, result.stderr)
        definition = candidate.index("\nroute[luminor_routing_unmatched]")
        setup = candidate[:definition]
        self.assertEqual(setup.count("route(luminor_routing_unmatched);"), 1)
        self.assertRegex(setup, r'else \{\s*send_reply\(404, "Unknown Trunk Destination"\);\s*'
                         r'route\(luminor_routing_unmatched\);\s*exit;')
        self.assertEqual(candidate.count('send_reply(404, "Unknown Trunk Destination")'),
                         baseline.count('send_reply(404, "Unknown Trunk Destination")'))

    def test_availability_trace_only_observes_existing_probe_refusals(self):
        profile = json.loads(PROFILE.read_text(encoding="utf-8"))
        profile["trunk_probes"] = {"interval": 5, "trunks": ["operator_a"]}
        profile["routes"] = [{"inbound": "pbx", "route_group": "carriers", "prefix": "70"}]
        member = {"trunk": "operator_a", "priority": 1, "cost_micros_per_minute": 10}
        group = {"currency": "BRL", "members": [member]}
        profile["route_groups"] = {"carriers": group}
        options = [*OPTIONS, "--cdr-journal", "/srv/cdr/events", "--routing-trace",
                   "--routing-trace-journal", "/srv/cdr/routing"]
        opt = "--routing-trace-availability"
        result, artifact = self.compile([*options, opt], profile)
        self.assertNotEqual(result.returncode, 0)
        self.assertIsNone(artifact)
        options += ["--routing-trace-admission"]
        for strategy in ("priority", "weighted", "least_cost"):
            with self.subTest(strategy=strategy):
                group.update(strategy=strategy, availability="probe")
                if strategy == "weighted":
                    member["weight"] = 1
                else:
                    member.pop("weight", None)
                if strategy == "least_cost":
                    member["tariffs"] = [{"prefix": "70", "cost_micros_per_minute": 5,
                                          "valid_from": "2020-01-01T00:00:00Z", "valid_until": "2037-01-01T00:00:00Z"}]
                result, baseline = self.compile(options, profile)
                self.assertEqual(result.returncode, 0, result.stderr)
                result, candidate = self.compile([*options, opt], profile)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn("luminor_routing_unavailable", baseline)
                self.assertRegex(candidate, r'send_reply\(503, "No Healthy Trunk"\);\s+'
                                 r'route\(luminor_routing_unavailable, "legacy-1", "carriers"\);\s*exit;')
                self.assertIn("unavailable-v1:$param(1):$param(2):", candidate)
                self.assertIn("|$param(1)|$param(2)|routing|route_group|no_healthy_trunk|503", candidate)
                group["availability"] = "static"
                result, static = self.compile([*options, opt], profile)
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertNotIn('route(luminor_routing_unavailable,', static)


if __name__ == "__main__":
    unittest.main()
