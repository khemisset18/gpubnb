"""The reader of the real Pearl network, against scripted servers. No network needed."""
import unittest

import swap_engine  # noqa: F401  (sets the import path of the laboratory modules)
import pearl_node
from lab_nodes import Fail, RpcError, Unreachable, p2wsh_script_pubkey  # noqa: F401
from segwit_v0 import serialize_witness_tx
from electrum_node import read_transaction

SPK, TIP, SECRET = b"\x51\x20" + b"\x07" * 32, "ab" * 32, b"\x09" * 32
LOCK = serialize_witness_tx(2, [{"txid": "11" * 32, "vout": 0, "sequence": 1}], [(5000, SPK), (7, b"\x51")], [[b"\1"]], 0)
LOCK_ID = read_transaction(LOCK)["txid"]
CLAIM = serialize_witness_tx(2, [{"txid": LOCK_ID, "vout": 0, "sequence": 1}], [(4000, b"\x51")], [[b"\2" * 64, SECRET]], 0)
CLAIM_ID = read_transaction(CLAIM)["txid"]


def shown(raw, height):
    tx = read_transaction(raw)
    return {"txid": tx["txid"], "blockHeight": height, "hex": raw.hex(), "vin": [{k: v[k] for k in ("txid", "vout") if v[k]} for v in tx["vin"]],
            "vout": [{"n": o["n"], "value": str(o["value"]), "hex": o["spk"]} for o in tx["vout"]]}


class PearlNodeTest(unittest.TestCase):
    def setUp(self):
        self.genesis, self.txs, self.info, self.pages, self.sent = pearl_node.GENESIS, [shown(LOCK, 90)], {}, 1, []
        self.official = self.node(pearl_node.BYTES)
        self.other = self.node("https://pearlchain.live")
        self.other.bytes = self.official

    def node(self, url):
        n = pearl_node.PearlNode({"chain": "pearl", "kind": "blockbook", "url": url})
        n.ask = self.answer
        return n

    def answer(self, path, body=None):
        if body is not None:
            self.sent.append(body)
            return {"result": "cd" * 32}
        if path == "/api/v2":
            return {"blockbook": {"bestHeight": 100, "inSync": True, "lastBlockTime": "2026-12-27T15:35:37.000Z"} | self.info,
                    "backend": {"blocks": 100, "bestBlockHash": TIP}}
        for start in ("/api/v2/block-index/", "/api/explorer/block/"):
            if path.startswith(start):
                return {"blockHash": self.genesis, "hash": self.genesis}
        if path.startswith("/api/v2/block/"):
            return {"time": 1798385737}
        if path.startswith("/api/v2/address/"):
            return {"totalPages": self.pages, "txs": len(self.txs), "transactions": self.txs}
        if path.startswith("/api/v2/utxo/"):
            return [{"txid": LOCK_ID, "value": "5000", "confirmations": 11}, {"txid": "22" * 32, "vout": 1, "value": "9", "confirmations": 5, "coinbase": True},
                    {"txid": "33" * 32, "vout": 1, "value": "4", "confirmations": 0}]
        found = next((t for t in self.txs if path == f"/api/v2/tx/{t['txid']}"), None)
        if found is None:
            raise RpcError("Transaction not found")
        return found

    def test_both_servers_give_the_same_view_and_the_secret(self):
        self.txs.append(shown(CLAIM, 95))
        first, second = self.other.scan(SPK, 50), self.official.scan(SPK, 50)
        self.assertEqual(first, second)
        self.assertEqual(first["outputs"], {(LOCK_ID, 0): {"value": 5000, "height": 90}})
        self.assertIn(SECRET, first["spends"][LOCK_ID, 0]["pushes"])
        self.assertEqual((first["tip"], first["tipHash"]), (100, TIP))

    def test_without_the_bytes_a_spend_is_an_unknown_and_not_a_refund(self):
        self.txs.append(shown(CLAIM, 95))
        self.other.bytes = self.node(pearl_node.BYTES)
        self.other.bytes.ask = lambda *_: (_ for _ in ()).throw(Unreachable("off"))
        with self.assertRaises(Unreachable):
            self.other.scan(SPK, 50)

    def test_another_network_is_refused_before_anything_else(self):
        self.genesis = "00" * 32
        for n in (self.official, self.other):
            for action in (n.height, n.tip_time, n.fee_rate, lambda n=n: n.scan(SPK, 1), lambda n=n: n.send(LOCK), lambda n=n: n.coins(SPK),
                           lambda n=n: n.known("11" * 32)):
                with self.assertRaisesRegex(Fail, "another network"):
                    action()
        self.assertEqual(self.sent, [])

    def test_false_bytes_and_long_histories_are_refused(self):
        self.txs = [shown(LOCK, 90) | {"hex": CLAIM.hex()}]
        with self.assertRaisesRegex(Fail, "not the bytes"):
            self.official.scan(SPK, 50)
        self.pages = 2
        with self.assertRaisesRegex(Fail, "too long"):
            self.other.scan(SPK, 50)

    def test_heights(self):
        self.txs = [shown(LOCK, -1)]
        self.assertIsNone(self.other.scan(SPK, 50)["outputs"][LOCK_ID, 0]["height"])
        for outside in (20, 101):
            self.txs = [shown(LOCK, outside)]
            self.assertEqual(self.other.scan(SPK, 50)["outputs"], {})

    def test_an_index_behind_its_node_or_unreadable_is_a_silent_server(self):
        for info in ({"inSync": False}, {"bestHeight": 99}, {"bestHeight": None}, {"lastBlockTime": 7}):
            self.info = info
            with self.assertRaises(Unreachable, msg=str(info)):
                self.other.height()

    def test_coins_time_and_payment(self):
        for n in (self.official, self.other):
            self.assertEqual(n.coins(SPK), {"coins": [{"txid": LOCK_ID, "vout": 0, "value": 5000}], "pending": 13, "height": 100})
            self.assertEqual(n.tip_time(), 1798385737)
            self.assertEqual((n.known(LOCK_ID), n.known("44" * 32)), (True, False))
            self.assertEqual(n.send(LOCK), "cd" * 32)
        self.assertEqual(self.sent, [LOCK.hex()] * 2)

    def test_address(self):
        spk = bytes.fromhex("5120e31e8032a67b9af27dc279f448c003457bae6c5d28de7ee719bc87b6801ede17")
        self.assertEqual(pearl_node.address(spk), "prl1puv0gqv4x0wd0ylwz086y3sqrg4a6umza9r08aecehjrmdqq7mctsmqaqsh")
        with self.assertRaises(Fail):
            pearl_node.address(b"\0\x14" + b"\1" * 20)


if __name__ == "__main__":
    unittest.main()
