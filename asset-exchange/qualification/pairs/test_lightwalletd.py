"""The light Zcash observer, against a scripted server."""
import unittest
from unittest import mock

import lightwalletd as light
from lab_nodes import Fail, RpcError, legs
from test_public_swap import public_swap  # it puts the laboratory settings back after the import

BRANCH, SCRIPT = 0x42E13092, b"\x51" * 40
SPK = legs.p2sh_spk(SCRIPT)
LOCK_INPUT = [{"txid": "11" * 32, "vout": 1, "sequence": 0xFFFFFFFE}]
LOCK = legs.serialize_v5(BRANCH, LOCK_INPUT, [b"\x01\xaa"], [(1_000_000, SPK)], 0)
LOCK_ID = legs.v5_txid(BRANCH, LOCK_INPUT, [(1_000_000, SPK)], 0)
CLAIM_INPUT, CLAIM_OUTPUT = [{"txid": LOCK_ID, "vout": 0, "sequence": 0xFFFFFFFE}], [(960_000, b"\x51")]
CLAIM = legs.serialize_v5(BRANCH, CLAIM_INPUT, [legs.push(b"\x07" * 32)], CLAIM_OUTPUT, 0)
CLAIM_ID = legs.v5_txid(BRANCH, CLAIM_INPUT, CLAIM_OUTPUT, 0)
f = light.field


class LightNodeTest(unittest.TestCase):
    def setUp(self):
        self.mined, self.pool, self.chain = [(90, LOCK)], {}, "test"
        self.node = public_swap.LightWithKey({"chain": "zcash", "kind": "lightwalletd", "server": "test.invalid:443"})
        self.node.call = self.answer

    def answer(self, method, message=b""):
        asked = light.fields(message)
        if method == "GetLatestBlock":
            return [f(1, 100) + f(2, b"\x01" * 32)]
        if method == "GetBlock":
            return [f(2, asked[1][0]) + f(3, b"\x02" * 32) + f(5, 1_797_000_000)]
        if method == "GetLightdInfo":
            return [f(1, "v0") + f(4, self.chain) + f(6, f"{BRANCH:x}")]
        if method == "GetTaddressTxids":
            self.assertEqual(asked[1][0].decode(), light.testnet_address(SPK))
            return [f(1, raw) + f(2, h) for h, raw in self.mined]
        if method == "SendTransaction":
            self.pool[light.read_transaction(asked[1][0])["txid"]] = asked[1][0]
            return [b""]
        if method == "GetTransaction":
            txid = asked[3][0][::-1].hex()
            if txid not in self.pool:
                raise RpcError("GetTransaction: not found")
            return [f(1, self.pool[txid])]
        raise AssertionError(method)

    def test_lock_then_claim_waiting_then_mined(self):
        view = self.node.scan(SPK, 80)
        self.assertEqual((view["tip"], view["spends"]), (100, {}))
        self.assertEqual(view["outputs"], {(LOCK_ID, 0): {"value": 1_000_000, "height": 90}})
        self.assertEqual(self.node.send(CLAIM), CLAIM_ID)
        spend = self.node.scan(SPK, 80)["spends"][(LOCK_ID, 0)]
        self.assertEqual((spend["txid"], spend["height"], spend["pushes"]), (CLAIM_ID, None, [b"\x07" * 32]))
        self.mined.append((99, CLAIM))
        self.assertEqual(self.node.scan(SPK, 80)["spends"][(LOCK_ID, 0)]["height"], 99)

    def test_a_forgotten_transaction_is_not_seen_any_more(self):
        self.node.send(CLAIM)
        self.pool.clear()  # otherwise the engine would wait for it for ever instead of sending it again
        self.assertEqual(self.node.scan(SPK, 80)["spends"], {})

    def test_a_strange_payment_does_not_stop_the_swap(self):
        self.mined += [(91, b"\x06" + LOCK[1:]), (92, LOCK + b"\0"), (93, LOCK[:30])]
        self.assertEqual(list(self.node.scan(SPK, 80)["outputs"]), [(LOCK_ID, 0)])

    def test_main_network_is_refused(self):
        self.chain = "main"
        spec = '[{"chain": "zcash", "kind": "lightwalletd", "server": "x"}]'
        with mock.patch.object(public_swap.Path, "read_text", return_value=spec), \
                mock.patch.object(light.LightNode, "call", side_effect=self.answer):
            with self.assertRaisesRegex(Fail, "refused, test networks only"):
                public_swap.attach("nodes.json")

    def test_truncated_answers_are_refused(self):
        for raw in (b"\x0a\x05ab", b"\x80", b"\x0b"):
            with self.assertRaises(Fail):
                light.fields(raw)
        self.assertEqual(light.fields(f(2, 300) + f(1, b"x") + f(1, b"y")), {2: [300], 1: [b"x", b"y"]})


if __name__ == "__main__":
    unittest.main()
