import unittest

from segwit_htlc_swap import Fail, check_timeouts


class TimeoutOrdering(unittest.TestCase):
    def test_bob_refund_must_open_well_before_alice(self):
        check_timeouts(48, 6)
        check_timeouts(40, 6)
        for alice, bob in ((20, 20), (24, 6), (6, 6), (0, 0)):
            with self.assertRaises(Fail):
                check_timeouts(alice, bob)

    def test_dogecoin_counter_leg(self):
        from segwit_htlc_swap import BOB_LOCK_BLOCKS, ORDER_GRID
        check_timeouts(48, BOB_LOCK_BLOCKS["dogecoin"], "dogecoin")
        for alice, bob in ORDER_GRID["dogecoin"][0]:
            with self.assertRaises(Fail):
                check_timeouts(alice, bob, "dogecoin")
        for alice, bob in ORDER_GRID["dogecoin"][1]:
            check_timeouts(alice, bob, "dogecoin")

    def test_bitcoin_long_against_dogecoin(self):
        from segwit_htlc_swap import ALICE_LOCK_BLOCKS, BOB_LOCK_BLOCKS, ORDER_GRID
        check_timeouts(ALICE_LOCK_BLOCKS["bitcoin"], BOB_LOCK_BLOCKS["dogecoin"], "dogecoin", "bitcoin")
        refused, accepted = ORDER_GRID[("bitcoin", "dogecoin")]
        for alice, bob in refused:
            with self.assertRaises(Fail):
                check_timeouts(alice, bob, "dogecoin", "bitcoin")
        for alice, bob in accepted:
            check_timeouts(alice, bob, "dogecoin", "bitcoin")


if __name__ == "__main__":
    unittest.main()
