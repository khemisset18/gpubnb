"""DOGE <-> XMR on BasicSwap (MIT): the incompatibility is checked, not hidden.

Copied into BasicSwap's tests/basicswap/extended/ by the CI workflow and run
on the upstream Dogecoin Regtest harness with monerod started.

Run 49454189123 tried a real DOGE -> XMR and XMR -> DOGE swap: BasicSwap
refused both ("DOGE -> XMR is not currently supported"). DOGE has no SegWit;
the adaptor protocol's pre-signed refund chain spends the lock txid, which a
miner can malleate before it confirms. GPUbnb therefore records XMR/DOGE as
BLOCKED. This test keeps the refusal under watch: if a future BasicSwap
release starts accepting the pair, the test fails and the pair has to be
re-qualified from scratch.
"""
import pytest

from basicswap.basicswap import Coins, SwapTypes
from tests.basicswap.extended.test_doge import Test as _DogeHarness


class TestGpubnbDogeXmr(_DogeHarness):
    __test__ = True
    start_xmr_nodes = True
    test_coin_from = Coins.DOGE
    test_coin_to = Coins.XMR

    def test_gpubnb_refuses_doge_xmr_both_directions(self):
        sc = self.swap_clients[0]
        for coin_from, coin_to in ((Coins.DOGE, Coins.XMR), (Coins.XMR, Coins.DOGE)):
            with pytest.raises(ValueError, match="not currently supported"):
                sc.validateSwapType(coin_from, coin_to, SwapTypes.XMR_SWAP)

    def test_gpubnb_btc_xmr_still_allowed_on_same_harness(self):
        # Control: the refusal is specific to DOGE, not a broken harness.
        self.swap_clients[0].validateSwapType(Coins.BTC, Coins.XMR, SwapTypes.XMR_SWAP)
