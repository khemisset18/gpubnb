"""GPUbnb chain-A lock watcher for XMR adaptor-signature swaps.

Closes the liveness gap measured in the 2026-12-16 reorg runs: after a
chain-A reorg, Bitcoin Core / Litecoin Core did not put the leader's lock
transaction back in the mempool (testmempoolaccept would accept it), and
BasicSwap does not rebroadcast it, so the swap stalled safely but never
finished.

The watcher holds the signed lock transaction (raw hex) and, on each poll:
  * confirmed   -> nothing to do;
  * in mempool  -> nothing to do;
  * otherwise   -> testmempoolaccept, then sendrawtransaction of the SAME
                   bytes (no re-signing, no new inputs, no fee change).
If an input of the lock was spent by another confirmed transaction the
watcher stops and reports "conflicted": it never tries to replace it.

It is node-agnostic: `rpc(method, params)` is any JSON-RPC callable of a
Bitcoin-Core-like node. No key material is ever handled here.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field


CONFIRMED = "confirmed"
IN_MEMPOOL = "in_mempool"
REBROADCAST = "rebroadcast"
REJECTED = "rejected"
CONFLICTED = "conflicted"


@dataclass
class LockWatcher:
    rpc: object
    txid: str
    raw_hex: str
    inputs: list = field(default_factory=list)  # [(prev_txid, vout)]
    log: list = field(default_factory=list)

    def _confirmations(self) -> int:
        try:
            info = self.rpc("getrawtransaction", [self.txid, True])
        except Exception:
            return 0
        return int(info.get("confirmations", 0) or 0)

    def _in_mempool(self) -> bool:
        try:
            self.rpc("getmempoolentry", [self.txid])
            return True
        except Exception:
            return False

    def _inputs_still_available(self) -> bool:
        for prev_txid, vout in self.inputs:
            if self.rpc("gettxout", [prev_txid, vout, True]) is None:
                return False
        return True

    def poll(self) -> str:
        if self._confirmations() > 0:
            return self._record(CONFIRMED)
        if self._in_mempool():
            return self._record(IN_MEMPOOL)
        if self.inputs and not self._inputs_still_available():
            return self._record(CONFLICTED)
        verdict = self.rpc("testmempoolaccept", [[self.raw_hex]])[0]
        if not verdict.get("allowed"):
            return self._record(REJECTED, verdict.get("reject-reason"))
        sent = self.rpc("sendrawtransaction", [self.raw_hex])
        if sent != self.txid:
            raise AssertionError(f"node returned txid {sent}, expected {self.txid}")
        return self._record(REBROADCAST)

    def _record(self, state: str, detail=None) -> str:
        self.log.append((state, detail))
        return state

    def run(self, stop: threading.Event, interval: float = 2.0) -> None:
        while not stop.is_set():
            try:
                if self.poll() == CONFLICTED:
                    return
            except Exception as exc:  # node restarting, etc.: keep watching
                self._record("error", str(exc))
            stop.wait(interval)

    def summary(self) -> str:
        counts = {}
        for state, _ in self.log:
            counts[state] = counts.get(state, 0) + 1
        return " ".join(f"{k}={v}" for k, v in sorted(counts.items()))
