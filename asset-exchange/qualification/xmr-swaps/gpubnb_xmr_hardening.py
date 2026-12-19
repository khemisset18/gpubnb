"""XMR adaptor-signature swaps under reorgs and node crashes (BasicSwap, MIT, Regtest).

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
from basicswap import config as cfg
from basicswap.bin.run import startDaemon, startXmrDaemon
from tests.basicswap.util.common import make_rpc_func, wait_for_bid, wait_for_offer, waitForRPC
from basicswap.rpc_xmr import callrpc_xmr, callrpc_xmr2
from tests.basicswap.test_xmr import (
    NUM_XMR_NODES, TEST_DIR, XMR_BASE_RPC_PORT, callnoderpc, pause_event, test_delay_event, waitForXMRNode,
)
from tests.basicswap.test_btc_xmr import TestBTC as _BTCHarness
from tests.basicswap.test_ltc_xmr import TestLTC as _LTCHarness


def _evidence(line: str) -> None:
    logging.warning(line)
    with open(os.environ.get("GPUBNB_EVIDENCE", "/tmp/gpubnb-evidence.txt"), "a") as out:
        out.write(line + "\n")


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gpubnb_lock_sidecar import LockSidecar, http_json  # noqa: E402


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
        """Same reorg, with the GPUbnb sidecar attached to the leader's BasicSwap API.

        The sidecar finds the bid through BasicSwap's JSON API, captures the
        signed chain-A lock from the node, and rebroadcasts it after the reorg.
        """
        coin_from, sc, bid_id = self._start_swap()
        api = "http://127.0.0.1:1800"
        car = LockSidecar(lambda path: http_json(api + path),
                          lambda path, body: http_json(api + path, body),
                          lambda m, p: self.callnoderpc(m, p))
        stop = threading.Event()
        thread = threading.Thread(target=car.run, args=(stop, 1.0), daemon=True)
        thread.start()
        try:
            txid = self._a_lock_confirmed(sc[0], bid_id)
            for _ in range(60):
                if bid_id.hex() in car.watchers:
                    break
                test_delay_event.wait(1)
            else:
                raise AssertionError("sidecar never attached to the bid")
            # Hold the sidecar during the reorg so the node's own mempool
            # behaviour is measured first; then let it act on the reorged tip.
            stop.set()
            thread.join(10)
            txid, block, raw, inputs, in_pool, reason = self._reorg_a_lock(coin_from, sc, bid_id)
            stop = threading.Event()
            thread = threading.Thread(target=car.run, args=(stop, 1.0), daemon=True)
            thread.start()
            test_delay_event.wait(5)  # mining still paused
            watcher = car.watchers[bid_id.hex()]
            if not in_pool:
                assert any(st == "rebroadcast" for st, _ in watcher.log), f"sidecar did not rebroadcast {watcher.log}"
            assert watcher.txid == txid and watcher.raw_hex == raw, "sidecar captured another lock"
            pause_event.set()
            wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.SWAP_COMPLETED, wait_for=420)
            wait_for_bid(test_delay_event, sc[1], bid_id, BidStates.SWAP_COMPLETED, sent=True, wait_for=420)
        finally:
            pause_event.set()
            stop.set()
            thread.join(10)
        final = self.callnoderpc("getrawtransaction", [txid, True])
        assert final.get("blockhash") not in (None, block), "lock not re-mined on the new branch"
        _evidence(f"GPUBNB_WATCHER {coin_from.name} via=basicswap_http_sidecar a_lock={txid} "
                  f"node_restored_lock={in_pool} polls[{watcher.summary()}] "
                  f"completed_after_reorg a_lock_reconfirmed={final['blockhash']}")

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


    def test_gpubnb_xmr_lock_reorged_after_release(self):
        """Monero reorg after the leader released the chain-A lock spend (state >= 12).

        From that point the follower can take the chain-A coins, so the leader
        must still be able to sweep the XMR lock once it is re-mined.
        """
        coin_from, sc, bid_id = self._start_swap()
        paused = False
        try:
            for _ in range(3000):
                bid = sc[0].getBid(bid_id)
                # BidStates is not ordered by progress (27, 28 are message states):
                # compare against explicit states only.
                if not paused and bid.state == BidStates.XMR_SWAP_NOSCRIPT_COIN_LOCKED:
                    pause_event.clear()  # slow the swap down around the release
                    paused = True
                if bid.state in (BidStates.XMR_SWAP_LOCK_RELEASED, BidStates.XMR_SWAP_SCRIPT_TX_REDEEMED,
                                 BidStates.XMR_SWAP_NOSCRIPT_TX_REDEEMED) \
                        and bid.xmr_b_lock_tx and bid.xmr_b_lock_tx.chain_height:
                    break
                assert bid.state != BidStates.SWAP_COMPLETED, "swap completed before the reorg point"
                test_delay_event.wait(0.2)
            else:
                raise AssertionError("leader never released the chain-A lock spend")
            pause_event.clear()
            leader_state = int(bid.state)
            lock_b = bid.xmr_b_lock_tx
            xtxid, height = lock_b.txid.hex(), int(lock_b.chain_height)
            popped = []
            for i in range(NUM_XMR_NODES):
                port = XMR_BASE_RPC_PORT + i
                n = callrpc_xmr(port, "get_block_count")["count"] - height
                assert n >= 1
                callrpc_xmr2(port, "pop_blocks", {"nblocks": n})
                popped.append(n)
            pool = callrpc_xmr2(XMR_BASE_RPC_PORT + 1, "get_transaction_pool_hashes").get("tx_hashes") or []
            _evidence(f"GPUBNB_XMR_REORG_AFTER_RELEASE {coin_from.name} xmr_lock={xtxid} height={height} "
                      f"popped={popped} leader_state={leader_state} back_in_pool={xtxid in pool} pool_size={len(pool)}")
        finally:
            pause_event.set()

        wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.SWAP_COMPLETED, wait_for=900)
        wait_for_bid(test_delay_event, sc[1], bid_id, BidStates.SWAP_COMPLETED, sent=True, wait_for=900)
        _evidence(f"GPUBNB_XMR_REORG_AFTER_RELEASE_RESULT completed leader_state_at_reorg={leader_state}")


    def _kill_and_restart(self, kind, index, down=20):
        """SIGKILL one node while the swap clients keep running, then start it again on its own data."""
        daemons = self.xmr_daemons if kind == "xmr" else self._chain_daemons()
        # monerod and its wallet RPC alternate in xmr_daemons
        slot = index * 2 if kind == "xmr" else index
        process = daemons[slot].handle
        process.kill()
        process.wait()
        test_delay_event.wait(down)
        node_dir = os.path.join(TEST_DIR, f"{kind}_{index}")
        if kind == "xmr":
            daemons[slot] = startXmrDaemon(node_dir, cfg.XMR_BINDIR, cfg.XMRD)
            waitForXMRNode(index)
        else:
            ltc = kind == "ltc"
            daemons[slot] = startDaemon(node_dir, cfg.LITECOIN_BINDIR if ltc else cfg.BITCOIN_BINDIR,
                                        cfg.LITECOIND if ltc else cfg.BITCOIND)
            waitForRPC(make_rpc_func(index, base_rpc_port=self.base_rpc_port), test_delay_event)
            self.swap_clients[index].setDaemon(self.test_coin_from, daemons[slot])
        return f"{kind}_{index} pid {process.pid} exit {process.returncode} down {down}s"

    def test_gpubnb_nodes_killed_mid_swap(self):
        """Both parties lose a node while funds are locked; the swap must still complete on both sides."""
        coin_from, sc, bid_id = self._start_swap()
        kind = "ltc" if coin_from == Coins.LTC else "btc"
        txid = self._a_lock_confirmed(sc[0], bid_id)
        killed = []
        pause_event.clear()  # nobody mines on a chain whose node is down
        try:
            for index in (0, 1):  # 0: leader, 1: follower
                state = int(sc[index].getBid(bid_id).state)
                killed.append(f"{self._kill_and_restart(kind, index)} state={state}")
                killed.append(self._kill_and_restart("xmr", index))
        finally:
            pause_event.set()
        _evidence(f"GPUBNB_NODE_KILL {coin_from.name} a_lock={txid} {' ; '.join(killed)}")
        wait_for_bid(test_delay_event, sc[0], bid_id, BidStates.SWAP_COMPLETED, wait_for=900)
        wait_for_bid(test_delay_event, sc[1], bid_id, BidStates.SWAP_COMPLETED, sent=True, wait_for=900)
        _evidence(f"GPUBNB_NODE_KILL_RESULT {coin_from.name} completed_after_four_sigkills")


class TestGpubnbBtcXmrHardening(_ReorgScenario, _BTCHarness):
    __test__ = True


class TestGpubnbLtcXmrHardening(_ReorgScenario, _LTCHarness):
    __test__ = True
