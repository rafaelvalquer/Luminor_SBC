import copy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from verify_ng_deferred_cleanup import Daemon, Lease, OwnershipError, Session
from verify_ng_deferred_cleanup_wire import FixtureBackend, observed_session, require_loopback


class DeferredCleanupWireTest(unittest.TestCase):
    def test_loopback_guard_requires_one_interface_in_the_current_namespace(self):
        with patch("verify_ng_deferred_cleanup_wire.socket.if_nameindex") as interfaces:
            interfaces.return_value = [(1, "lo")]
            require_loopback()
            interfaces.return_value = [(1, "lo"), (2, "eth0")]
            with self.assertRaises(OwnershipError):
                require_loopback()

    def test_request_uses_the_ng_client_signature(self):
        backend = object.__new__(FixtureBackend)
        backend.proof_guard = Mock()
        with patch("verify_ng_deferred_cleanup_wire.exchange", autospec=True,
                   return_value={"result": "pong"}) as exchange:
            self.assertTrue(backend.healthy())
            exchange.assert_called_once_with({"command": "ping"}, port=22230)
        self.assertEqual(backend.proof_guard.call_count, 2)

    def setUp(self):
        daemon = Daemon("net:[100]", 2, 10, 22230, 43)
        self.left = Session(daemon, "fixture-a", 1, "from", "to", None, (30000, 30002))
        self.right = Session(daemon, "fixture-b", 2, "from-b", "to-b", None, (30004, 30006))
        addresses = (("127.0.0.2", 40000), ("127.0.0.3", 40002))
        self.peers = tuple(SimpleNamespace(getsockname=lambda addr=addr: addr) for addr in addresses)
        self.reply = {"result": "ok", "created": 123, "created_us": 44, "tags": {}}
        for tag, port, (address, remote_port) in zip(("from", "to"), self.left.ports, addresses):
            endpoint = {"family": "IPv4", "address": address, "port": remote_port}
            self.reply["tags"][tag] = {"tag": tag, "medias": [{"streams": [
                {"local address": "127.0.0.1", "local port": port, "flags": ["RTP"],
                 "endpoint": endpoint, "advertised endpoint": dict(endpoint)},
                {"flags": ["RTCP"]},
            ]}]}

    def test_query_matches_both_legs_and_generation(self):
        backend = object.__new__(FixtureBackend)
        backend.token = Lease(self.left.daemon, 1, True)
        backend.owned = {self.left.call_id: (self.left, self.peers, (123, 44))}
        backend.raw_query = Mock(return_value=self.reply)
        self.assertEqual(backend.query(self.left.call_id), self.left)

        self.reply["created_us"] = 45
        with self.assertRaises(OwnershipError):
            backend.query(self.left.call_id)

    def test_query_rejects_an_endpoint_change_on_either_leg(self):
        for tag in ("from", "to"):
            for field in ("endpoint", "advertised endpoint"):
                with self.subTest(tag=tag, field=field):
                    reply = copy.deepcopy(self.reply)
                    reply["tags"][tag]["medias"][0]["streams"][0][field]["port"] += 2
                    with self.assertRaises(OwnershipError):
                        observed_session(reply, self.left, self.peers)

    def backend_with_two_sessions(self):
        backend = object.__new__(FixtureBackend)
        lease = Lease(self.left.daemon, 1, True)
        backend.ids = (self.left.call_id, self.right.call_id)
        backend.lease = Mock(return_value=lease)
        backend.owned = {session.call_id: (session,) for session in (self.left, self.right)}
        backend.deletes = []
        backend.healthy = Mock(return_value=True)
        backend.list_calls = Mock(return_value=backend.ids)
        backend.query = Mock(side_effect=lambda call_id: backend.owned[call_id][0])
        backend.proof_guard = Mock()
        backend.request = Mock(return_value={"result": "ok"})
        return backend, lease

    def test_delete_requires_both_sessions_and_can_only_target_a_once(self):
        backend, lease = self.backend_with_two_sessions()
        with self.assertRaises(OwnershipError):
            backend.delete_owned(self.right, lease)
        backend.list_calls.return_value = (self.left.call_id,)
        with self.assertRaises(OwnershipError):
            backend.delete_owned(self.left, lease)
        backend.request.assert_not_called()

        backend.list_calls.return_value = backend.ids
        self.assertEqual(backend.delete_owned(self.left, lease), "ok")
        with self.assertRaises(OwnershipError):
            backend.delete_owned(self.left, lease)
        backend.request.assert_called_once_with("delete", **{"call-id": self.left.call_id, "delete delay": 0})

    def test_delete_with_uncertain_outcome_is_not_retried(self):
        backend, lease = self.backend_with_two_sessions()
        backend.request.side_effect = TimeoutError("resposta de delete ausente")

        with self.assertRaises(TimeoutError):
            backend.delete_owned(self.left, lease)
        self.assertEqual(backend.deletes, [self.left.call_id])
        with self.assertRaises(OwnershipError):
            backend.delete_owned(self.left, lease)
        backend.request.assert_called_once_with("delete", **{"call-id": self.left.call_id, "delete delay": 0})
