import unittest

from segwit_htlc_swap import Fail, check_timeouts


class TimeoutOrdering(unittest.TestCase):
    def test_bob_refund_must_open_well_before_alice(self):
        check_timeouts(48, 6)
        check_timeouts(40, 6)
        for alice, bob in ((20, 20), (24, 6), (6, 6), (0, 0)):
            with self.assertRaises(Fail):
                check_timeouts(alice, bob)


if __name__ == "__main__":
    unittest.main()
