"""The public server is not trusted: strange answers must never look like a good view. No network needed."""
import hashlib
import json
import unittest

from lab_nodes import Fail, RpcError, Unreachable
from esplora_node import GENESIS, EsploraNode

SPK = b"\0\x20" + b"\x11" * 32
BASE = f"/scripthash/{hashlib.sha256(SPK).hexdigest()}/txs"
TIP, LOCK, SPEND = "aa" * 32, "bb" * 32, "cc" * 32


def tx(txid, height, vout=(), vin=()):
    return {"txid": txid, "status": {"confirmed": height is not None, "block_height": height},
            "vout": [{"scriptpubkey": s.hex(), "value": v} for s, v in vout], "vin": list(vin)}


class Fake(EsploraNode):
    def __init__(self, **pages):
        super().__init__({"chain": "bitcoin", "kind": "esplora", "url": "https://example.invalid/api"})
        self.pages = {"/block-height/0": GENESIS["bitcoin"], "/blocks/tip/hash": TIP, f"/block/{TIP}": {"height": 120},
                      BASE: []} | pages
        self.asked = []

    def _ask(self, method, path, body=None):
        self.asked.append((method, path, body))
        value = self.pages.get(path, (404, "Not found"))
        value = value.pop(0) if isinstance(value, list) and path == "/blocks/tip/hash" else value
        status, value = value if isinstance(value, tuple) else (200, value)
        return status, (value if isinstance(value, str) else json.dumps(value)).encode()


class EsploraTest(unittest.TestCase):
    def test_a_lock_and_its_spend_are_read_with_the_secret(self):
        node = Fake(**{BASE: [
            tx(SPEND, None, [(b"\0\x14" + b"\x22" * 20, 900)], [{"txid": LOCK, "vout": 1, "witness": ["aa", "17" * 32, "01"]}]),
            tx(LOCK, 110, [(b"\x51", 5), (SPK, 1000)])]})
        view = node.scan(SPK, 100)
        self.assertEqual((view["tip"], view["tipHash"]), (120, TIP))
        self.assertEqual(view["outputs"], {(LOCK, 1): {"value": 1000, "height": 110}})
        self.assertEqual(view["spends"][LOCK, 1], {"txid": SPEND, "height": None,
                                                 "pushes": [b"\xaa", b"\x17" * 32, b"\1"]})

    def test_another_network_is_refused(self):
        node = Fake(**{"/block-height/0": "000000000019d6689c085ae165831e934ff763ae46a2a6c172b3f1b60a8ce26f"})
        for action in (node.height, lambda: node.scan(SPK, 1), lambda: node.send(b"\1"), lambda: node.coins(SPK)):
            with self.assertRaisesRegex(Fail, "not the test network"):
                action()
        self.assertFalse(any(method == "POST" for method, *_ in node.asked))

    def test_old_and_future_blocks_are_ignored(self):
        node = Fake(**{BASE: [tx(LOCK, 99, [(SPK, 1000)]), tx(SPEND, 121, [(SPK, 1000)])]})
        self.assertEqual(node.scan(SPK, 100)["outputs"], {})

    def test_a_moving_chain_is_read_again_then_given_up(self):
        node = Fake(**{"/blocks/tip/hash": [TIP, "dd" * 32, TIP, TIP]})
        self.assertEqual(node.scan(SPK, 1)["tip"], 120)
        node = Fake(**{"/blocks/tip/hash": [TIP, "dd" * 32] * 4})
        with self.assertRaises(Unreachable):
            node.scan(SPK, 1)

    def test_long_histories_are_read_to_the_end_or_refused(self):
        many = [tx(f"{n:064x}", 110, [(SPK, 1)]) for n in range(1, 26)]
        node = Fake(**{BASE: many, f"{BASE}/chain/{25:064x}": [tx(LOCK, 105, [(SPK, 1000)])]})
        self.assertIn((LOCK, 0), node.scan(SPK, 100)["outputs"])

        class Endless(Fake):
            count = 0

            def _json(self, path):
                if not path.startswith(BASE):
                    return super()._json(path)
                self.count += 25
                return [tx(f"{self.count + n:064x}", 110, [(SPK, 1)]) for n in range(25)]
        with self.assertRaisesRegex(Fail, "too long a history"):
            Endless().scan(SPK, 100)

    def test_strange_answers_are_never_a_view(self):
        good = tx(LOCK, 110, [(SPK, 1000)])
        for bad in ([{"txid": LOCK}], [good | {"txid": "xyz"}], [good | {"vout": [{"scriptpubkey": SPK.hex(), "value": "1000"}]}],
                    [good | {"status": {"confirmed": True, "block_height": "110"}}], "<html>", {"error": 1}, None):
            with self.assertRaises(Fail, msg=str(bad)):
                Fake(**{BASE: bad}).scan(SPK, 100)
        for page in ("/blocks/tip/hash", f"/block/{TIP}"):
            with self.assertRaises(Fail):
                Fake(**{page: "nonsense"}).scan(SPK, 100)

    def test_a_busy_server_is_missing_and_a_refusal_is_an_answer(self):
        for status in (429, 500, 502):
            with self.assertRaises(Unreachable):
                Fake(**{BASE: (status, "busy")}).scan(SPK, 1)
        with self.assertRaisesRegex(RpcError, "already"):
            Fake(**{"/tx": (400, "txn-already-in-mempool")}).send(b"\1")

    def test_only_confirmed_coins_are_free(self):
        coins = [{"txid": LOCK, "vout": 0, "value": 7, "status": {"confirmed": True, "block_height": 5}},
                 {"txid": SPEND, "vout": 1, "value": 9, "status": {"confirmed": False}}]
        found = Fake(**{BASE.replace("/txs", "/utxo"): coins}).coins(SPK)
        self.assertEqual(found, {"coins": [{"txid": LOCK, "vout": 0, "value": 7}], "pending": 9, "height": 120})

    def test_only_https(self):
        with self.assertRaises(Fail):
            EsploraNode({"chain": "bitcoin", "kind": "esplora", "url": "http://example.invalid/api"})


if __name__ == "__main__":
    unittest.main()
