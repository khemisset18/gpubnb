"""Offline checks of the LTC/ZEC time-lock ordering (no node needed)."""
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin"), str(HERE.parent / "zcash")]

import zec_ltc_swap as swap  # noqa: E402


class Ordering(unittest.TestCase):
    def test_refuses_close_timeouts(self):
        for alice, bob in ((12, 12), (16, 12), (12, 24)):
            with self.assertRaises(swap.Fail):
                swap.check_timeouts(alice, bob)

    def test_accepts_safe_timeouts(self):
        swap.check_timeouts(24, 12)
        swap.check_timeouts(48, 12)

    def test_dogecoin_leg(self):
        with self.assertRaises(swap.Fail):
            swap.check_timeouts(40, 12, "dogecoin")
        swap.check_timeouts(45, 12, "dogecoin")
        swap.check_timeouts(swap.OTHER_LOCK_BLOCKS["dogecoin"], 12, "dogecoin")

    def test_bitcoin_leg(self):
        with self.assertRaises(swap.Fail):
            swap.check_timeouts(4, 12, "bitcoin")
        swap.check_timeouts(5, 12, "bitcoin")
        swap.check_timeouts(swap.OTHER_LOCK_BLOCKS["bitcoin"], 12, "bitcoin")


if __name__ == "__main__":
    unittest.main()
