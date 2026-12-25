"""Offline checks of the Ethereum and Solana legs, their terms and their signer (no node needed)."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

from lab_nodes import CHAINS, EphemeralKey, Fail  # noqa: E402
import account_terms  # noqa: E402
import eth_leg  # noqa: E402
import signer_service  # noqa: E402
import sol_leg  # noqa: E402
import swap_engine as se  # noqa: E402

SECRET = b"s" * 32
G = bytes.fromhex("0279be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798")


def lock(chain="ethereum", **over):
    n = account_terms.SIZES[chain]
    return account_terms.describe(**({"chain": chain, "network": "1337", "contract": "c1" * n, "claimer": "aa" * n,
                                      "refunder": "bb" * n, "hash": hashlib.sha256(SECRET).hexdigest(),
                                      "amount": 1000, "lock": 500} | over))


class TermsTest(unittest.TestCase):
    def test_only_the_canonical_description_is_read(self):
        raw = lock()
        self.assertEqual(account_terms.describe(**account_terms.parse(raw)), raw)
        for bad in (raw + b" ", raw.replace(b":", b": ", 1), raw.replace(b"1000", b"1000.0"), raw.replace(b'"lock"', b'"Lock"'),
                    raw.replace(b"aa", b"AA"), b"{}"):
            with self.assertRaises(ValueError):
                account_terms.parse(bad)

    def test_impossible_terms_are_refused(self):
        for over in ({"claimer": "bb" * 20}, {"amount": 0}, {"amount": True}, {"lock": -1}, {"contract": "00" * 20},
                     {"hash": "00" * 32}, {"network": "a b"}, {"chain": "bitcoin"}):
            with self.assertRaises((ValueError, KeyError)):
                lock(**over)


class EthereumTest(unittest.TestCase):
    def test_known_values(self):
        self.assertEqual(eth_leg.keccak(b"").hex(), "c5d2460186f7233c927e7db2dcc703c0e500b653ca82273b7bfad8045d85a470")
        self.assertEqual(eth_leg.address(G), "7e5f4552091a69125d5dfcb7b8c2659029395bdf")  # private key 1
        # Examples of the RLP specification
        self.assertEqual(eth_leg.rlp([b"cat", b"dog"]).hex(), "c88363617483646f67")
        self.assertEqual(eth_leg.rlp(b"Lorem ipsum dolor sit amet, consectetur adipisicing elit")[:2].hex(), "b838")
        self.assertEqual([eth_leg.rlp(x).hex() for x in (0, 15, 1024, [])], ["80", "0f", "820400", "c0"])

    def test_selectors_are_those_of_the_contract(self):
        for name, selector in (("lock(bytes32,address,uint256)", eth_leg.LOCK),
                               ("claim(bytes32,uint256,address,address,uint256)", eth_leg.CLAIM),
                               ("refund(bytes32,uint256,address,address,uint256)", eth_leg.REFUND)):
            self.assertEqual(eth_leg.keccak(name.encode())[:4].hex(), selector)

    def test_signature_is_checked_against_the_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            key, other = EphemeralKey(Path(tmp), "a"), EphemeralKey(Path(tmp), "b")
            tx = eth_leg.fields(lock(), "refund", 0, 10**9)
            sig = key.sign(eth_leg.digest(tx))[:-1]
            self.assertEqual(eth_leg.signed(tx, sig, key.public)[1][0], 2)
            with self.assertRaises(ValueError):
                eth_leg.signed(tx, sig, other.public)

    def test_changed_code_is_refused(self):
        code = bytes.fromhex(eth_leg.artifact()["runtime"])
        self.assertTrue(eth_leg.runtime_matches(code))
        self.assertFalse(eth_leg.runtime_matches(code[:-1] + bytes([code[-1] ^ 1])))
        self.assertFalse(eth_leg.runtime_matches(b""))

    def test_final_mark_beats_depth(self):
        side = object.__new__(se.Side)
        self.assertEqual(side.conf({"tip": 100, "final": 40}, 50), 1)
        self.assertEqual(side.conf({"tip": 100, "final": 60}, 50), 51)
        self.assertEqual(side.conf({"tip": 100}, 50), 51)


class SolanaTest(unittest.TestCase):
    def test_base58_and_curve(self):
        self.assertEqual(sol_leg.b58(bytes(32)), "1" * 32)
        self.assertEqual(sol_leg.unb58(sol_leg.b58(b"\0" + b"x" * 31)), b"\0" + b"x" * 31)
        self.assertTrue(sol_leg.on_curve(bytes.fromhex("58" + "66" * 31)))  # base point of Ed25519

    def test_wrong_secret_or_payer_is_never_built(self):
        for args in (("claim", b"a" * 32, b"x" * 32), ("lock", b"a" * 32, b"")):
            with self.assertRaises(ValueError):
                sol_leg.build(lock("solana"), args[0], args[1], bytes(32), 1, args[2])


class SignerTest(unittest.TestCase):
    """The surface reachable through the socket."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.key = EphemeralKey(Path(tmp.name), "key")
        self.sol = signer_service.SolanaKey(Path(tmp.name) / "ed25519.pem", create=True)
        self.own = signer_service.accounts(self.key, self.sol)
        rule = {"network": "1337", "maxLock": 1000, "maxFee": 50}
        self.policy = signer_service.check_policy({c: rule | {"contract": "c1" * account_terms.SIZES[c]}
                                                   for c in ("ethereum", "solana")})

    def ask(self, chain, wanted, over=None, /, **request):
        mine = {"claimer" if wanted == "claim" else "refunder": self.own[chain]}
        base = {"op": "sign_account", "chain": chain, "lock": lock(chain, **(mine | (over or {}))).hex(), "action": wanted,
                "price": 10, "preimage": SECRET.hex() if wanted == "claim" else "", "nonce": 0, "blockhash": "11" * 32}
        return signer_service.answer(base | request, self.key, self.policy, self.sol)

    def test_signs_the_three_actions_and_nothing_else(self):
        for chain in ("ethereum", "solana"):
            size, thief = account_terms.SIZES[chain], "dd" * account_terms.SIZES[chain]
            for action in ("lock", "claim", "refund"):
                self.assertIn("sig", self.ask(chain, action), (chain, action))
                role = "claimer" if action == "claim" else "refunder"
                for over in ({"contract": "ee" * size}, {"network": "1"}, {role: thief}):
                    self.assertIn("refused", self.ask(chain, action, over), (chain, action, over))
                for request in ({"price": 51}, {"price": 0}, {"price": 1.5}, {"action": "transfer"}, {"lock": "00"},
                                {"chain": "bitcoin"}):
                    self.assertIn("refused", self.ask(chain, action, **request), (chain, action, request))
            self.assertIn("refused", self.ask(chain, "lock", {"amount": 1001}))
            self.assertIn("refused", self.ask(chain, "claim", preimage="00" * 32))
        self.assertIn("refused", self.ask("ethereum", "refund", nonce=-1))
        self.assertIn("refused", self.ask("solana", "refund", blockhash="11"))

    def test_a_bare_digest_cannot_be_signed_for_these_chains(self):
        self.assertIn("refused", signer_service.answer({"op": "sign", "chain": "ethereum", "sighash": "eip1559"},
                                                       self.key, self.policy, self.sol))


class EngineTermsTest(unittest.TestCase):
    def terms(self, **over):
        key = {"alice": G, "bob": b"\x03" + G[1:]}
        accounts = {p: {"ethereum": eth_leg.address(k)} for p, k in key.items()}
        base = dict(long="litecoin", short="ethereum", secret_hash=b"h" * 32, **key, long_height=100, short_height=100,
                    long_blocks=100, short_blocks=350, accounts=accounts,
                    contracts={"ethereum": {"network": "1337", "address": "c1" * 20}})
        return se.make_terms(**(base | over))

    def test_each_party_claims_and_refunds_its_own_side(self):
        t = self.terms()
        short = account_terms.parse(se.scripts(t)["short"])
        self.assertEqual((short["claimer"], short["refunder"]),
                         (t["accounts"]["alice"]["ethereum"], t["accounts"]["bob"]["ethereum"]))
        self.assertEqual(short["amount"], CHAINS["ethereum"]["amount"])

    def test_foreign_address_or_missing_contract_is_refused(self):
        with self.assertRaises(Fail):
            self.terms(contracts=None)
        with self.assertRaises(Fail):
            self.terms(accounts={"alice": {"ethereum": "aa" * 20}, "bob": {"ethereum": "bb" * 20}})
        with self.assertRaises(Fail):  # a pair without any account chain takes neither
            self.terms(short="zcash", short_blocks=36)


if __name__ == "__main__":
    unittest.main()
