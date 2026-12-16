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
        cls.script = build_synthetic_htlc_script(hashlib.sha256(b"x" * 32).digest(), cls.a.public, cls.b.public, 500)
        cls.inputs = [{"txid": "ab" * 32, "vout": 0, "sequence": 0xfffffffe}]

    @classmethod
    def tearDownClass(cls):
        cls.a.destroy()
        cls.b.destroy()

    def req(self, **over):
        base = dict(sighash="bip143", script=self.script, amount=100_000, inputs=self.inputs,
                    outputs=[(90_000, self.dest)], locktime=0, branch="claim")
        base.update(over)
        return self.a.try_sign(**base)

    def test_signs_allowed_claim(self):
        self.assertIn("sig", self.req())

    def test_refuses_other_output(self):
        self.assertIn("refused", self.req(outputs=[(90_000, bytes.fromhex("0014" + "22" * 20))]))

    def test_refuses_fee_above_cap(self):
        self.assertIn("refused", self.req(outputs=[(10_000, self.dest)]))

    def test_refuses_early_refund(self):
        self.assertIn("refused", self.req(branch="refund", locktime=499))
        self.assertIn("sig", self.req(branch="refund", locktime=500))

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
