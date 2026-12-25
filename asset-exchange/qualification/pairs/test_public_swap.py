"""The public runner must refuse every main network and must not weaken the laboratory engine."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import swap_engine
from lab_nodes import CHAINS, Fail

LAB_CHECK, LAB_CHAINS = swap_engine.check_terms, {c: dict(v) for c, v in CHAINS.items()}
import public_swap  # noqa: E402

swap_engine.check_terms = LAB_CHECK
for _chain, _lab in LAB_CHAINS.items():  # other test files expect the laboratory values
    CHAINS[_chain].clear()
    CHAINS[_chain].update(_lab)


class PublicSwapTest(unittest.TestCase):
    def setUp(self):
        for chain, timing in public_swap.TIMING.items():
            patch = mock.patch.dict(CHAINS[chain], timing)
            patch.start()
            self.addCleanup(patch.stop)

    def doge(self, folder="/nowhere"):
        return public_swap.DogeWithKey({"chain": "dogecoin", "kind": "dogecoind", "minerPublic": "02" + "11" * 32,
                                        "minerKey": str(Path(folder) / "key.pem")})

    def test_dogecoin_servers_must_show_the_test_genesis_and_agree(self):
        node, genesis = self.doge(), public_swap.DogeTestNode.genuine.__globals__["GENESIS"]
        main = "1a91e3dace36e2be3bf030a65679fe821aa1d6ef92e7c9902eb318182c355691"
        for first, second in ((main, main), (genesis, main), (main, genesis)):
            node.rpc, node.second = (lambda *_, x=first: x), (lambda *_, x=second: x)
            with self.assertRaisesRegex(Fail, "not the test network"):
                node.genuine()
        node.rpc = node.second = lambda *_: genesis
        node.genuine()
        node.rpc = lambda method, *_: 100 if method == "getblockcount" else "aa"
        self.assertFalse(node.confirmed_elsewhere())
        node.second = lambda *_: "aa"
        self.assertTrue(node.confirmed_elsewhere())

    def test_dogecoin_reading_follows_a_reorganisation(self):
        node, spk = self.doge(), b"\xa9\x14" + b"\x22" * 20 + b"\x87"
        parents = {"a11": "a10", "a12": "a11", "b12": "a11", "b13": "b12"}
        paid = {"b12": "bb", "a12": "aa"}
        chain = {10: "a10", 11: "a11", 12: "a12"}
        parents["a10"] = "a9"

        def rpc(method, *params):
            if method == "getblockcount":
                return max(chain)
            if method == "getblockhash":
                return chain[params[0]]
            if method == "getblockheader":
                return {"previousblockhash": parents[params[0]]}
            if method == "getblock":
                return {"tx": [paid.get(params[0], "00")]}
            if method == "getrawmempool":
                return []
            return {"txid": params[0], "vin": [], "vout": [] if params[0] == "00" else
                    [{"value": "5", "scriptPubKey": {"hex": spk.hex()}}]}
        node.rpc = rpc
        self.assertEqual(list(node.scan(spk, 10)["outputs"]), [("aa", 0)])
        chain.update({12: "b12", 13: "b13"})
        view = node.scan(spk, 10)
        self.assertEqual((view["tip"], view["tipHash"], view["outputs"]), (13, "b13", {("bb", 0): {"value": 5 * 10**8, "height": 12}}))

    def test_dogecoin_coins_wait_for_maturity(self):
        with tempfile.TemporaryDirectory() as tmp:
            node = self.doge(tmp)
            (Path(tmp) / "mined.jsonl").write_text(json.dumps({"txid": "aa" * 32, "vout": 0}) + "\n")
            own, depth = node.new_spk(), [239]
            node.rpc = lambda method, *_: 1000 if method == "getblockcount" else {
                "scriptPubKey": {"hex": own.hex()}, "value": "10000", "confirmations": depth[0], "coinbase": True}
            with mock.patch("public_swap.FileKey") as key:
                key.return_value.public, key.return_value.sign = b"\2" + b"\x11" * 32, lambda _: b"\x30" * 71
                with self.assertRaisesRegex(Fail, "no spendable test coin"):
                    node.funding(b"\x51", 5 * 10**8)
                depth[0] = 240
                txid, _ = node.funding(b"\x51", 5 * 10**8)
            self.assertEqual((Path(tmp) / "coins.txt").read_text(), f"{txid}:1\n")  # the change

    def test_main_networks_are_refused(self):
        for short, kind in (("bitcoin-cash", "bchn"), ("litecoin", "litecoind"), ("zcash", "zebrad"), ("pearl", "pearld")):
            self.refuses_main_networks(short, kind)

    def refuses_main_networks(self, short, kind):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nodes.json"
            path.write_text(json.dumps([{"chain": c, "kind": k, "rpcPort": 1, "cookie": "x"}
                                        for c, k in (("bitcoin", "bitcoind"), (short, kind))]))
            for network in ("main", "mainnet", "chip", "regtest", "simnet", "testnet", ""):
                with mock.patch("lab_nodes.Rpc.__call__", return_value={"chain": network}):
                    with self.assertRaisesRegex(Fail, "refused, test networks only"):
                        public_swap.attach(str(path))

    def test_a_node_that_is_late_is_not_fresh(self):
        node = public_swap.Node({"chain": "bitcoin", "kind": "bitcoind", "rpcPort": 1, "cookie": "x"})

        def seen(headers, age):
            replies = {"getblockchaininfo": {"blocks": 100, "headers": headers}, "getblockhash": "00",
                       "getblockheader": {"time": time.time() - age}}
            with mock.patch("lab_nodes.Rpc.__call__", side_effect=lambda method, *_: replies[method]):
                return public_swap.fresh(node)

        self.assertTrue(seen(100, 900))
        self.assertFalse(seen(100, 3 * 3600))  # stopped for hours, not yet told about newer blocks
        self.assertFalse(seen(116, 900))       # knows about blocks it does not have

    def test_pearl_coins_are_unspent_outputs_of_the_test_key(self):
        key = "02" + "11" * 32
        node = public_swap.PearlWithKey({"chain": "pearl", "kind": "pearld", "rpcPort": 1, "cookie": "x",
                                         "minerPublic": key})
        own, other = node.new_spk(), b"\x51\x20" + b"\x22" * 32
        txs = [{"txid": "aa", "confirmations": 150, "vin": [{"txid": "00"}], "vout": [
                    {"n": 0, "value": "10", "scriptPubKey": {"hex": own.hex()}},
                    {"n": 1, "value": "5", "scriptPubKey": {"hex": other.hex()}}]},
               {"txid": "bb", "confirmations": 3, "vin": [{"coinbase": "00"}], "vout": [{"n": 0, "value": "2", "scriptPubKey": {"hex": own.hex()}}]},
               {"txid": "cc", "confirmations": 200, "vin": [{"txid": "00"}], "vout": [{"n": 0, "value": "7", "scriptPubKey": {"hex": own.hex()}}]}]
        replies = {"getblockcount": 1000, "searchrawtransactions": txs}

        def rpc(method, *params):
            if method == "gettxout":
                return None if params[0] == "cc" else {"value": 1}  # cc is already spent
            return replies[method]

        with mock.patch("lab_nodes.Rpc.__call__", side_effect=rpc):
            coins = node.coins(own)
        self.assertEqual([(c["txid"], c["outputIndex"], c["satoshis"], c["height"], c["coinbase"]) for c in coins],
                         [("aa", 0, 10 * 10**8, 851, False), ("bb", 0, 2 * 10**8, 998, True)])
        self.assertEqual(own, b"\x51\x20" + bytes.fromhex(key)[1:])

    def test_two_swaps_never_spend_the_same_test_coin(self):
        key = "02" + "11" * 32
        with tempfile.TemporaryDirectory() as tmp:
            node = public_swap.PearlWithKey({"chain": "pearl", "kind": "pearld", "rpcPort": 1, "cookie": "x",
                                             "minerPublic": key, "minerKey": str(Path(tmp) / "key.pem")})
            own = node.new_spk().hex()
            coins = [{"txid": t, "outputIndex": 1, "script": own, "satoshis": 10**9, "height": 10, "coinbase": False}
                     for t in ("aa" * 32, "bb" * 32)]
            with mock.patch.object(node, "coins", return_value=coins), \
                    mock.patch.object(node, "height", return_value=100), \
                    mock.patch.object(node, "lock_spk", return_value=b"\x51\x20" + b"\x33" * 32), \
                    mock.patch.object(public_swap, "FileKey"), \
                    mock.patch.object(public_swap.taproot, "sign_with_key", return_value=b"s" * 64):
                spent = [node.funding(b"script", 5 * 10**7) for _ in range(2)]
                with self.assertRaisesRegex(Fail, "no spendable test coin"):
                    node.funding(b"script", 5 * 10**7)
            self.assertEqual((Path(tmp) / "key.pem.reserved").read_text().split(), ["aa" * 32 + ":1", "bb" * 32 + ":1"])
            self.assertNotEqual(spent[0][0], spent[1][0])

    def test_a_route_lock_spends_exactly_the_coin_received_before(self):
        key = "02" + "11" * 32
        with tempfile.TemporaryDirectory() as tmp:
            node = public_swap.PearlWithKey({"chain": "pearl", "kind": "pearld", "rpcPort": 1, "cookie": "x",
                                             "minerPublic": key, "minerKey": str(Path(tmp) / "key.pem")})
            own = node.new_spk().hex()
            fee = node.cfg["fees"][0]  # public_swap.FEES when it runs; the laboratory fees here
            coins = [{"txid": "aa" * 32, "outputIndex": 0, "script": own, "satoshis": 10**9, "height": 10},
                     {"txid": "bb" * 32, "outputIndex": 0, "script": own, "satoshis": 49_998_000, "height": 99}]
            with mock.patch.object(node, "coins", return_value=coins), \
                    mock.patch.object(node, "height", return_value=100), \
                    mock.patch.object(node, "lock_spk", return_value=b"\x51\x20" + b"\x33" * 32), \
                    mock.patch.object(public_swap, "FileKey"), \
                    mock.patch.object(public_swap, "serialize_witness_tx", side_effect=lambda *a: a) as tx, \
                    mock.patch.object(public_swap.taproot, "sign_with_key", return_value=b"s" * 64):
                self.assertEqual(public_swap.coin_value(node, "bb" * 32 + ":0"), 49_998_000)
                with self.assertRaisesRegex(Fail, "all of it"):  # the amount must take the whole coin, fee aside
                    node.fund_exact(b"script", 49_998_000, "bb" * 32 + ":0")
                node.fund_exact(b"script", 49_998_000 - fee, "bb" * 32 + ":0")
                _, inputs, outputs, *_ = tx.call_args.args
                self.assertEqual([(i["txid"], i["vout"]) for i in inputs], [("bb" * 32, 0)], "not the larger coin")
                self.assertEqual(outputs, [(49_998_000 - fee, b"\x51\x20" + b"\x33" * 32)], "no change")
                with self.assertRaisesRegex(Fail, "not an unspent coin"):
                    public_swap.coin_value(node, "cc" * 32 + ":0")

    def test_terms(self):
        terms = {"version": 1, "network": "public-test", "long": "bitcoin", "short": "bitcoin-cash", "feeBps": 0,
                 "alice": "a", "bob": "b", "longStart": 100, "shortStart": 100, "longLock": 134, "shortLock": 114}
        public_swap.check_terms(terms)
        for bad in ({"network": "regtest"}, {"network": "main"}, {"feeBps": 1}, {"longLock": 115}):
            with self.assertRaises(Fail):
                public_swap.check_terms(terms | bad)
        with self.assertRaises(Fail):  # the laboratory engine itself still refuses public terms
            LAB_CHECK(terms)

    def test_both_modes_have_a_safe_order(self):
        for blocks in public_swap.BLOCKS.values():
            for short in public_swap.SHORTS:
                self.assertTrue(swap_engine.safe_order("bitcoin", blocks["long"], short, blocks[short]))
        for (long, short), modes in public_swap.OTHER_PAIRS.items():
            for long_blocks, short_blocks in modes.values():
                self.assertTrue(swap_engine.safe_order(long, long_blocks, short, short_blocks))

    def test_other_directions_hold_with_measured_block_times(self):
        # Signet up to 3 x 600 s, Pearl testnet2 down to 120 s: Bob's refund still opens first.
        worst = {"bitcoin": (600, 1800), "pearl": (120, 260), "zcash": (20, 35), "dogecoin": (30, 60)}
        for (long, short), modes in public_swap.OTHER_PAIRS.items():
            for long_blocks, short_blocks in modes.values():
                self.assertLess(short_blocks * worst[short][1] + swap_engine.SAFETY_SECONDS,
                                long_blocks * worst[long][0], (long, short))

    def test_alice_can_still_lock_at_the_start(self):
        # the engine refuses to lock with too few short blocks left: such a swap could never start
        for long, short in [("bitcoin", s) for s in public_swap.SHORTS] + list(public_swap.OTHER_PAIRS):
            for mode in ("settle", "refund"):
                self.assertGreater(public_swap.blocks(mode, long, short)[1],
                                   swap_engine.CLAIM_MARGIN + swap_engine.MIN_CONF, (long, short, mode))

    def test_other_directions_terms(self):
        for (long, short) in public_swap.OTHER_PAIRS:
            long_blocks, short_blocks = public_swap.blocks("settle", long, short)
            public_swap.check_terms({"version": 1, "network": "public-test", "long": long, "short": short,
                                     "feeBps": 0, "alice": "a", "bob": "b", "longStart": 0, "shortStart": 0,
                                     "longLock": long_blocks, "shortLock": short_blocks})
        with self.assertRaises(Fail):  # not offered: Litecoin leading against Bitcoin
            public_swap.blocks("settle", "litecoin", "bitcoin")

    def test_every_fee_leaves_most_of_the_amount(self):
        for chain, fees in public_swap.FEES.items():
            self.assertLess(max(fees) * 4, public_swap.AMOUNT[chain])


if __name__ == "__main__":
    unittest.main()
