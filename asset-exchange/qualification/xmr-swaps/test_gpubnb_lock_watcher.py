"""Offline tests for the chain-A lock watcher (no node needed)."""
import os
import sys
import threading
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gpubnb_lock_watcher import (  # noqa: E402
    CONFIRMED, CONFLICTED, IN_MEMPOOL, REBROADCAST, REJECTED, LockWatcher,
)

TXID = "aa" * 32
RAW = "0200beef"


class FakeNode:
    def __init__(self, confirmations=0, mempool=False, utxos=None, allowed=True, reason=None):
        self.confirmations = confirmations
        self.mempool = set([TXID]) if mempool else set()
        self.utxos = set(utxos or [])
        self.allowed, self.reason = allowed, reason
        self.sent = []

    def __call__(self, method, params):
        if method == "getrawtransaction":
            if self.confirmations or params[0] in self.mempool:
                return {"txid": params[0], "confirmations": self.confirmations}
            raise ValueError("No such mempool or blockchain transaction")
        if method == "getmempoolentry":
            if params[0] in self.mempool:
                return {}
            raise ValueError("Transaction not in mempool")
        if method == "gettxout":
            return {"value": 1} if (params[0], params[1]) in self.utxos else None
        if method == "testmempoolaccept":
            out = {"txid": TXID, "allowed": self.allowed}
            if self.reason:
                out["reject-reason"] = self.reason
            return [out]
        if method == "sendrawtransaction":
            assert params[0] == RAW, "watcher must send the original bytes"
            self.sent.append(params[0])
            self.mempool.add(TXID)
            return TXID
        raise AssertionError(f"unexpected rpc {method}")


class LockWatcherTest(unittest.TestCase):
    def test_confirmed_lock_is_left_alone(self):
        node = FakeNode(confirmations=3)
        self.assertEqual(LockWatcher(node, TXID, RAW).poll(), CONFIRMED)
        self.assertEqual(node.sent, [])

    def test_lock_in_mempool_is_left_alone(self):
        node = FakeNode(mempool=True)
        self.assertEqual(LockWatcher(node, TXID, RAW).poll(), IN_MEMPOOL)
        self.assertEqual(node.sent, [])

    def test_dropped_lock_is_rebroadcast_once_with_same_bytes(self):
        node = FakeNode(utxos=[("bb" * 32, 0)])
        w = LockWatcher(node, TXID, RAW, inputs=[("bb" * 32, 0)])
        self.assertEqual(w.poll(), REBROADCAST)
        self.assertEqual(w.poll(), IN_MEMPOOL)
        self.assertEqual(node.sent, [RAW])

    def test_conflicting_spend_stops_the_watcher(self):
        node = FakeNode(utxos=[])
        w = LockWatcher(node, TXID, RAW, inputs=[("bb" * 32, 0)])
        stop = threading.Event()
        w.run(stop, interval=0)
        self.assertEqual(w.log[-1][0], CONFLICTED)
        self.assertEqual(node.sent, [])

    def test_rejected_lock_is_reported_not_forced(self):
        node = FakeNode(allowed=False, reason="bad-txns-premature-spend-of-coinbase")
        w = LockWatcher(node, TXID, RAW)
        self.assertEqual(w.poll(), REJECTED)
        self.assertEqual(w.log[-1][1], "bad-txns-premature-spend-of-coinbase")
        self.assertEqual(node.sent, [])


if __name__ == "__main__":
    unittest.main()
