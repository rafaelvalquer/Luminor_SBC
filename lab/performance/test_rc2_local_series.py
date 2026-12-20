import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from rc2_routed_export import compare
from rc2_routed_series import run_local
from rc2_runner import LIBRARY


class LocalRc2SeriesTest(unittest.TestCase):
    def run_fixture(self, directory, ordered=True, *, complete=True, oom=0):
        legs = {name: {"fluxos": 2, "pacotes": 7500, "max_jitter_ms": 1, "audio_sha256": "audio",
                       "janelas_de_tom_validas": 750, "janelas_de_tom_total": 750}
                for name in ("g711_entrada", "g729_entrada", "g711_saida", "g729_saida")}
        output = {"hold": {
            "capture_complete": True, "uac_status": 0, "uas_status": 0, "calls": 2,
            "caps_configured": 2, "window_s": 60, "media_s": 75,
            "sip": {"completed": 2, "min_established": 2, "caps_observed": 2,
                    "cps_established_observed": 2, "window_start_ns": 0, "window_end_ns": 60 * 10**9,
                    "invite_200_ms": {"p99": 1}},
            "rtp": {"valid": True, "legs": legs, "pcap_sha256": "pcap"},
            "metrics": {
                "cgroup": {"memoria": {"delta_eventos": {"oom": oom}}},
                "sistema": {"frequencia_mediana_mhz": 3000},
                "processos": {"processos": [{
                    "nome": "rtpengine", "observado_em_toda_a_janela": True,
                    "equivalentes_de_nucleo_na_janela": 1, "rss_maximo_amostrado_bytes": 1000,
                }]},
            },
        }}
        proof = {
            "variant": "reference", "codec": "PCMA", "elf_sha256": LIBRARY["reference"],
            "ng_port": 22230, "sessions_after": 0, "cpu_affinity": [0, 1], "perfil_sip_sha256": "conf",
            "chains": [
                {"chain": "PCMA/8000 -> G729/8000", "num": 0, "packets": 7500,
                 "bytes": 7500 * 160, "samples": 7500 * 160},
                {"chain": "G729/8000 -> PCMA/8000", "num": 0, "packets": 7500,
                 "bytes": 7500 * 20, "samples": 7500 * 160},
            ] if complete else [],
        }
        closing = ["RC2 PROOF " + json.dumps(proof), "NG DRAINED", "TEARDOWN OK"]
        if not ordered:
            closing[0], closing[1] = closing[1], closing[0]

        def process(_, *, stdin, stdout, stderr):
            child = MagicMock()
            child.__enter__.return_value = child
            child.stdin = io.BytesIO()
            child.poll.return_value = 0

            def wait(timeout):
                self.assertEqual(child.stdin.getvalue(), b"bundle\n")
                stdout.write(("\n".join([json.dumps(output), *closing]) + "\n").encode("ascii"))
                return 0

            child.wait.side_effect = wait
            return child

        with (
            patch("rc2_routed_series.command", return_value=(["ssh"], "bundle")),
            patch("rc2_routed_series.hold_plan", return_value=SimpleNamespace(runtime_s=360,
                                                                             scope="concorrencia_exploratoria")),
            patch("rc2_routed_series.subprocess.Popen", side_effect=process),
        ):
            run_local("0123456789ab", directory, 2, 2, 60, b"index",
                      SimpleNamespace(variant="reference", codec="PCMA"))

    def test_local_record_requires_proof_before_teardown(self):
        with TemporaryDirectory() as directory:
            path = Path(directory)
            self.run_fixture(path, ordered=True)
            result = json.loads((path / "hold-2-2-60.json").read_bytes())
            self.assertTrue(result["quality_valid"])
            self.assertEqual(result["topologia"], "local-bridge")
            self.assertEqual(result["sessions_after"], 0)
        with TemporaryDirectory() as directory:
            path = Path(directory)
            with self.assertRaisesRegex(RuntimeError, "prova completa"):
                self.run_fixture(path, ordered=False)
            self.assertTrue((path / "hold-2-2-60.provisorio.json").is_file())
            self.assertFalse((path / "hold-2-2-60.json").exists())


    def test_invalid_ng_or_oom_does_not_create_a_final_report(self):
        for case in ({"complete": False}, {"oom": 1}):
            with self.subTest(case=case), TemporaryDirectory() as directory:
                path = Path(directory)
                with self.assertRaises(ValueError):
                    self.run_fixture(path, **case)
                self.assertTrue((path / "hold-2-2-60.provisorio.json").is_file())
                self.assertFalse((path / "hold-2-2-60.json").exists())

    def test_local_export_requires_runtime_index_even_when_rounds_look_valid(self):
        rounds = [Path(f"round-{n}") for n in range(4)]
        with (
            patch("rc2_routed_export.row_from_report", return_value={"sha256_indice_runtime_no_executor": None}),
            patch("rc2_routed_export.runtime_index", return_value=b"paired runtime"),
        ):
            with self.assertRaisesRegex(ValueError, "Índice no executor"):
                compare(rounds, Path("runtime.json"), 2, 2, 60, "PCMA", "hostinger", local=True)
