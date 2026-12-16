"""Regression cases for changes between a private refund preflight and submission."""
from decimal import Decimal
import hashlib
import unittest

from qualify_fee_plan import Payment, submit_payment, try_funding


TIP = "a" * 64
FUNDING = "b" * 64
REFUND = "c" * 64
REPLACED = "d" * 64
SCRIPT = "5120" + "e" * 64
RAW = "010203"
WTXID = hashlib.sha256(hashlib.sha256(bytes.fromhex(RAW)).digest()).digest()[::-1].hex()


class Observer:
    """A deterministic RPC model. No node, wallet, or network is consulted."""

    def __init__(self, name, trace, height=104):
        self.name = name
        self.trace = trace
        self.tip = {"chain": "regtest", "blocks": height, "headers": height, "bestblockhash": TIP}
        self.rate = Decimal("0.00001000")
        self.pool = []
        self.previous = {"bestblock": TIP, "confirmations": 4, "coinbase": False,
                         "value": Decimal("0.01"), "scriptPubKey": {"hex": SCRIPT}}
        self.input_spend = {"txid": FUNDING, "vout": 0}
        self.admission = {"allowed": True, "txid": REFUND, "wtxid": WTXID,
                          "vsize": 138, "fees": {"base": Decimal("0.00001500")}}
        self.after_admission = lambda: None

    def rpc(self, method, *params):
        self.trace.append((self.name, method))
        if method == "getblockchaininfo":
            return self.tip.copy()
        if method == "getnetworkinfo":
            return {"relayfee": self.rate}
        if method == "getrawmempool":
            return self.pool.copy()
        if method == "gettxout":
            if params != (FUNDING, 0, False):
                raise AssertionError("expected chain-only lookup of the exact funding output")
            return self.previous
        if method == "gettxspendingprevout":
            if params != ([{"txid": FUNDING, "vout": 0}],):
                raise AssertionError("expected mempool spending status for the exact funding output")
            return [self.input_spend]
        if method == "testmempoolaccept":
            self.after_admission()
            return [self.admission]
        if method == "sendrawtransaction":
            txid = self.admission["txid"]
            self.pool = [txid]
            return txid
        raise AssertionError(method)


class ObserverAdmissionTests(unittest.TestCase):
    def setUp(self):
        self.trace = []
        self.a = Observer("a", self.trace)
        self.b = Observer("b", self.trace)
        self.payment = Payment(RAW, REFUND, (FUNDING, 1_000_000, SCRIPT), 138, 1_500)

    def submit(self, *, replaceable=None, background=frozenset()):
        submit_payment([self.a, self.b], "regtest", 104, TIP, [1_000, 1_000], self.payment,
                       replaceable=replaceable, background=background)

    def assert_no_send(self):
        self.assertFalse(any(method == "sendrawtransaction" for _, method in self.trace))

    def test_refusal_by_second_observer_happens_before_any_submission(self):
        # Pearl omits the optional allowed field for a rejected transaction.
        self.b.admission = {"txid": REFUND, "wtxid": WTXID, "reject-reason": "lab relay policy rejected payment"}
        with self.assertRaisesRegex(RuntimeError, "admission or transaction identity"):
            self.submit()
        self.assertIn(("a", "testmempoolaccept"), self.trace)
        self.assertIn(("b", "testmempoolaccept"), self.trace)
        self.assert_no_send()

    def test_reorg_at_same_height_after_admission_stops_submission(self):
        self.b.after_admission = lambda: self.b.tip.update(bestblockhash="f" * 64)
        with self.assertRaisesRegex(RuntimeError, "tip differs"):
            self.submit()
        self.assert_no_send()

    def test_header_height_apparently_ahead_stops_submission(self):
        self.a.tip["headers"] = 105
        with self.assertRaisesRegex(RuntimeError, "tip differs"):
            self.submit()
        self.assert_no_send()

    def test_invalid_or_inconsistent_confirmed_prevout_stops_submission(self):
        cases = [None, {**self.b.previous, "confirmations": 0},
                 {**self.b.previous, "confirmations": True},
                 {**self.b.previous, "bestblock": "f" * 64},
                 {**self.b.previous, "value": Decimal("0.01000001")}]
        for invalid in cases:
            with self.subTest(prevout=invalid):
                self.b.previous = invalid
                with self.assertRaisesRegex(RuntimeError, "exact payment prevout"):
                    self.submit()
        self.assert_no_send()

    def test_foreign_mempool_entry_stops_submission(self):
        self.b.pool = ["f" * 64]
        with self.assertRaisesRegex(RuntimeError, "unexpected payment"):
            self.submit(replaceable=REPLACED)
        self.assert_no_send()

    def test_even_an_allowed_mempool_state_change_requires_fresh_checks(self):
        self.a.pool = [REPLACED]
        self.b.after_admission = self.a.pool.clear
        with self.assertRaisesRegex(RuntimeError, "mempool changed after admission"):
            self.submit(replaceable=REPLACED)
        self.assert_no_send()

    def test_known_background_order_does_not_change_the_observed_state(self):
        first, second = "1" * 64, "2" * 64
        self.a.pool = [first, second]
        self.b.pool = [second, first]
        self.b.after_admission = self.a.pool.reverse
        self.submit(background=frozenset({first, second}))
        self.assertEqual(self.a.pool, [REFUND])
        self.assertEqual(self.b.pool, [REFUND])

    def test_background_change_after_admission_refuses_before_any_send(self):
        first = "1" * 64
        self.a.pool = [first]
        self.b.pool = [first]
        self.b.after_admission = self.a.pool.clear
        with self.assertRaisesRegex(RuntimeError, "unexpected payment"):
            self.submit(background=frozenset({first}))
        self.assert_no_send()

    def test_candidate_must_not_be_treated_as_background(self):
        with self.assertRaisesRegex(RuntimeError, "payment included in workload"):
            self.submit(background=frozenset({REFUND}))
        self.assert_no_send()

    def test_even_known_background_cannot_spend_the_funding_output(self):
        first = "1" * 64
        self.a.pool = [first]
        self.b.pool = [first]
        self.b.input_spend["spendingtxid"] = first
        with self.assertRaisesRegex(RuntimeError, "workload spends the payment input"):
            self.submit(background=frozenset({first}))
        self.assert_no_send()

    def test_relay_floor_changed_after_admission_stops_submission(self):
        self.b.after_admission = lambda: setattr(self.a, "rate", Decimal("0.0002"))
        with self.assertRaisesRegex(RuntimeError, "relay floor changed"):
            self.submit()
        self.assert_no_send()

    def test_malformed_relay_floor_is_not_coerced(self):
        self.b.rate = True
        with self.assertRaisesRegex(RuntimeError, "invalid relay fee"):
            self.submit()
        self.assert_no_send()

    def test_admission_requires_exact_witness_id_numeric_fee_and_boolean(self):
        original = self.b.admission.copy()
        for update in ({"allowed": 1}, {"txid": "f" * 64}, {"wtxid": "f" * 64},
                       {"vsize": 138.0}, {"fees": {"base": Decimal("0.00001501")}}):
            with self.subTest(update=update):
                self.b.admission = {**original, **update}
                with self.assertRaisesRegex(RuntimeError, "private (observer admission|admission differs)"):
                    self.submit()
        self.assert_no_send()

    def test_known_replacement_requires_both_admissions_before_first_send(self):
        self.a.pool = [REPLACED]
        self.submit(replaceable=REPLACED)
        self.assertEqual(self.a.pool, [REFUND])
        self.assertEqual(self.b.pool, [REFUND])
        writes = [entry for entry in self.trace if entry[1] in {"testmempoolaccept", "sendrawtransaction"}]
        self.assertEqual(writes, [("a", "testmempoolaccept"), ("b", "testmempoolaccept"),
                                  ("a", "sendrawtransaction"), ("b", "sendrawtransaction")])
        self.assertEqual(self.trace[self.trace.index(("a", "sendrawtransaction")) - 1],
                         ("a", "getblockchaininfo"))

    def test_failed_funding_checkpoint_check_leaves_both_mempools_empty(self):
        plan = {"network": "regtest", "funding": RAW, "fundingTxid": FUNDING,
                "maxRefundFeeGrains": 3_000}
        quotes = [{"FeeGrains": 1_500, "Vsize": 138, "ChildFeeGrains": 2_000, "ChildVsize": 112}]
        for node in (self.a, self.b):
            node.tip.update(blocks=100, headers=100)
            node.previous = None
            node.admission.update(txid=FUNDING)
        self.b.after_admission = lambda: self.b.tip.update(blocks=99, headers=99)
        with self.assertRaisesRegex(RuntimeError, "tip differs"):
            try_funding([self.a, self.b], plan, quotes, TIP)
        self.assertEqual(self.a.pool, self.b.pool)
        self.assert_no_send()


if __name__ == "__main__":
    unittest.main()
