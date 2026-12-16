"""XMR adaptor-signature swaps under a chain-A reorg (BasicSwap, MIT, Regtest).

Copied into BasicSwap's tests/basicswap/extended/ by the CI workflow.

Scenario: the leader's chain-A lock transaction (BTC or LTC) confirms, then
the block that holds it is invalidated on every node of that chain while the
swap is in progress (mining paused, as in upstream test_run.py's reorg
test). The lock drops back to the mempool, is re-mined on the new branch,
and the swap must still complete on both sides with no manual action
(BasicSwap rebroadcasts the lock if the node dropped it).
"""
import random

from basicswap.basicswap import BidStates, Coins, SwapTypes
from tests.basicswap.util.common import wait_for_bid, wait_for_offer
from tests.basicswap.test_xmr import callnoderpc, pause_event, test_delay_event
from tests.basicswap.test_btc_xmr import TestBTC as _BTCHarness
from tests.basicswap.test_ltc_xmr import TestLTC as _LTCHarness


class _ReorgScenario:
    def _chain_daemons(self):
        return self.ltc_daemons if self.test_coin_from == Coins.LTC else self.btc_daemons

    def _a_lock_confirmed(self, client, bid_id, timeout=240):
        for _ in range(timeout):
            lock = client.getBid(bid_id).xmr_a_lock_tx
            if lock and lock.txid and lock.chain_height:
                return lock.txid.hex()
            test_delay_event.wait(1)
        raise AssertionError("chain A lock never confirmed")

    def test_gpubnb_a_lock_reorged_mid_swap(self):
        coin_from = self.test_coin_from
        sc = self.swap_clients
        ci_from = sc[0].ci(coin_from)
        ci_to = sc[0].ci(Coins.XMR)
        self.prepare_balance(coin_from, 100.0, 1800, 1801)

        amount = ci_from.make_int(random.uniform(0.1, 1.0), r=1)
        rate = ci_to.make_int(random.uniform(0.2, 2.0), r=1)
        offer_id = sc[0].postOffer(coin_from, Coins.XMR, amount, rate, amount, SwapTypes.XMR_SWAP)
        wait_for_offer(test_delay_event, sc[1], offer_id)
        offer = sc[1].listOffers(filters={"offer_id": offer_id})[0]
        bid_id = sc[1].postXmrBid(offer_id, offer.amount_from)
        wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.BID_RECEIVED, wait_for=90)
        sc[0].acceptBid(bid_id)

        txid = self._a_lock_confirmed(sc[0], bid_id)
        pause_event.clear()
        try:
            block = self.callnoderpc("getrawtransaction", [txid, True])["blockhash"]
            for node in range(len(self._chain_daemons())):
                callnoderpc(node, "invalidateblock", [block], base_rpc_port=self.base_rpc_port)
            after = self.callnoderpc("getrawtransaction", [txid, True])
            assert after.get("confirmations", 0) == 0, "lock still confirmed after reorg"
            # Core may or may not keep the disconnected lock in its mempool;
            # either way BasicSwap has to get it confirmed again on its own.
            in_pool = txid in self.callnoderpc("getrawmempool")
            print(f"GPUBNB_REORG {coin_from.name} a_lock={txid} invalidated_block={block} "
                  f"back_in_mempool={in_pool}", flush=True)
        finally:
            pause_event.set()

        wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.SWAP_COMPLETED, wait_for=420)
        wait_for_bid(test_delay_event, sc[1], bid_id, BidStates.SWAP_COMPLETED, sent=True, wait_for=420)
        final = self.callnoderpc("getrawtransaction", [txid, True])
        assert final.get("blockhash") not in (None, block), "lock not re-mined on the new branch"


class TestGpubnbBtcXmrHardening(_ReorgScenario, _BTCHarness):
    __test__ = True


class TestGpubnbLtcXmrHardening(_ReorgScenario, _LTCHarness):
    __test__ = True
