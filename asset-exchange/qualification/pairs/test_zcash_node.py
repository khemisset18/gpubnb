"""The reader of the real Zcash network, against a scripted server. No network needed."""
import unittest
from unittest import mock

import swap_engine  # noqa: F401  (sets the import path of the laboratory modules)
import legs
import lightwalletd as light
import zcash_node
from lab_nodes import Fail, RpcError, Unreachable
from lightwalletd import field as f

BRANCH, SCRIPT = 0x42E13092, b"\x51" * 40
SPK, KEY = legs.p2sh_spk(SCRIPT), b"\x76\xa9\x14" + b"\x07" * 20 + b"\x88\xac"
POINT = [{"txid": "11" * 32, "vout": 1, "sequence": 0xFFFFFFFE}]
LOCK = legs.serialize_v5(BRANCH, POINT, [b"\x01\xaa"], [(1_000_000, SPK)], 0)
LOCK_ID = legs.v5_txid(BRANCH, POINT, [(1_000_000, SPK)], 0)


class ZcashNodeTest(unittest.TestCase):
    def setUp(self):
        zcash_node.KEEP_BRANCH.clear()
        self.chain, self.mined, self.asked, self.info = "main", [(90, LOCK)], [], True
        self.coin = f(1, b"\x22" * 32) + f(2, 3) + f(3, KEY) + f(4, 5000) + f(5, 80)
        self.node = zcash_node.ZcashNode({"chain": "zcash", "kind": "light", "url": "https://test.invalid:443"})
        patched = mock.patch.object(light.LightNode, "call", lambda _self, *a: self.answer(*a))
        patched.start()
        self.addCleanup(patched.stop)

    def answer(self, method, message=b""):
        self.asked.append(method)
        r = light.fields(message)
        if method == "GetLightdInfo":
            if not self.info:
                raise Unreachable("off")
            return [f(4, self.chain) + f(6, f"{BRANCH:x}")]
        if method == "GetTransaction":
            raise RpcError("GetTransaction: No such mempool or main chain transaction")
        return {"GetLatestBlock": lambda: [f(1, 100)],
                "GetBlock": lambda: [f(2, r[1][0]) + f(3, b"\2" * 32) + f(5, 1_797_000_000)],
                "GetTaddressTxids": lambda: [f(1, raw) + f(2, h) for h, raw in self.mined],
                "GetAddressUtxos": lambda: [f(1, self.coin)]}[method]()

    def test_a_test_network_is_refused_before_anything_else(self):
        self.chain = "test"
        for action in (self.node.height, lambda: self.node.scan(SPK, 1), lambda: self.node.send(LOCK), lambda: self.node.coins(KEY),
                       self.node.tip_time, lambda: self.node.known("11" * 32)):
            with self.assertRaisesRegex(Fail, "another network"):
                action()
        self.assertEqual(set(self.asked), {"GetLightdInfo"})

    def test_a_lock_is_read_and_other_formats_and_blocks_are_not(self):
        self.mined += [(91, b"\6\0\0\x80" + LOCK[4:]), (91, b"nothing"), (101, LOCK), (5, LOCK)]
        view = self.node.scan(SPK, 50)
        self.assertEqual((view["tip"], view["outputs"]), (100, {(LOCK_ID, 0): {"value": 1_000_000, "height": 90}}))

    def test_coins_and_time(self):
        self.assertEqual(self.node.coins(KEY), {"coins": [{"txid": "22" * 32, "vout": 3, "value": 5000}], "pending": 0, "height": 100})
        with self.assertRaisesRegex(Fail, "another address"):
            self.node.coins(SPK)
        self.assertEqual(self.node.tip_time(), 1_797_000_000)
        self.assertFalse(self.node.known("11" * 32))

    def test_the_rules_of_the_network_survive_a_silent_server(self):
        self.assertEqual(self.node.next_branch(), BRANCH)
        self.info = False
        self.assertEqual(self.node.next_branch(), BRANCH)
        zcash_node.KEEP_BRANCH.clear()
        with self.assertRaisesRegex(Fail, "unknown"):
            self.node.next_branch()

    def test_an_unreadable_answer_is_a_silent_server(self):
        self.coin = b"\xff"
        with self.assertRaises(Fail):
            self.node.coins(KEY)
        with mock.patch.object(self.node, "answer", create=True), mock.patch.object(light.LightNode, "call", lambda *_: []):
            with self.assertRaises(Unreachable):
                self.node.height()

    def test_real_addresses(self):
        self.assertTrue(zcash_node.address(KEY).startswith("t1"))
        self.assertTrue(zcash_node.address(SPK).startswith("t3"))
        with self.assertRaises(Fail):
            zcash_node.address(b"\0\x14" + b"\1" * 20)


if __name__ == "__main__":
    unittest.main()
