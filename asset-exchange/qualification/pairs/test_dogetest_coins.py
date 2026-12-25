"""Mining test coins: compact targets, DigiShield and the coinbase height."""
import unittest

import dogetest_coins as d


class DogetestCoinsTest(unittest.TestCase):
    def test_difficulty_of_real_testnet_blocks(self):
        # heights 68210811 to 68210813, read on 2026-12-25
        before, last = {"time": 1798216759, "bits": "1e0fffff"}, {"time": 1798216828, "bits": "1e0e6665"}
        self.assertEqual(hex(d.next_bits(last, before, last["time"] + 30)), "0x1e0ea3d5")
        self.assertEqual(hex(d.next_bits(last, before, last["time"] + 121)), "0x1e0fffff")

    def test_compact_form(self):
        for bits in (0x1E0FFFFF, 0x1E08EDAA, 0x1D00FFFF):
            self.assertEqual(d.bits_of(d.target_of(bits)), bits)

    def test_coinbase_height(self):
        self.assertIn(bytes([4]) + (68210819).to_bytes(4, "little"), d.coinbase(68210819, b"\x51"))
        self.assertIn(bytes([2]) + (200).to_bytes(2, "little"), d.coinbase(200, b"\x51"))  # sign bit


if __name__ == "__main__":
    unittest.main()
