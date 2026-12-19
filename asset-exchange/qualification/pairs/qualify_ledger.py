#!/usr/bin/env python3
"""HTLC claims and refunds signed by an emulated Ledger application, mined by real Regtest nodes.

    qualify_ledger.py <nodes.json> <evidence.jsonl> <chain> <speculos port>

  refund            the engine refunds an expired lock; the key is in the device
  claim             the counter-party key is in the device; the claim reveals the secret
  user refuses      the user rejects on the screen: nothing is signed, the lock is untouched, then he accepts
  wrong payee       the host changes the destination: the screen shows it and the user refuses
  gateway policy    a refund before the time-lock never reaches the device
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from lab_nodes import Daemon, EphemeralKey, Fail, Pair, require, require_isolation
from candidate_htlc import build_synthetic_htlc_script
from congestion import OneLeg
from ledger_signer import DeviceSigner, Rejected, Speculos, shown_address


def main() -> int:
    require_isolation()
    nodes, evidence, chain, port = json.loads(Path(sys.argv[1]).read_text()), sys.argv[2], sys.argv[3], int(sys.argv[4])
    failed = 0
    with open(evidence, "a") as log, tempfile.TemporaryDirectory(prefix="ledger-") as tmp:
        root, device = Path(tmp), Speculos(port)
        pair = Pair(*(Daemon(kind, path, root / f"{chain}{i}").start() for i, (kind, path, *_) in enumerate(nodes[chain])))
        other = EphemeralKey(root, "other")
        try:
            pair.link()
            pair.mine(440 if chain == "litecoin" else 120)
            node, cfg = pair.first, pair.first.cfg
            fetch = lambda txid: bytes.fromhex(node.rpc("getrawtransaction", txid))  # noqa: E731

            def signer(index, dest, **options):
                out = DeviceSigner(chain, device, index, {dest.hex()}, cfg["fees"][-1], fetch)
                for k, v in options.items():
                    setattr(out, k, v)
                return out

            def lock(script):
                start = node.height()
                node.send(node.funding(script, cfg["amount"])[1])
                pair.mine(2)
                (point,) = node.scan(node.lock_spk(script), start)["outputs"]
                return start, point

            def refundable(index, dest, wait=3):
                device_key, secret = signer(index, dest), os.urandom(32)
                height = node.height() + wait
                script = build_synthetic_htlc_script(hashlib.sha256(secret).digest(), other.public, device_key.public, height)
                return device_key, script, height, *lock(script)

            def spent(script, start):
                view = pair.second.scan(node.lock_spk(script), start)  # read from the node that did not mine
                (spend,) = view["spends"].values()
                require(spend["height"] is not None, "spend not mined")
                return spend

            def finish_refund(key, script, height, start, dest):
                one = OneLeg(pair, key, script, height, start, dest)
                for _ in range(6):
                    pair.mine(1)
                    spend = one.tick()
                    if spend and spend["height"]:
                        break
                return spent(script, start)["txid"]

            def refund():
                dest = node.new_spk()
                key, script, height, start, _ = refundable(0, dest)
                txid = finish_refund(key, script, height, start, dest)
                shown = " ".join(key.reviews[-1]["screens"])
                return {"refund": txid, "lockHeight": height, "screens": key.reviews[-1]["screens"],
                        "payee": shown_address(chain, dest), "screenShowsLockHeight": str(height) in shown}

            def claim():
                dest, secret = node.new_spk(), os.urandom(32)
                key = signer(1, dest)
                script = build_synthetic_htlc_script(hashlib.sha256(secret).digest(), key.public, other.public,
                                                     node.height() + 50)
                start, point = lock(script)
                txid = node.send(node.spend(script, point, cfg["amount"], dest, key, branch="claim", preimage=secret,
                                            fee=cfg["fees"][0]))
                pair.mine(1)
                require(secret in spent(script, start)["pushes"], "the claim did not reveal the secret")
                return {"claim": txid, "screens": key.reviews[-1]["screens"]}

            def refuses():
                dest = node.new_spk()
                key, script, height, start, point = refundable(2, dest, wait=2)
                key.user_rejects = True
                try:
                    node.spend(script, point, cfg["amount"], dest, key, branch="refund", locktime=height)
                    raise Fail("the device signed although the user refused")
                except Rejected as error:
                    why = str(error)[:200]
                require(not pair.first.scan(node.lock_spk(script), start)["spends"], "funds moved")
                key.user_rejects = False
                return {"refusal": why, "laterRefund": finish_refund(key, script, height, start, dest)}

            def wrong_payee():
                dest, thief = node.new_spk(), node.new_spk()
                key, script, height, start, point = refundable(3, dest, wait=2)
                key.allowed.add(thief.hex())  # the host and even the gateway policy are compromised
                key.expected_outputs = [(cfg["amount"] - cfg["fees"][0], dest)]
                try:
                    node.spend(script, point, cfg["amount"], thief, key, branch="refund", locktime=height,
                               fee=cfg["fees"][0])
                    raise Fail("a payment to another address was signed")
                except Rejected as error:
                    why = str(error)[:200]
                require("does not show" in str(key.reviews[-1]["rejectedBecause"]), "refused for another reason")
                key.allowed.discard(thief.hex())
                key.expected_outputs = None
                return {"refusal": why, "laterRefund": finish_refund(key, script, height, start, dest)}

            def policy():
                dest = node.new_spk()
                key, script, height, start, point = refundable(4, dest)
                try:
                    node.spend(script, point, cfg["amount"], dest, key, branch="refund", locktime=height - 1)
                    raise Fail("an early refund was signed")
                except Fail as error:
                    require("below script height" in str(error), str(error))
                require(not key.reviews, "the device was asked")
                return {"refusal": "refund locktime below script height",
                        "laterRefund": finish_refund(key, script, height, start, dest)}

            for name, case in (("refund", refund), ("claim", claim), ("user refuses", refuses),
                               ("wrong payee", wrong_payee), ("gateway policy", policy)):
                row = {"chain": chain, "scenario": name, "device": "Speculos, Ledger Bitcoin legacy application",
                       "appSha256": os.environ.get("LEDGER_APP_ELF_SHA256"), "commit": os.environ.get("GPUBNB_COMMIT"),
                       "nodes": [n.spec["version"] for n in pair.nodes]}
                try:
                    row |= {"status": "PASS", **case()}
                except Exception as error:  # record it and go on with the other scenarios
                    failed += 1
                    row |= {"status": "FAIL", "error": f"{type(error).__name__}: {error}"[:1500]}
                log.write(json.dumps(row) + "\n")
                log.flush()
                print(json.dumps(row), flush=True)
        finally:
            pair.stop()
            other.destroy()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
