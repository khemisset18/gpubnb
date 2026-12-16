"""XMR adaptor-signature swaps under a chain-A reorg (BasicSwap, MIT, Regtest).

Copied into BasicSwap's tests/basicswap/extended/ by the CI workflow.

Scenario: the leader's chain-A lock transaction (BTC or LTC) confirms, then
the block that holds it is invalidated on every node of that chain while the
swap is in progress (mining paused, as in upstream test_run.py's reorg
test). The lock drops back to the mempool, is re-mined on the new branch,
and the swap must still complete on both sides with no manual action.
If the node drops the lock instead (its reject reason is logged), the test
checks safety: the follower never sends the XMR lock and the leader's coins
stay unspent.
"""
import logging
import os
import random
import sys
import threading

from basicswap.basicswap import BidStates, Coins, SwapTypes
from tests.basicswap.util.common import wait_for_bid, wait_for_offer
from basicswap.rpc_xmr import callrpc_xmr, callrpc_xmr2
from tests.basicswap.test_xmr import (
    NUM_XMR_NODES, XMR_BASE_RPC_PORT, callnoderpc, pause_event, test_delay_event,
)
from tests.basicswap.test_btc_xmr import TestBTC as _BTCHarness
from tests.basicswap.test_ltc_xmr import TestLTC as _LTCHarness


def _evidence(line: str) -> None:
    logging.warning(line)
    with open(os.environ.get("GPUBNB_EVIDENCE", "/tmp/gpubnb-evidence.txt"), "a") as out:
        out.write(line + "\n")


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gpubnb_lock_watcher import LockWatcher  # noqa: E402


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

    def _start_swap(self):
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
        return coin_from, sc, bid_id

    def _reorg_a_lock(self, coin_from, sc, bid_id):
        txid = self._a_lock_confirmed(sc[0], bid_id)
        pause_event.clear()
        try:
            info = self.callnoderpc("getrawtransaction", [txid, True])
            block, raw = info["blockhash"], info["hex"]
            inputs = [(v["txid"], v["vout"]) for v in info["vin"]]
            for node in range(len(self._chain_daemons())):
                callnoderpc(node, "invalidateblock", [block], base_rpc_port=self.base_rpc_port)
            after = self.callnoderpc("getrawtransaction", [txid, True])
            assert after.get("confirmations", 0) == 0, "lock still confirmed after reorg"
            in_pool = txid in self.callnoderpc("getrawmempool")
            reason = None
            if not in_pool:
                reason = self.callnoderpc("testmempoolaccept", [[raw]])[0].get("reject-reason")
            _evidence(f"GPUBNB_REORG {coin_from.name} a_lock={txid} invalidated_block={block} "
                            f"back_in_mempool={in_pool} reject_reason={reason}")
        except BaseException:
            pause_event.set()
            raise
        return txid, block, raw, inputs, in_pool, reason

    def test_gpubnb_a_lock_reorged_mid_swap(self):
        coin_from, sc, bid_id = self._start_swap()
        txid, block, raw, inputs, in_pool, reason = self._reorg_a_lock(coin_from, sc, bid_id)
        pause_event.set()

        if in_pool:
            # The lock is re-mined on the new branch: the swap must complete untouched.
            wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.SWAP_COMPLETED, wait_for=420)
            wait_for_bid(test_delay_event, sc[1], bid_id, BidStates.SWAP_COMPLETED, sent=True, wait_for=420)
            final = self.callnoderpc("getrawtransaction", [txid, True])
            assert final.get("blockhash") not in (None, block), "lock not re-mined on the new branch"
            _evidence(f"GPUBNB_REORG_RESULT completed_after_reorg a_lock_reconfirmed={final['blockhash']}")
            return

        # The node dropped the lock (e.g. a coinbase input became immature again).
        # Safety, not liveness: the follower must never send the XMR lock while
        # chain A holds no lock, and the leader's coins must still be unspent.
        test_delay_event.wait(180)
        follower_bid = sc[1].getBid(bid_id)
        assert follower_bid.xmr_b_lock_tx is None or not follower_bid.xmr_b_lock_tx.txid, \
            "follower sent the XMR lock although chain A holds no lock"
        for prev_txid, prev_vout in inputs:
            assert self.callnoderpc("gettxout", [prev_txid, prev_vout, True]) is not None, \
                "leader input spent elsewhere"
        _evidence(f"GPUBNB_REORG_RESULT safe_stall xmr_lock_not_sent leader_inputs_unspent reason={reason}")


    def test_gpubnb_a_lock_reorged_with_watcher(self):
        """Same reorg, with the GPUbnb watcher running: liveness must be restored."""
        coin_from, sc, bid_id = self._start_swap()
        txid, block, raw, inputs, in_pool, reason = self._reorg_a_lock(coin_from, sc, bid_id)
        watcher = LockWatcher(lambda m, p: self.callnoderpc(m, p), txid, raw, inputs=inputs)
        first = watcher.poll()  # mining still paused: rebroadcast happens on the reorged tip
        stop = threading.Event()
        thread = threading.Thread(target=watcher.run, args=(stop, 2.0), daemon=True)
        thread.start()
        pause_event.set()
        try:
            wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.SWAP_COMPLETED, wait_for=420)
            wait_for_bid(test_delay_event, sc[1], bid_id, BidStates.SWAP_COMPLETED, sent=True, wait_for=420)
        finally:
            stop.set()
            thread.join(10)
        final = self.callnoderpc("getrawtransaction", [txid, True])
        assert final.get("blockhash") not in (None, block), "lock not re-mined on the new branch"
        assert first in ("rebroadcast", "in_mempool"), f"watcher first poll {first} {watcher.log}"
        _evidence(f"GPUBNB_WATCHER {coin_from.name} a_lock={txid} back_in_mempool={in_pool} "
                  f"first_poll={first} polls[{watcher.summary()}] completed_after_reorg "
                  f"a_lock_reconfirmed={final['blockhash']}")

    def test_gpubnb_xmr_lock_reorged_mid_swap(self):
        """Reorg on the Monero side: the follower's XMR lock block is popped on every node."""
        coin_from, sc, bid_id = self._start_swap()
        for _ in range(600):
            lock_b = sc[0].getBid(bid_id).xmr_b_lock_tx
            if lock_b and lock_b.txid and lock_b.chain_height:
                break
            test_delay_event.wait(1)
        else:
            raise AssertionError("XMR lock never seen confirmed by the leader")
        pause_event.clear()
        try:
            xtxid = lock_b.txid.hex()
            height = int(lock_b.chain_height)
            leader_state = sc[0].getBid(bid_id).state
            blob = callrpc_xmr2(XMR_BASE_RPC_PORT + 1, "get_transactions",
                                {"txs_hashes": [xtxid], "decode_as_json": False})["txs"][0]["as_hex"]
            popped = []
            for i in range(NUM_XMR_NODES):
                port = XMR_BASE_RPC_PORT + i
                count = callrpc_xmr(port, "get_block_count")["count"]
                n = count - height
                assert n >= 1, f"node {i}: lock height {height} not below count {count}"
                callrpc_xmr2(port, "pop_blocks", {"nblocks": n})
                popped.append(n)
            pool = callrpc_xmr2(XMR_BASE_RPC_PORT + 1, "get_transaction_pool_hashes").get("tx_hashes") or []
            in_pool = xtxid in pool
            relayed = None
            if not in_pool:
                relayed = callrpc_xmr2(XMR_BASE_RPC_PORT + 1, "send_raw_transaction",
                                       {"tx_as_hex": blob, "do_not_relay": False}).get("status")
            _evidence(f"GPUBNB_XMR_REORG {coin_from.name} xmr_lock={xtxid} height={height} "
                      f"popped={popped} leader_state={leader_state} back_in_pool={in_pool} "
                      f"rebroadcast_status={relayed}")
        finally:
            pause_event.set()

        wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.SWAP_COMPLETED, wait_for=600)
        wait_for_bid(test_delay_event, sc[1], bid_id, BidStates.SWAP_COMPLETED, sent=True, wait_for=600)
        _evidence(f"GPUBNB_XMR_REORG_RESULT completed_after_xmr_reorg leader_state_at_reorg={leader_state}")


class TestGpubnbBtcXmrHardening(_ReorgScenario, _BTCHarness):
    __test__ = True


class TestGpubnbLtcXmrHardening(_ReorgScenario, _LTCHarness):
    __test__ = True
