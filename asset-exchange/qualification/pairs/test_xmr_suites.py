"""Contracts and signatures of the direct swaps against Monero, without any node."""
import unittest

from lab_nodes import Fail  # first: it makes the modules of the other coins importable
from coincurve.keys import PrivateKey
import legs
from xmr_direct_engine import check_terms
from xmr_suites import SUITES, Zcash

TERMS = {"version": 1, "network": "regtest", "feeBps": 0, "amount": 10_000_000, "xmr": 10**12, "t1": 32, "t2": 17,
         "start": 130, "branch": 0x77190AD8, "nonce": "00" * 16}


def secret() -> int:
    return int.from_bytes(PrivateKey().secret, "big")


class SuitesTest(unittest.TestCase):
    def deal(self, suite, **changes):
        alice, bob = secret(), secret()
        deal = suite.deal(suite.key(alice), suite.key(bob), ("ab" * 32, 0), suite.new_pay(secret()),
                          suite.new_pay(secret()), TERMS | changes)
        return alice, bob, deal

    def test_an_encrypted_signature_is_useless_until_completed_and_then_reveals_the_share(self):
        for pair, suite in SUITES.items():
            with self.subTest(pair):
                alice, _, deal = self.deal(suite)
                share = PrivateKey()
                point, digest = share.public_key.format(), deal.digest("claim")
                encrypted = suite.encrypt_sign(alice, digest, point)
                self.assertTrue(suite.encrypt_verify(suite.key(alice), digest, point, encrypted))
                self.assertFalse(suite.encrypt_verify(suite.key(alice), deal.digest("refund"), point, encrypted))
                self.assertFalse(suite.encrypt_verify(suite.key(alice), digest, PrivateKey().public_key.format(), encrypted))
                self.assertFalse(suite.verify(suite.key(alice), digest, encrypted[:64]))
                signature = suite.complete(encrypted, share.secret)
                self.assertTrue(suite.verify(suite.key(alice), digest, signature))
                self.assertEqual(suite.reveal(encrypted, signature + b"\x01", point), share.secret)

    def test_altered_or_malformed_signatures_are_refused_without_a_crash(self):
        for pair, suite in SUITES.items():
            with self.subTest(pair):
                alice, _, deal = self.deal(suite)
                digest, key = deal.digest("refund"), suite.key(alice)
                good = suite.sign(alice, digest)
                self.assertTrue(suite.verify(key, digest, good))
                for bad in (b"", b"\0", good[:-1], bytes([good[0] ^ 1]) + good[1:], good[:-1] + bytes([good[-1] ^ 1])):
                    self.assertFalse(suite.verify(key, digest, bad))

    def test_zcash_identifiers_do_not_depend_on_signatures(self):
        alice, bob, deal = self.deal(Zcash)
        digest = deal.digest("refund")
        raws = [deal.raw("refund", Zcash.sign(alice, digest), s) for s in (Zcash.sign(bob, digest), b"\x30" * 70)]
        self.assertNotEqual(*raws)
        for raw in raws:
            tx = legs.parse_transparent_v5(raw)
            self.assertEqual(legs.v5_txid(tx["branch"], tx["inputs"], tx["outputs"], tx["locktime"]), deal.txid("refund"))

    def test_zcash_delays_are_absolute_heights_carried_by_the_transactions(self):
        _, _, deal = self.deal(Zcash)
        self.assertEqual({k: deal.txs[k][3] for k in deal.txs}, {"claim": 0, "refund": 162, "recover": 0, "punish": 179})
        self.assertIn(b"\x02\xb3\x00\xb1\x75", deal.refund.script)  # 179 CHECKLOCKTIMEVERIFY DROP

    def test_terms_with_a_fee_a_real_network_or_short_delays_are_refused(self):
        for pair in SUITES:
            check_terms(TERMS | {"pair": pair})
            for change in ({"feeBps": 1}, {"network": "mainnet"}, {"t1": 15}, {"t2": 16}, {"amount": 1000}, {"pair": "DOGE/XMR"}):
                with self.subTest(pair=pair, change=change), self.assertRaises((Fail, KeyError)):
                    check_terms(TERMS | {"pair": pair} | change)
        with self.assertRaises(Fail):  # absolute delays also cover the set-up
            check_terms(TERMS | {"pair": "ZEC/XMR", "t1": 22})


if __name__ == "__main__":
    unittest.main()
