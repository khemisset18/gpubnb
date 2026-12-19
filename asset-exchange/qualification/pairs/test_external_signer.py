"""Offline checks of the external signer policy (no node needed)."""
import hashlib
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

from candidate_htlc import build_synthetic_htlc_script  # noqa: E402
from external_signer import ExternalKey  # noqa: E402
from native_regtest import Fail  # noqa: E402


class Policy(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.a, cls.b = ExternalKey(20_000), ExternalKey(20_000)
        cls.dest = bytes.fromhex("0014" + "11" * 20)
        cls.a.allow(cls.dest)
        cls.a.seal()
        cls.b.allow(cls.dest)
        cls.b.seal()
        cls.script = build_synthetic_htlc_script(hashlib.sha256(b"x" * 32).digest(), cls.a.public, cls.b.public, 500)
        cls.inputs = [{"txid": "ab" * 32, "vout": 0, "sequence": 0xfffffffe}]

    @classmethod
    def tearDownClass(cls):
        cls.a.destroy()
        cls.b.destroy()

    def req(self, signer=None, **over):
        base = dict(sighash="bip143", script=self.script, amount=100_000, inputs=self.inputs,
                    outputs=[(90_000, self.dest)], locktime=0, branch="claim")
        base.update(over)
        return (signer or self.a).try_sign(**base)

    def test_signs_allowed_claim(self):
        self.assertIn("sig", self.req())

    def test_refuses_other_output(self):
        self.assertIn("refused", self.req(outputs=[(90_000, bytes.fromhex("0014" + "22" * 20))]))

    def test_refuses_fee_above_cap(self):
        self.assertIn("refused", self.req(outputs=[(10_000, self.dest)]))

    def test_refuses_early_refund(self):
        self.assertIn("refused", self.req(self.b, branch="refund", locktime=499))
        self.assertIn("sig", self.req(self.b, branch="refund", locktime=500))

    def test_refuses_a_branch_of_the_other_party(self):
        self.assertIn("does not hold", self.req(self.a, branch="refund", locktime=500)["refused"])
        self.assertIn("does not hold", self.req(self.b, branch="claim")["refused"])

    def test_refuses_a_second_input(self):
        # The fee cap is computed from the HTLC amount: value from another input would escape it.
        two = [*self.inputs, {"txid": "cd" * 32, "vout": 1, "sequence": 0xfffffffe}]
        self.assertIn("exactly one input", self.req(inputs=two)["refused"])

    def test_every_chain_digest_is_distinct(self):
        sigs = {}
        for kind, hashtype in (("bip143", "01"), ("legacy", "01"), ("zip244", "01"), ("forkid", "41"), ("bip341", "01")):
            extra = {"consensusBranch": 0x77190AD9} if kind == "zip244" else {}
            sigs[kind] = self.req(sighash=kind, **extra)["sig"]
            self.assertTrue(sigs[kind].endswith(hashtype), kind)
        self.assertEqual(len(set(sigs.values())), 5)

    def test_refuses_non_template_script(self):
        self.assertIn("refused", self.req(script=b"\x51"))

    def test_allow_after_seal_refused(self):
        self.assertIn("refused", self.a._ask({"op": "allow", "spk": "00"}))

    def test_client_raises(self):
        with self.assertRaises(Fail):
            self.a.sign_spend(sighash="bip143", script=self.script, amount=100_000, inputs=self.inputs,
                              outputs=[(1, self.dest)], locktime=0, branch="claim")


if __name__ == "__main__":
    unittest.main()
