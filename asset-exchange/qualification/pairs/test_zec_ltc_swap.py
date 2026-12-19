"""Offline checks of the LTC/ZEC time-lock ordering (no node needed)."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin"), str(HERE.parent / "zcash")]

import zec_ltc_swap as swap  # noqa: E402


class Ordering(unittest.TestCase):
    def test_refuses_close_timeouts(self):
        for alice, bob in ((12, 36), (16, 36), (12, 72)):
            with self.assertRaises(swap.Fail):
                swap.check_timeouts(alice, bob)

    def test_accepts_safe_timeouts(self):
        swap.check_timeouts(24, 36)
        swap.check_timeouts(48, 36)

    def test_zcash_blocks_are_25_seconds(self):
        self.assertEqual(swap.BLOCK_SECONDS["zcash"], 25)  # ZIP 218, active with NU7

    def test_dogecoin_leg(self):
        with self.assertRaises(swap.Fail):
            swap.check_timeouts(40, 36, "dogecoin")
        swap.check_timeouts(45, 36, "dogecoin")
        swap.check_timeouts(swap.OTHER_LOCK_BLOCKS["dogecoin"], 36, "dogecoin")

    def test_bitcoin_leg(self):
        with self.assertRaises(swap.Fail):
            swap.check_timeouts(4, 36, "bitcoin")
        swap.check_timeouts(5, 36, "bitcoin")
        swap.check_timeouts(swap.OTHER_LOCK_BLOCKS["bitcoin"], 36, "bitcoin")


if __name__ == "__main__":
    unittest.main()
