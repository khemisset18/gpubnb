"""Offline checks of the swap engine, its journal, its signer and the Zcash/BCH digests (no node needed)."""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

import legs  # noqa: E402
import signer_service  # noqa: E402
import swap_engine as se  # noqa: E402
import taproot  # noqa: E402
from lab_nodes import CHAINS, EphemeralKey, Fail  # noqa: E402

# Regtest transaction accepted and mined by zebrad 8.0.1+git.ffb7970; the txid is the node's.
V5_TXID = "6ddc4b0d50949f1dd3c7ff45527be31a8c1cd75eb89f632c17624de62427d371"
V5_RAW = bytes.fromhex(
    "050000800a27a7269230e142000000000000000001f3d3ffc871ca0d87c79a7384c1aa029dbfd88e1852dd830c48a59fd85c0e45"
    "27000000006b483045022100985beb0dffe87c73fe706261732c6685e91e3f3ae6ee6a69c23e54f32363111c0220365ea39f232a"
    "d6819db0969c9ef4ed68d3e8e574ddc4e83af289fecc54cd9c56012103b6903869074dd50d370f4b6fbc4c277cb53bae06f19250"
    "ebb3810cc07b1b1f33feffffff0240420f000000000017a9144e944b03e84fdc97f2fb68cb62b73d000ef5be7187c0df30250000"
    "00001976a91485efbf6b3d3cebb11530e136ba72c6907d9338f888ac000000")


def terms(**over):
    base = dict(long="litecoin", short="zcash", secret_hash=b"h" * 32, alice=b"\x02" + b"a" * 32,
                bob=b"\x03" + b"b" * 32, long_height=100, short_height=100, long_blocks=48, short_blocks=36)
    return se.make_terms(**(base | over))


class JournalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "journal.jsonl"
        j = se.Journal(self.path)
        j.append("OPEN", a=1)
        j.append("FUND", txid="t")

    def test_reopens_with_the_same_records(self):
        self.assertEqual(se.Journal(self.path).last("FUND"), {"txid": "t"})

    def test_torn_last_line_is_dropped_but_kept_aside(self):
        with open(self.path, "ab") as f:
            f.write(b'{"seq": 2, "pre')
        j = se.Journal(self.path)
        self.assertEqual(len(j.records), 2)
        self.assertEqual((self.path.parent / "journal.jsonl.torn-2").read_bytes(), b'{"seq": 2, "pre')
        j.append("CLAIM_SHORT", level=0)
        self.assertEqual(len(se.Journal(self.path).records), 3)

    def test_altered_or_removed_line_is_refused(self):
        good = self.path.read_bytes()
        self.path.write_bytes(good.replace(b'"t"', b'"u"'))
        with self.assertRaises(se.JournalCorrupt):
            se.Journal(self.path)
        self.path.write_bytes(good.split(b"\n", 1)[1])
        with self.assertRaises(se.JournalCorrupt):
            se.Journal(self.path)


class TermsTest(unittest.TestCase):
    def test_zcash_blocks_last_25_seconds(self):
        self.assertEqual(CHAINS["zcash"]["seconds"], 25)  # ZIP 218, since NU7

    def test_order_holds_with_unlucky_blocks(self):
        terms()
        with self.assertRaises(Fail):  # 4200 s against 2700 s: enough on average, not with unlucky blocks
            terms(long_blocks=28, short_blocks=36 * 2)

    def test_no_commission_and_no_public_network(self):
        with self.assertRaises(Fail):
            se.check_terms(terms() | {"feeBps": 1})
        with self.assertRaises(Fail):
            se.check_terms(terms() | {"network": "mainnet"})


class SignerTest(unittest.TestCase):
    """answer() is the whole surface reachable through the socket."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.key = EphemeralKey(Path(cls.tmp.name), "key")
        cls.dest = legs.p2sh_spk(b"home").hex()
        cls.policy = signer_service.check_policy({"zcash": {"allowed": [cls.dest], "maxFee": 40_000}})
        t = terms(alice=cls.key.public)
        cls.request = {"op": "sign", "chain": "zcash", "sighash": "zip244", "script": se.scripts(t)["short"].hex(),
                       "amount": 1_000_000, "inputs": [{"txid": "ab" * 32, "vout": 0, "sequence": 1}],
                       "outputs": [[960_000, cls.dest]], "locktime": 0, "branch": "claim",
                       "consensusBranch": 0x42E13092}

    @classmethod
    def tearDownClass(cls):
        cls.key.destroy()
        cls.tmp.cleanup()

    def ask(self, **over):
        return signer_service.answer(self.request | over, self.key, self.policy)

    def test_signs_what_the_policy_allows(self):
        self.assertIn("sig", self.ask())

    def test_refuses_everything_else(self):
        other = legs.p2sh_spk(b"thief").hex()
        for over in ({"outputs": [[960_000, other]]}, {"outputs": [[900_000, self.dest]]}, {"chain": "bitcoin"},
                     {"sighash": "legacy"}, {"op": "allow", "spk": other}, {"op": "export"}, {"script": "51"},
                     {"branch": "refund", "locktime": 10_000}, {"inputs": []}, {"amount": "x"}):
            self.assertIn("refused", self.ask(**over), over)


class StuckSpendTest(unittest.TestCase):
    """Fee ladder, with a fake chain: a spend found on chain without its journal must still be sped up."""

    def spend(self, tips, journal):
        side = mock.Mock(chain="bitcoin", cfg=CHAINS["bitcoin"], amount=CHAINS["bitcoin"]["amount"])
        side.spend_of.return_value = {"txid": "aa", "height": None, "pushes": []}
        side.send.return_value = {"ok": True, "errors": []}
        node = mock.Mock()
        node.spend.return_value = b"raw"
        side.live = [node]
        engine = object.__new__(se.Engine)
        engine.side, engine.dest, engine.signer = {"long": side}, {"long": b""}, None
        engine.terms, engine.notes, engine.journal = {"longLock": 10}, [], journal
        for tip in tips:
            side.tip = tip
            engine._spend("long", ("aa", 0), "refund")
        return [c.kwargs["fee"] for c in node.spend.call_args_list]

    def test_spend_sent_before_the_journal_was_lost_is_sped_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            fees = self.spend([10, 11, 12], se.Journal(Path(tmp) / "j"))
        self.assertEqual(fees, [CHAINS["bitcoin"]["fees"][1]])


class DigestTest(unittest.TestCase):
    def test_v5_txid_matches_the_node(self):
        tx = legs.parse_transparent_v5(V5_RAW)
        self.assertEqual(legs.v5_txid(tx["branch"], tx["inputs"], tx["outputs"], tx["locktime"], tx["expiry"]), V5_TXID)
        self.assertEqual(legs.serialize_v5(tx["branch"], tx["inputs"], tx["scriptSigs"], tx["outputs"],
                                           tx["locktime"], tx["expiry"]), V5_RAW)

    def test_shielded_or_trailing_data_is_refused(self):
        for raw in (V5_RAW[:-3] + b"\x01\x00\x00", V5_RAW + b"\x00", V5_RAW[:-1]):
            with self.assertRaises(ValueError):
                legs.parse_transparent_v5(raw)

    def test_zcash_signature_is_bound_to_the_network_upgrade(self):
        inputs, out = [{"txid": "ab" * 32, "vout": 0, "sequence": 1}], [(1, b"")]
        self.assertNotEqual(*(legs.zip244_sighash(b, inputs, 0, [(2, b"")], out, 0) for b in (0x77190AD9, 0x42E13092)))

    def test_template_checks_the_size_of_the_secret(self):
        for script in se.scripts(terms(secret_hash=hashlib.sha256(b"s" * 32).digest())).values():
            self.assertEqual(script[:5].hex(), "6382012088")  # IF SIZE 32 EQUALVERIFY


class TaprootTest(unittest.TestCase):
    def test_bip340_vectors(self):
        for secret, public, aux, message, sig in (
            ("3", "F9308A019258C31049344F85F89D5229B531C845836F99B08601F113BCE036F9", "00" * 32, "00" * 32,
             "E907831F80848D1069A5371B402410364BDF1C5F8307B0084C55F1CE2DCA8215"
             "25F66A4A85EA8B71E482A74F382D2CE5EBEEE8FDB2172F477DF4900D310536C0"),
            ("B7E151628AED2A6ABF7158809CF4F3C762E7160F38B4DA56A784D9045190CFEF",
             "DFF1D77F2A671C5F36183726DB2341BE58FEAE1DA2DECED843240F7B502BA659", "00" * 31 + "01",
             "243F6A8885A308D313198A2E03707344A4093822299F31D0082EFA98EC4E6C89",
             "6896BD60EEAE296DB48A229FF71DFE071BDE413E6D43F917DC8DCF8C78DE3341"
             "8906D11AC976ABCCB20B091292BFF4EA897EFCB639EA871CFA95F6DE339E4B0A")):
            sig, message = bytes.fromhex(sig), bytes.fromhex(message)
            self.assertEqual(taproot.schnorr_sign(int(secret, 16), message, bytes.fromhex(aux)), sig)
            self.assertTrue(taproot.schnorr_verify(bytes.fromhex(public), message, sig))
            self.assertFalse(taproot.schnorr_verify(bytes.fromhex(public), b"\x01" + message[1:], sig))

    def test_leaves_keep_the_rules_of_the_template(self):
        t = terms()
        leaf = taproot.leaves(se.scripts(t)["short"])
        self.assertTrue(leaf["claim"].startswith(bytes.fromhex("82012088a820" + t["secretHash"])))  # SIZE 32
        self.assertIn(bytes.fromhex(t["alice"])[1:], leaf["claim"])
        self.assertIn(b"\xb1\x75\x20" + bytes.fromhex(t["bob"])[1:], leaf["refund"])  # CLTV DROP <key>

    def test_only_private_addresses(self):
        with self.assertRaises(ValueError):
            taproot.address(b"\x51\x20" + b"a" * 32, "prl")


if __name__ == "__main__":
    unittest.main()
