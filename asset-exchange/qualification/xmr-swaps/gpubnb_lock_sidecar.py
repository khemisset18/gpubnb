"""GPUbnb sidecar: runs a LockWatcher for every active XMR swap of a BasicSwap node.

It only reads: BasicSwap's JSON API (bid list and per-bid transactions) and
the leader's chain-A node. It never signs, never builds a transaction and
never touches BasicSwap's database. Its one write is sendrawtransaction of a
lock transaction BasicSwap already signed and broadcast.

The raw lock is captured as soon as the lock txid appears (while it is still
in the mempool or in a block), so it is available if a reorg later drops it.

Usage (operator machine):
  python3 -I gpubnb_lock_sidecar.py --api http://127.0.0.1:12700 \
      --rpc http://127.0.0.1:8332 --rpc-user USER --rpc-password-file FILE
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from gpubnb_lock_watcher import LockWatcher  # noqa: E402

# /json/bids gives the state as BasicSwap's display string (strBidState).
# Any of these words ends watching; every other bid is watched as soon as
# its chain-A lock txid exists.
TERMINAL_WORDS = ("Completed", "Failed", "Abandoned", "Rejected", "Timed-out", "Expired", "Error")


def is_terminal(state: str) -> bool:
    return any(word in state for word in TERMINAL_WORDS)


def http_json(url: str, body=None, auth=None, timeout=30):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
    if auth:
        req.add_header("Authorization", "Basic " + base64.b64encode(auth.encode()).decode())
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310 (local operator URLs)
        return json.loads(resp.read().decode())


def make_rpc(url: str, auth: str):
    def rpc(method, params):
        out = http_json(url, {"jsonrpc": "1.0", "id": "gpubnb", "method": method, "params": params}, auth)
        if out.get("error"):
            raise ValueError(out["error"])
        return out["result"]
    return rpc


class LockSidecar:
    def __init__(self, api_get, api_post, rpc):
        self.api_get, self.api_post, self.rpc = api_get, api_post, rpc
        self.watchers: dict[str, LockWatcher] = {}
        self.finished: set[str] = set()

    def _a_lock_txid(self, bid_id: str):
        info = self.api_post(f"/json/bids/{bid_id}", {"show_extra": True})
        for tx in info.get("txns", []):
            if tx.get("type") == "Chain A Lock" and tx.get("txid"):
                return tx["txid"]
        return None

    def _capture(self, txid: str):
        info = self.rpc("getrawtransaction", [txid, True])
        return info["hex"], [(v["txid"], v["vout"]) for v in info["vin"]]

    def scan(self) -> None:
        for bid in self.api_get("/json/bids"):
            bid_id, state = bid["bid_id"], str(bid.get("bid_state", ""))
            if is_terminal(state):
                self.finished.add(bid_id)
                continue
            if bid_id in self.watchers:
                continue
            txid = self._a_lock_txid(bid_id)
            if not txid:
                continue
            raw, inputs = self._capture(txid)
            self.watchers[bid_id] = LockWatcher(self.rpc, txid, raw, inputs=inputs)

    def tick(self) -> dict:
        self.scan()
        results = {}
        for bid_id, watcher in list(self.watchers.items()):
            if bid_id in self.finished:
                del self.watchers[bid_id]
                continue
            results[bid_id] = watcher.poll()
        return results

    def run(self, stop: threading.Event, interval: float = 2.0) -> None:
        while not stop.is_set():
            try:
                self.tick()
            except Exception as exc:  # API or node restarting: keep going
                print(f"sidecar: {exc}", file=sys.stderr)
            stop.wait(interval)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--api", required=True)
    ap.add_argument("--rpc", required=True)
    ap.add_argument("--rpc-user", required=True)
    ap.add_argument("--rpc-password-file", required=True)
    ap.add_argument("--interval", type=float, default=5.0)
    args = ap.parse_args()
    with open(args.rpc_password_file) as fh:
        auth = f"{args.rpc_user}:{fh.read().strip()}"
    sidecar = LockSidecar(
        lambda path: http_json(args.api + path),
        lambda path, body: http_json(args.api + path, body),
        make_rpc(args.rpc, auth),
    )
    sidecar.run(threading.Event(), args.interval)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
