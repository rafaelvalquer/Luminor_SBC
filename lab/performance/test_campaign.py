import copy
import json
from pathlib import Path
import tempfile
import unittest
from uuid import uuid4

import campaign
from routed_calibration import RUNTIME_FILES, runtime_index
from verify_routed_pcma import in_rtp_order


class CampaignTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        proof = self.root / "fixture.txt"
        proof.write_text("fixture exclusiva do teste\n", encoding="utf-8")
        artifact = {"arquivo": proof.name, "sha256": campaign.digest(proof)}
        checks = dict.fromkeys(campaign.ZERO_CHECKS, 0)
        self.row = dict(
            id=str(uuid4()), escopo="capacidade", commit="a" * 40,
            maquina="hostinger", perfil="bridge-userspace", cpus=4, engine="nao-aplicavel",
            inicio_utc="2026-12-15T18:00:00+00:00", fim_utc="2026-12-15T18:01:00+00:00",
            comparabilidade_sha256="b" * 64, tem_midia=True, tem_cdr=False, tem_transcoding=False,
            runtime_verificado=True, modo_confirmado=True, gerador_externo=True,
            gerador_qualificado=True, captura_integra=True, rede_qualificada=True,
            drenagem_confirmada=True, eixo="concorrencia", fase="descoberta", janela_s=60, carga=100,
            evidencias=dict.fromkeys(
                ("sip", "modo", "host", "gerador", "drenagem", "manifesto_runtime", "audio", "rtp"), artifact),
            metricas=dict(checks, tentativas=1000, estabelecidas=999, p99_roteamento_ms=5,
                          sessoes_estabelecidas_min=100, memoria_estavel=True),
        )

        self.seal(self.row)

    def seal(self, row):
        keys = ("id", "inicio_utc", "fim_utc", "janela_s", "carga", "fase", *campaign.IDENTITY)
        data = {key: row[key] for key in keys}
        data["sha256"] = {k: v["sha256"] for k, v in row["evidencias"].items() if k != "manifesto_rodada"}
        path = self.root / f"{row['id']}.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        row["evidencias"]["manifesto_rodada"] = {"arquivo": path.name, "sha256": campaign.digest(path)}

    def test_threshold_and_failure_attribution(self):
        self.assertEqual(campaign.assess(self.row, self.root)[0], "PASS")
        self.row["metricas"]["estabelecidas"] = 998
        self.assertEqual(campaign.assess(self.row, self.root)[0], "INVALID")
        self.row["origem_falha"] = "sbc"
        self.assertEqual(campaign.assess(self.row, self.root)[0], "FAIL")
        self.row["gerador_externo"] = False
        self.assertEqual(campaign.assess(self.row, self.root)[0], "INVALID")

    def test_missing_and_mutated_evidence(self):
        artifact = copy.deepcopy(self.row["evidencias"]["sip"])
        self.row["evidencias"]["sip"] = {"arquivo": "../fixture.txt", "sha256": artifact["sha256"]}
        self.assertEqual(campaign.assess(self.row, self.root)[0], "INVALID")
        self.row["evidencias"]["sip"] = artifact
        (self.root / "fixture.txt").write_text("alteração", encoding="utf-8")
        self.assertEqual(campaign.assess(self.row, self.root)[0], "INVALID")

    def test_pilot_and_invalidation_export(self):
        self.row["escopo"] = "funcional"
        self.assertEqual(campaign.assess(self.row, self.root)[0], "PRELIMINAR")
        out = self.root / "export"
        campaign.evaluate(self.root, [self.row], out, [self.row["id"]])
        self.assertEqual(json.loads((out / "resultados.json").read_text(encoding="utf-8"))[0]["resultado"],
                         "INVALID")
        self.assertEqual(json.loads((out / "limites.json").read_text(encoding="utf-8")), [])

    def test_duplicate_capture_and_incomplete_identity(self):
        other = copy.deepcopy(self.row)
        other["id"] = str(uuid4())
        self.assertEqual(campaign.assess(other, self.root)[0], "INVALID")
        self.seal(other)
        self.assertEqual(campaign.assess(other, self.root)[0], "PASS")
        out = self.root / "dupes"
        campaign.evaluate(self.root, [self.row, other], out, [])
        self.assertEqual(json.loads((out / "limites.json").read_text(encoding="utf-8")), [])
        self.row["engine"] = []
        self.assertEqual(campaign.assess(self.row, self.root)[0], "INVALID")

    def test_malformed_input_leaves_no_partial_export(self):
        out = self.root / "unset"
        with self.assertRaises(ValueError):
            campaign.evaluate(self.root, [self.row, None], out, [])
        self.assertFalse(out.exists())

    def test_sustained_and_recommended_require_separate_evidence(self):
        base = dict.fromkeys(campaign.IDENTITY, "test")
        base.update(eixo="caps", resultado="PASS")
        sustained = [dict(base, fase="sustentacao", carga=100) for _ in range(3)]
        green = [dict(base, fase="margem", carga=80) for _ in range(3)]
        self.assertIsNone(campaign.limits(sustained)[0]["recomendado_validado"])
        self.assertEqual(campaign.limits(sustained + green)[0]["recomendado_validado"], 80)

    def test_runtime_index_rejects_paths_outside_prepared_candidate(self):
        path = self.root / "index.json"
        manifest = {"diretorio": "/etc", "sha256": dict.fromkeys(RUNTIME_FILES, "a" * 64)}
        path.write_text(json.dumps(manifest), encoding="utf-8")
        with self.assertRaises(ValueError):
            runtime_index(path)
        manifest["diretorio"] = "/var/tmp/luminor-candidate-9ce3c17.abcd/runtime.ABCD"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        self.assertIn(b"bin/opensips", runtime_index(path))

    def test_rtp_order_handles_arrival_inversion_and_timestamp_wrap(self):
        arrival = {0: (64, b"b"), 65535: ((1 << 32) - 96, b"a"), 1: (224, b"c")}
        self.assertEqual(in_rtp_order(arrival), [65535, 0, 1])

    def test_ramp_plan_and_refinement(self):
        settings = campaign.read_json(campaign.HERE / "matrix.json")
        profile = dict(settings["classes"]["bridge"], nome="bridge-userspace")
        plan = campaign.plan(settings, profile, "hostinger", "concorrencia", 4, 80)
        self.assertEqual(plan["degraus"], [50, 80])
        result = campaign.suggest(plan, [{"carga": 50, "resultado": "PASS"},
                                         {"carga": 80, "resultado": "FAIL"}])
        self.assertEqual(result, {"acao": "refinamento", "carga": 65})


if __name__ == "__main__":
    unittest.main()
