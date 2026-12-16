"""Offline tests for the sidecar that attaches LockWatchers to BasicSwap bids."""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gpubnb_lock_sidecar import LockSidecar, is_terminal  # noqa: E402
from test_gpubnb_lock_watcher import RAW, TXID, FakeNode  # noqa: E402


class CapturingNode(FakeNode):
    def __call__(self, method, params):
        if method == "getrawtransaction" and params[0] == TXID and self.confirmations:
            return {"txid": TXID, "confirmations": self.confirmations, "hex": RAW,
                    "vin": [{"txid": "bb" * 32, "vout": 0}]}
        return super().__call__(method, params)


class Api:
    def __init__(self, state="Script coin locked", txns=None):
        self.state = state
        self.txns = txns if txns is not None else [{"type": "Chain A Lock", "txid": TXID}]

    def get(self, path):
        assert path == "/json/bids"
        return [{"bid_id": "b1", "bid_state": self.state}]

    def post(self, path, body):
        assert path == "/json/bids/b1" and body == {"show_extra": True}
        return {"txns": self.txns}


class LockSidecarTest(unittest.TestCase):
    def test_terminal_words(self):
        self.assertTrue(is_terminal("Completed"))
        self.assertTrue(is_terminal("Failed, refunded"))
        self.assertFalse(is_terminal("Script coin locked"))

    def test_captures_lock_then_rebroadcasts_after_reorg(self):
        node = CapturingNode(confirmations=2, utxos=[("bb" * 32, 0)])
        api = Api()
        car = LockSidecar(api.get, api.post, node)
        self.assertEqual(car.tick(), {"b1": "confirmed"})
        node.confirmations = 0  # reorg: lock neither confirmed nor in mempool
        self.assertEqual(car.tick(), {"b1": "rebroadcast"})
        self.assertEqual(node.sent, [RAW])
        self.assertEqual(car.tick(), {"b1": "in_mempool"})

    def test_bid_without_lock_is_not_watched(self):
        car = LockSidecar(Api(txns=[]).get, Api(txns=[]).post, CapturingNode())
        self.assertEqual(car.tick(), {})

    def test_completed_bid_stops_watching(self):
        node = CapturingNode(confirmations=2, utxos=[("bb" * 32, 0)])
        api = Api()
        car = LockSidecar(api.get, api.post, node)
        car.tick()
        api.state = "Completed"
        self.assertEqual(car.tick(), {})
        self.assertEqual(car.watchers, {})


if __name__ == "__main__":
    unittest.main()
