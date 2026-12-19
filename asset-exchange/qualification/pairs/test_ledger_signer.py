"""Offline checks of the Ledger gateway: what the screen must show, transaction parsing, signature check."""
import hashlib
import tempfile
import unittest
from pathlib import Path

import ledger_signer as ledger
from lab_nodes import EphemeralKey, Fail
from legs import compact, dsha, serialize_outputs


class LedgerSignerTest(unittest.TestCase):
    def test_public_address_vectors(self):
        program = bytes.fromhex("751e76e8199196d454941c45d1b3a323f1433bd6")
        # BIP 173
        self.assertEqual(ledger.shown_address("bitcoin", b"\x00\x14" + program),
                         "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx")
        self.assertEqual(ledger.shown_address("litecoin", b"\x00\x14" + program)[:7], "ltc1qw5")
        # Bitcoin Cash address specification
        h = bytes.fromhex("76a04053bda0a88bda5177b86a15c3b29f559873")
        self.assertEqual(ledger.shown_address("bitcoin-cash", b"\x76\xa9\x14" + h + b"\x88\xac"),
                         "qpm2qsznhks23z7629mms6s4cwef74vcwvy22gdx6a")
        self.assertEqual(ledger.shown_address("bitcoin-cash", b"\xa9\x14" + h + b"\x87"),
                         "ppm2qsznhks23z7629mms6s4cwef74vcwvn0h829pq")
        with self.assertRaises(Fail):
            ledger.shown_address("dogecoin", b"\x00\x14" + program)

    def test_amounts_as_displayed(self):
        self.assertEqual([ledger.coins(v) for v in (1, 100_000_000, 99_999_700, 1_000_00000000)],
                         ["0.00000001", "1", "0.999997", "1000"])

    def test_witness_is_stripped(self):
        inputs = b"\x01" + b"\x11" * 36 + b"\x00" + b"\xff" * 4
        outputs = compact(1) + serialize_outputs([(5, b"\x51")])
        plain = b"\x02\0\0\0" + inputs + outputs + bytes(4)
        segwit = b"\x02\0\0\0" + b"\0\x01" + inputs + outputs + b"\x01\x01\xaa" + bytes(4)
        self.assertEqual(ledger.parse(plain), ledger.parse(segwit))
        with self.assertRaises(Fail):
            ledger.parse(plain[:50])

    def test_a_signature_for_another_digest_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            key = EphemeralKey(Path(tmp), "k")
            digest = hashlib.sha256(b"spend").digest()
            raw = key.sign(digest)[:-1]
            r, s = ledger.verify(key.public, digest, raw)
            self.assertEqual(ledger.verify(key.public, digest, ledger.der(r, ledger.taproot.N - s))[0], r)
            with self.assertRaises(Fail):
                ledger.verify(key.public, dsha(b"other"), raw)
            key.destroy()


if __name__ == "__main__":
    unittest.main()
