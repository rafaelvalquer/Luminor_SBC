import unittest
from dataclasses import replace
from unittest.mock import patch

from verify_ng_deferred_cleanup import FRAME_COUNT, OwnershipError, mock_fixture, reconcile


class DeferredCleanupTest(unittest.TestCase):
    def setUp(self):
        self.backend, self.lease, self.terminal, self.survivor = mock_fixture()
        self.target = self.terminal.session

    def reconcile(self, **changes):
        params = dict(backend=self.backend, lease=self.lease, terminal=self.terminal,
                      survivor=self.survivor, media_start=1)
        return reconcile(**(params | changes))

    def test_deletes_exactly_one_and_replay_is_noop(self):
        self.assertEqual(self.reconcile(), "deleted")
        self.assertEqual(self.reconcile(media_start=1 + 2 * FRAME_COUNT), "already_absent")
        self.assertEqual(self.backend.deletes, [self.target])
        self.assertEqual(self.backend.query(self.survivor.call_id), self.survivor)
        self.assertEqual(self.backend.media_packets, 8 * FRAME_COUNT)

    def test_rejects_missing_terminal_confirmation_and_stale_revision(self):
        for terminal in (replace(self.terminal, caller_bye_200=False),
                         replace(self.terminal, callee_bye_200=False),
                         replace(self.terminal, revision=self.lease.revision + 1)):
            with self.subTest(terminal=terminal), self.assertRaisesRegex(OwnershipError, "terminal inválida"):
                self.reconcile(terminal=terminal)
        self.assertEqual(self.backend.deletes, [])

    def test_rejects_restart_or_unfrozen_admission(self):
        for lease in (replace(self.lease, daemon=replace(self.lease.daemon, start_ticks=101)),
                      replace(self.lease, admission_frozen=False)):
            self.backend.token = lease
            with self.subTest(lease=lease), self.assertRaisesRegex(OwnershipError, "autorização original"):
                self.reconcile()
        self.assertEqual(self.backend.deletes, [])

    def test_rejects_reused_call_id_even_when_the_tags_are_identical(self):
        self.backend.sessions[self.target.call_id] = replace(self.target, generation=self.target.generation + 1)
        with self.assertRaisesRegex(OwnershipError, "identidade ou a ausência"):
            self.reconcile()
        self.assertEqual(self.backend.deletes, [])

    def test_rejects_other_branch_or_port_allocation(self):
        for residual in (replace(self.target, branch="another"), replace(self.target, ports=(30010, 30012))):
            self.backend.sessions[self.target.call_id] = residual
            with self.subTest(identity=residual), self.assertRaisesRegex(OwnershipError, "identidade ou a ausência"):
                self.reconcile()
        self.assertEqual(self.backend.deletes, [])

    def test_rejects_ambiguous_or_truncated_inventory(self):
        for inventory in ((self.target.call_id, self.target.call_id, self.survivor.call_id),
                          (self.target.call_id, self.survivor.call_id, "unrelated"),
                          (self.survivor.call_id,)):
            with patch.object(self.backend, "list_calls", return_value=inventory):
                with self.subTest(inventory=inventory), self.assertRaises(OwnershipError):
                    self.reconcile()
        self.assertEqual(self.backend.deletes, [])

    def test_rechecks_generation_inside_mutating_operation(self):
        guarded_delete = self.backend.delete_owned

        def replace_on_delete(identity, lease):
            self.backend.sessions[identity.call_id] = replace(identity, generation=identity.generation + 1)
            return guarded_delete(identity, lease)

        with patch.object(self.backend, "delete_owned", side_effect=replace_on_delete):
            with self.assertRaisesRegex(OwnershipError, "posse mudou"):
                self.reconcile()
        self.assertEqual(self.backend.deletes, [])
        self.assertEqual(self.backend.sessions[self.target.call_id].generation, self.target.generation + 1)

    def test_rejects_unhealthy_node_or_bad_ack_and_ack_without_removal(self):
        self.backend.available = False
        with self.assertRaisesRegex(OwnershipError, "saudável"):
            self.reconcile()
        self.backend.available = True
        for answer, error in (("Unknown call-id", "sem confirmação"), ("ok", "continua presente")):
            with patch.object(self.backend, "delete_owned", return_value=answer):
                with self.subTest(answer=answer), self.assertRaisesRegex(OwnershipError, error):
                    self.reconcile()
        self.assertEqual(self.backend.query(self.target.call_id), self.target)

    def test_rejects_damaged_survivor_media_before_or_after_delete(self):
        forward = self.backend.forward

        def damaged(survivor, packets):
            directions = forward(survivor, packets)
            return (directions[0][:-1], directions[1])

        with patch.object(self.backend, "forward", side_effect=damaged):
            with self.assertRaisesRegex(OwnershipError, "mídia PCMA"):
                self.reconcile()
        self.assertEqual(self.backend.deletes, [])

        def damaged_after(survivor, packets):
            return damaged(survivor, packets) if self.backend.deletes else forward(survivor, packets)

        with patch.object(self.backend, "forward", side_effect=damaged_after):
            with self.assertRaisesRegex(OwnershipError, "mídia PCMA"):
                self.reconcile()
        self.assertEqual(self.backend.deletes, [self.target])


if __name__ == "__main__":
    unittest.main()
