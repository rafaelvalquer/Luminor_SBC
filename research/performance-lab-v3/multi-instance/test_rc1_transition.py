import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

if sys.platform == "win32":
    raise unittest.SkipTest("o diário RC.1 usa flock e fsync de diretórios no Linux")

from rc1_transition import Transition


OLD, NEW = "a" * 64, "b" * 64


class Backend:
    def __init__(self, path):
        self.path = path
        self.current = OLD
        self.running = True
        self.admitting = True
        self.fail_start = False
        self.rejected = None
        self.shared_ports_overlap = False
        self.interrupt_open = False
        self.busy = False

    def selected(self):
        return self.current

    def validate(self, revision):
        if revision not in (OLD, NEW):
            raise ValueError("revisão desconhecida")

    def preflight(self, previous, target):
        if previous != self.current or not self.admitting:
            raise RuntimeError("preflight sem controle aberto")
        return self.rejected

    def intent(self, effect, revision):
        files = list((self.path / "transitions").glob("*.json"))
        journal = json.loads(files[-1].read_bytes())
        if journal["events"][-1] != {"effect": effect, "generation": revision, "confirmed": False}:
            raise ValueError("efeito sem intenção durável")

    def quiesce(self, revision):
        self.intent("quiesce", revision)
        self.admitting = False
        if self.busy:
            raise RuntimeError("sessão ainda ativa")
        return {"sessions": 0}

    def stop(self, revision):
        self.intent("stop", revision)
        if self.admitting or self.busy:
            raise ValueError("mídia parada sem drenagem")
        self.running = False
        return {"stopped": True}

    def select(self, revision):
        self.intent("select", revision)
        if self.running:
            raise ValueError("mudança de ponteiro com unidade ativa")
        self.current = revision
        return {"selected": revision}

    def start_closed(self, revision):
        self.intent("start_closed", revision)
        if self.shared_ports_overlap:
            raise RuntimeError("pools RTP colidem com a faixa efêmera")
        self.running = True
        if self.fail_start and revision == NEW:
            raise RuntimeError("um set NG não respondeu")
        return {"closed": True}

    def open(self, revision):
        self.intent("open", revision)
        if not self.running or revision != self.current:
            raise ValueError("abertura com geração errada")
        self.admitting = True
        if self.interrupt_open and revision == NEW:
            raise KeyboardInterrupt()
        return {"open": True}


class TransitionTest(unittest.TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.path = Path(directory)
        self.backend = Backend(self.path)
        self.transition = Transition(self.path, self.backend)

    def test_switch_confirms_intent_before_every_effect(self):
        result = self.transition.switch(NEW)
        self.assertEqual(result["status"], "applied")
        self.assertEqual([e["effect"] for e in result["events"]],
                         ["quiesce", "stop", "select", "start_closed", "open"])
        self.assertTrue(all(e["confirmed"] for e in result["events"]))
        self.assertTrue(self.backend.admitting)
        self.assertEqual(self.backend.current, NEW)

    def test_preflight_rejects_without_closing_and_retains_terminal_receipt(self):
        self.backend.rejected = {"reason": "rtp_ephemeral_overlap"}
        report = self.transition.switch(NEW, deployment_id=12, expected_generation=OLD)
        self.assertEqual(report["status"], "rejected")
        self.assertEqual(report["events"], [])
        self.assertEqual(report["preflight"], self.backend.rejected)
        self.assertEqual(self.transition.receipt(12), report)
        self.assertTrue(self.backend.running)
        self.assertTrue(self.backend.admitting)
        self.assertEqual(self.backend.current, OLD)
        self.assertIsNone(self.transition.pending())
        self.backend.rejected = None
        self.assertEqual(self.transition.switch(NEW, deployment_id=13, expected_generation=OLD)["status"], "applied")

    def test_failed_readiness_restores_the_closed_control_then_opens_it(self):
        self.backend.fail_start = True
        result = self.transition.switch(NEW)
        self.assertEqual(result["status"], "restored")
        failed = [e for e in result["events"] if not e["confirmed"]]
        self.assertEqual(failed, [{"effect": "start_closed", "generation": NEW, "confirmed": False}])
        self.assertEqual(result["events"][-1]["effect"], "open")
        self.assertTrue(self.backend.admitting)
        self.assertEqual(self.backend.current, OLD)

    def test_late_shared_collision_defers_recovery_until_original_can_start(self):
        self.backend.shared_ports_overlap = True
        with self.assertRaisesRegex(RuntimeError, "faixa efêmera"):
            self.transition.switch(NEW, deployment_id=12, expected_generation=OLD)
        self.assertEqual(self.backend.current, OLD)
        self.assertFalse(self.backend.running)
        self.assertFalse(self.backend.admitting)
        self.assertEqual(self.transition.receipt(12)["status"], "pending")
        self.backend.shared_ports_overlap = False
        report = self.transition.recover(deployment_id=12, expected_pair=(OLD, NEW))
        self.assertEqual(report["status"], "restored")
        self.assertTrue(self.backend.running)
        self.assertTrue(self.backend.admitting)

    def test_recovery_requires_drain_after_interruption_with_admission_open(self):
        self.backend.interrupt_open = True
        with self.assertRaises(KeyboardInterrupt):
            self.transition.switch(NEW)
        self.assertTrue(self.backend.admitting)
        with self.assertRaisesRegex(RuntimeError, "pendente"):
            self.transition.switch(OLD)
        self.backend.busy = True
        with self.assertRaisesRegex(RuntimeError, "sessão ainda ativa"):
            self.transition.recover()
        self.assertTrue(self.backend.running)
        self.assertFalse(self.backend.admitting)
        self.assertEqual(self.backend.current, NEW)
        self.backend.busy = False
        result = self.transition.recover()
        self.assertEqual(result["status"], "restored")
        self.assertTrue(self.backend.admitting)
        self.assertEqual(self.backend.current, OLD)

    def test_initial_drain_failure_preserves_running_generation(self):
        self.backend.busy = True
        with self.assertRaisesRegex(RuntimeError, "antes da parada"):
            self.transition.switch(NEW)
        self.assertTrue(self.backend.running)
        self.assertEqual(self.backend.current, OLD)
        journal, = self.path.joinpath("transitions").glob("*.json")
        self.assertEqual([e["effect"] for e in json.loads(journal.read_bytes())["events"]], ["quiesce"])

    def test_lock_recuses_a_parallel_controller(self):
        with self.transition.locked():
            with self.assertRaises(BlockingIOError):
                Transition(self.path, self.backend).switch(NEW)

    def test_bound_deployment_refuses_a_stale_generation_before_stopping(self):
        with self.assertRaisesRegex(RuntimeError, "não corresponde à autorização"):
            self.transition.switch(NEW, deployment_id=12, expected_generation=NEW)
        self.assertTrue(self.backend.running)
        self.assertTrue(self.backend.admitting)
        self.assertFalse(list(self.path.joinpath("transitions").glob("*.json")))

    def test_bound_deployment_recovery_requires_exact_id_and_retains_receipt(self):
        self.backend.interrupt_open = True
        with self.assertRaises(KeyboardInterrupt):
            self.transition.switch(NEW, deployment_id=12, expected_generation=OLD)
        for wrong in (None, 13):
            with self.assertRaisesRegex(RuntimeError, "vinculado ao diário"):
                self.transition.recover(deployment_id=wrong)
        with self.assertRaisesRegex(RuntimeError, "divergem da autorização"):
            self.transition.recover(deployment_id=12, expected_pair=(NEW, OLD))
        self.assertTrue(self.backend.admitting)
        report = self.transition.recover(deployment_id=12, expected_pair=(OLD, NEW))
        self.assertEqual(report["status"], "restored")
        self.assertEqual(self.transition.receipt(12), report)
        with self.assertRaisesRegex(RuntimeError, "já registrado"):
            self.transition.switch(NEW, deployment_id=12, expected_generation=OLD)
