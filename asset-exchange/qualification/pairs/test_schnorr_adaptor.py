"""Run with: python3 -m unittest test_schnorr_adaptor (from this directory)."""
import os
import secrets
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

import schnorr_adaptor as sa  # noqa: E402
import taproot  # noqa: E402


def draw():
    return 1 + secrets.randbelow(taproot.N - 1)


class AdaptorTest(unittest.TestCase):
    def setUp(self):
        self.d, self.t, self.m = draw(), draw(), os.urandom(32)
        self.p, self.enc = sa.xonly(self.d), sa.compress(taproot._mul(taproot.G, self.t))

    def test_complete_and_reveal_for_every_parity(self):
        seen = set()
        for _ in range(40):
            d, t = draw(), draw()
            enc = sa.compress(taproot._mul(taproot.G, t))
            e = sa.encrypt_sign(d, self.m, enc)
            sig = sa.complete(e, t)
            self.assertTrue(taproot.schnorr_verify(sa.xonly(d), self.m, sig))
            self.assertEqual(sa.reveal(e, sig, enc), t)
            seen.add((e[0], enc[0], taproot._mul(taproot.G, d)[1] & 1))
        self.assertEqual(len({s[0] for s in seen}), 2)
        self.assertGreaterEqual(len(seen), 6)

    def test_encrypted_signature_is_not_a_signature(self):
        e = sa.encrypt_sign(self.d, self.m, self.enc)
        self.assertFalse(taproot.schnorr_verify(self.p, self.m, e[1:]))
        self.assertFalse(taproot.schnorr_verify(self.p, self.m, sa.complete(e, draw())))

    def test_any_change_is_refused(self):
        e = sa.encrypt_sign(self.d, self.m, self.enc)
        self.assertTrue(sa.encrypt_verify(self.p, self.m, self.enc, e))
        for i in range(65):
            bad = e[:i] + bytes([e[i] ^ 1]) + e[i + 1:]
            self.assertFalse(sa.encrypt_verify(self.p, self.m, self.enc, bad), i)
        other = sa.compress(taproot._mul(taproot.G, draw()))
        self.assertFalse(sa.encrypt_verify(self.p, self.m, other, e))
        self.assertFalse(sa.encrypt_verify(self.p, os.urandom(32), self.enc, e))
        self.assertFalse(sa.encrypt_verify(other[1:], self.m, self.enc, e))
        self.assertFalse(sa.encrypt_verify(self.p, self.m, self.enc, e + b"\0"))
        self.assertFalse(sa.encrypt_verify(self.p, self.m, self.enc, b""))

    def test_reveal_refuses_a_foreign_signature(self):
        e = sa.encrypt_sign(self.d, self.m, self.enc)
        with self.assertRaises(ValueError):
            sa.reveal(e, taproot.schnorr_sign(self.d, self.m, os.urandom(32)), self.enc)
        with self.assertRaises(ValueError):
            sa.reveal(e, sa.complete(e, draw()), self.enc)

    def test_nonce_is_never_reused(self):
        self.assertEqual(len({sa.encrypt_sign(self.d, self.m, self.enc)[:33] for _ in range(20)}), 20)

    def test_contracts(self):
        a, b = sa.xonly(draw()), sa.xonly(draw())
        lock = sa.lock_contract(a, b, 200)
        self.assertEqual(lock.leaves["refund"][:5].hex(), "02c800b275")  # 200 needs a sign byte
        self.assertEqual(sa.lock_contract(a, b, 20).leaves["refund"][:4].hex(), "0114b275")
        self.assertNotEqual(lock.spk, sa.lock_contract(b, a, 200).spk)
        self.assertNotEqual(lock.spk, sa.lock_contract(a, b, 201).spk)
        for n in (0, 16, 65536):
            with self.assertRaises(ValueError):
                sa.lock_contract(a, b, n)


if __name__ == "__main__":
    unittest.main()
