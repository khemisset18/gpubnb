"""BIP143 official vector (native P2WPKH, second input) for segwit_v0."""
import struct
import unittest

from segwit_v0 import bip143_digest, compact, serialize_witness_tx, p2wsh_script_pubkey


class Bip143Vector(unittest.TestCase):
    # https://github.com/bitcoin/bips/blob/master/bip-0143.mediawiki  "Native P2WPKH"
    def test_native_p2wpkh_vector(self):
        inputs = [
            {"txid": bytes.fromhex("fff7f7881a8099afa6940d42d1e7f6362bec38171ea3edf433541db4e4ad969f")[::-1].hex(),
             "vout": 0, "sequence": 0xffffffee},
            {"txid": bytes.fromhex("ef51e1b804cc89d182d279655c3aa89e815b1b309fe287d9b2b55d57b90ec68a")[::-1].hex(),
             "vout": 1, "sequence": 0xffffffff},
        ]
        outputs = [
            (112340000, bytes.fromhex("76a9148280b37df378db99f66f85c95a783a76ac7a6d5988ac")),
            (223450000, bytes.fromhex("76a9143bde42dbee7e4dbe6a21b2d50ce2f0167faa815988ac")),
        ]
        code = bytes.fromhex("76a9141d0f172a0ecb48aee1be1f2687d2963ae33f71a188ac")
        digest = bip143_digest(1, inputs, 1, code, 600000000, outputs, 0x11)
        self.assertEqual(digest.hex(), "c37af31116d1b27caf68aae9e3ac82f1477929014d5b917657d0eb49478cb670")

    def test_rejects_other_hashtypes(self):
        with self.assertRaises(ValueError):
            bip143_digest(2, [{"txid": "00" * 32, "vout": 0, "sequence": 0}], 0, b"", 1, [], 0, hashtype=0x81)

    def test_serialisation_shape(self):
        raw = serialize_witness_tx(2, [{"txid": "11" * 32, "vout": 3, "sequence": 0xfffffffe}],
                                   [(1000, p2wsh_script_pubkey(b"\x51"))], [[b"\x01", b""]], 450)
        self.assertEqual(raw[:6], struct.pack("<i", 2) + b"\x00\x01")
        self.assertEqual(raw[-4:], struct.pack("<I", 450))
        self.assertIn(compact(2) + b"\x01\x01\x00", raw)


if __name__ == "__main__":
    unittest.main()
