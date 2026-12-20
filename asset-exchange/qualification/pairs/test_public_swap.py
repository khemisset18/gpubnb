"""The public runner must refuse every main network and must not weaken the laboratory engine."""
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import swap_engine
from lab_nodes import CHAINS, Fail

LAB_CHECK, LAB_FEES = swap_engine.check_terms, {c: v["fees"] for c, v in CHAINS.items()}
import public_swap  # noqa: E402

swap_engine.check_terms = LAB_CHECK
for _chain, _fees in LAB_FEES.items():
    CHAINS[_chain]["fees"] = _fees


class PublicSwapTest(unittest.TestCase):
    def test_main_networks_are_refused(self):
        for short, kind in (("bitcoin-cash", "bchn"), ("litecoin", "litecoind"), ("zcash", "zebrad")):
            self.refuses_main_networks(short, kind)

    def refuses_main_networks(self, short, kind):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nodes.json"
            path.write_text(json.dumps([{"chain": c, "kind": k, "rpcPort": 1, "cookie": "x"}
                                        for c, k in (("bitcoin", "bitcoind"), (short, kind))]))
            for network in ("main", "chip", "regtest", ""):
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

    def test_every_fee_leaves_most_of_the_amount(self):
        for chain, fees in public_swap.FEES.items():
            self.assertLess(max(fees) * 4, public_swap.AMOUNT[chain])


if __name__ == "__main__":
    unittest.main()
