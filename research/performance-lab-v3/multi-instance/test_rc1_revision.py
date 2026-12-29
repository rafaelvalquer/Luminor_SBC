import json
from pathlib import Path
import runpy
import sys
import unittest

from bridge_config import ENGAGE, INIT, SOCKET
from rc1_admission import CFGUTILS, FIRST_CHECK, INIT_CLOSED, TRANSACTION_GATE, WITNESS
from rc1_revision import ENGINE_INPUTS, MARKER, digest_bytes, seal_revision, verify_effective_config, verify_revision


class RC1RevisionTest(unittest.TestCase):
    profile = b'{"schema_version":1}\n'
    base = "\n".join((SOCKET, "    # END ingress policy", "    # END destination policy", ENGAGE, INIT, "")).encode()
    cpus = [16, 18, 20, 22]
    hashes = {key: "a" * 64 for key in ENGINE_INPUTS}

    def test_seal_is_stable_and_keeps_the_observed_ng_topology(self):
        artifact, manifest = seal_revision(self.profile, self.base, self.cpus, self.hashes, cdr_nice=5)
        self.assertTrue(artifact.startswith(MARKER))
        self.assertEqual(
            seal_revision(self.profile, self.base, self.cpus, dict(reversed(tuple(self.hashes.items()))), cdr_nice=5),
            (artifact, manifest),
        )
        media = json.loads(manifest)["media"]
        self.assertEqual([d["ng_port"] for d in media["daemons"]], [22250, 22251, 22252, 22253])
        self.assertEqual([d["cpus"] for d in media["daemons"]], [[16], [18], [20], [22]])
        self.assertEqual(media["trunk_sets"], {f"pbx_{i}": 50 + i for i in range(4)})
        verify_revision(self.profile, self.base, artifact, manifest, digest_bytes(manifest),
                        self.cpus, self.hashes, cdr_nice=5)

    def test_rejects_edit_or_splice_even_if_the_new_manifest_has_a_valid_digest(self):
        artifact, manifest = seal_revision(self.profile, self.base, self.cpus, self.hashes, cdr_nice=5)
        swapped = manifest.replace(b'"ng_port":22253', b'"ng_port":22252')
        cases = (
            (self.profile, artifact.replace(b"22253", b"22252"), manifest, digest_bytes(manifest), self.cpus),
            (self.profile, artifact, swapped, digest_bytes(swapped), self.cpus),
            (self.profile, artifact, manifest, digest_bytes(swapped), self.cpus),
            (b"{}", artifact, manifest, digest_bytes(manifest), self.cpus),
            (self.profile, artifact, manifest, digest_bytes(manifest), [18, 16, 20, 22]),
        )
        for index, (profile, sip, layout, expected, cpus) in enumerate(cases):
            with self.subTest(index=index), self.assertRaises(ValueError):
                verify_revision(profile, self.base, sip, layout, expected, cpus, self.hashes, cdr_nice=5)

    def test_refuses_an_invalid_base_or_missing_component(self):
        for base, hashes in ((b"", self.hashes), (MARKER + self.base, self.hashes), (self.base, {})):
            with self.subTest(base=base), self.assertRaises(ValueError):
                seal_revision(self.profile, base, self.cpus, hashes, cdr_nice=5)

    def test_effective_artifact_allows_cdr_overlay_but_rejects_media_edit(self):
        sealed, _ = seal_revision(self.profile, self.base, self.cpus, self.hashes, cdr_nice=5)
        post_overlay = sealed + b'loadmodule "cfgutils.so"\n'
        verify_effective_config(sealed, post_overlay)
        for modified in (post_overlay.replace(b"22253", b"22252"), post_overlay[len(MARKER):]):
            with self.assertRaisesRegex(ValueError, "roteamento"):
                verify_effective_config(sealed, modified)

    def test_sealed_gate_survives_actual_cdr_overlay_and_rejects_tampering(self):
        repo = Path(__file__).resolve().parents[3]
        base = (repo / "engines/opensips/templates/p0.cfg").read_bytes()
        base = base.replace(b"\r\n", b"\n")
        module_hash = "b" * 64
        options = {"cdr_nice": 5, "admission_cfgutils_sha256": module_hash}
        sealed, manifest = seal_revision(self.profile, base, self.cpus, self.hashes, **options)
        self.assertEqual(json.loads(manifest)["admission"],
                         {"initial_state": "closed", "cfgutils_sha256": module_hash})
        self.assertNotIn(WITNESS.encode(), sealed)
        verify_revision(self.profile, base, sealed, manifest, digest_bytes(manifest), self.cpus, self.hashes, **options)
        with self.assertRaises(ValueError):
            verify_revision(self.profile, base, sealed, manifest, digest_bytes(manifest), self.cpus, self.hashes,
                            cdr_nice=5, admission_cfgutils_sha256="c" * 64)

        import_paths = sys.path.copy()
        try:
            compiler = runpy.run_path(str(repo / "engines/opensips/compile-trunks.py"))
        finally:
            sys.path[:] = import_paths
        config = compiler["enable_cdr_events"](sealed.decode(), "/tmp/evi.sock", "test", "0" * 32)
        self.assertEqual(config.count('loadmodule "cfgutils.so"'), 1)
        effective = config.replace('loadmodule "cfgutils.so"', f'loadmodule "{CFGUTILS}"')
        verify_effective_config(sealed, effective.encode())
        mutations = (
            effective.replace(INIT_CLOSED, INIT_CLOSED.replace("i:0", "i:1")),
            effective.replace(FIRST_CHECK, ""),
            effective.replace(TRANSACTION_GATE, ""),
            effective.replace(TRANSACTION_GATE, "").replace(FIRST_CHECK, TRANSACTION_GATE + FIRST_CHECK),
            effective.replace(TRANSACTION_GATE, TRANSACTION_GATE + "    exit;\n"),
            effective.replace(CFGUTILS, "/tmp/other/cfgutils.so"),
        )
        for index, changed in enumerate(mutations):
            with self.subTest(index=index), self.assertRaisesRegex(ValueError, "bloqueio"):
                verify_effective_config(sealed, changed.encode())

    def test_control_can_only_be_sealed_with_closed_admission(self):
        base = (Path(__file__).resolve().parents[3] / "engines/opensips/templates/p0.cfg").read_text().encode()
        with self.assertRaisesRegex(ValueError, "admissão fechada"):
            seal_revision(self.profile, base, self.cpus, self.hashes, cdr_nice=5, media_instances=1)
        options = {"cdr_nice": 5, "admission_cfgutils_sha256": "b" * 64}
        artifact, manifest = seal_revision(self.profile, base, self.cpus, self.hashes, media_instances=1, **options)
        media = json.loads(manifest)["media"]
        self.assertEqual(media["trunk_sets"], {f"pbx_{index}": 50 for index in range(4)})
        self.assertEqual(media["daemons"], [
            {"set_id": 50, "cpus": self.cpus, "ng_port": 22250, "port_min": 24000, "port_max": 31499},
        ])
        verify_revision(self.profile, base, artifact, manifest, digest_bytes(manifest), self.cpus, self.hashes,
                        media_instances=1, **options)
        with self.assertRaisesRegex(ValueError, "diverge"):
            verify_revision(self.profile, base, artifact, manifest, digest_bytes(manifest), self.cpus, self.hashes,
                            **options)

    def test_high_concurrency_seals_port_ranges_and_preserves_admission(self):
        base = (Path(__file__).resolve().parents[3] / "engines/opensips/templates/p0.cfg").read_text().encode()
        options = {"cdr_nice": 5, "admission_cfgutils_sha256": "b" * 64}
        for calls, first, last in ((2000, 22400, 32399), (2400, 19000, 31253)):
            with self.subTest(calls=calls):
                artifact, manifest = seal_revision(self.profile, base, self.cpus, self.hashes,
                                                   capacity_calls=calls, **options)
                plan = json.loads(manifest)
                self.assertEqual(plan["media"]["capacity_calls"], calls)
                self.assertEqual(plan["media"]["daemons"][0]["port_min"], first)
                self.assertEqual(plan["media"]["daemons"][-1]["port_max"], last)
                self.assertEqual(plan["admission"]["initial_state"], "closed")
                verify_revision(self.profile, base, artifact, manifest, digest_bytes(manifest), self.cpus, self.hashes,
                                capacity_calls=calls, **options)
            for changes in ({"cdr_nice": 0}, {"admission_cfgutils_sha256": None}, {"media_instances": 1}):
                with self.subTest(calls=calls, changes=changes), self.assertRaises(ValueError):
                    seal_revision(self.profile, base, self.cpus, self.hashes, capacity_calls=calls,
                                  **{**options, **changes})

    def test_c1640_seal_binds_the_expanded_pools_and_requires_closed_admission(self):
        base = (Path(__file__).resolve().parents[3] / "engines/opensips/templates/p0.cfg").read_text().encode()
        options = {"cdr_nice": 5, "admission_cfgutils_sha256": "b" * 64}
        artifact, manifest = seal_revision(self.profile, base, self.cpus, self.hashes,
                                           capacity_calls=1640, **options)
        plan = json.loads(manifest)
        self.assertEqual(plan["media"]["capacity_calls"], 1640)
        self.assertEqual(plan["media"]["daemons"][-1]["port_max"], 32207)
        verify_revision(self.profile, base, artifact, manifest, digest_bytes(manifest), self.cpus, self.hashes,
                        capacity_calls=1640, **options)
        with self.assertRaises(ValueError):
            verify_revision(self.profile, base, artifact, manifest, digest_bytes(manifest), self.cpus, self.hashes,
                            **options)
        with self.assertRaises(ValueError):
            seal_revision(self.profile, base, self.cpus, self.hashes, cdr_nice=5, capacity_calls=1640)
