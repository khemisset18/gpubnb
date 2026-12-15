"""DOGE <-> XMR adaptor-signature swap on Regtest nodes (BasicSwap, MIT).

Copied into BasicSwap's tests/basicswap/extended/ by the CI workflow and
run against the pinned BasicSwap commit. Reuses the upstream Dogecoin
Regtest harness and starts monerod as well.

DOGE has no SegWit, so the lock transaction's txid could in theory be
malleated by a miner before it confirms; the pre-signed refund chain
spends that txid. These scenarios show what works on Regtest; they do not
prove the protocol safe against a malleating miner (see the audit doc).
"""
from basicswap.basicswap import Coins
from tests.basicswap.extended.test_doge import Test as _DogeHarness


class TestGpubnbDogeXmr(_DogeHarness):
    __test__ = True
    start_xmr_nodes = True
    test_coin_from = Coins.DOGE
    test_coin_to = Coins.XMR

    def test_gpubnb_01_doge_to_xmr(self):
        self.do_test_01_full_swap(Coins.DOGE, Coins.XMR)

    def test_gpubnb_02_xmr_to_doge(self):
        self.do_test_01_full_swap(Coins.XMR, Coins.DOGE)

    def test_gpubnb_03_leader_recovers_doge_lock(self):
        self.do_test_02_leader_recover_a_lock_tx(Coins.DOGE, Coins.XMR)

    def test_gpubnb_04_follower_recovers_doge_lock(self):
        self.do_test_03_follower_recover_a_lock_tx(Coins.DOGE, Coins.XMR)

    def test_gpubnb_05_follower_recovers_xmr_lock(self):
        self.do_test_04_follower_recover_b_lock_tx(Coins.DOGE, Coins.XMR)
