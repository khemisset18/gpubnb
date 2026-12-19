#!/usr/bin/env python3
"""Cross-chain preimage-size attack on the ZEC leg, on real Regtest nodes.

The ZEC template used until 19 December 2026 (zcash/pair_htlc.rs, zcash/fixture.rs) hashed the secret
without checking its size. LTC, BTC and DOGE legs require exactly 32 bytes. Alice draws the secret, so:

  1. Alice draws a 33-byte secret; both legs carry its SHA-256, which looks normal to Bob;
  2. Alice claims Bob's ZEC with it: the old template accepts;
  3. Bob reads the secret and tries to claim Alice's LTC: OP_SIZE 32 refuses it;
  4. Alice refunds her LTC after the time-lock. She has both coins, Bob has nothing.

This harness proves the theft with the old template, then that the shared template stops step 2, after
which Bob refunds his ZEC. Usage: preimage_size.py <zebrad> <litecoind> <evidence.jsonl>
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from lab_nodes import DirectSigner, Daemon, EphemeralKey, RpcError, require, require_isolation
from candidate_htlc import OP_SIZE, build_synthetic_htlc_script


def old_zec_template(script: bytes) -> bytes:
    """The shared template minus `OP_SIZE 32 OP_EQUALVERIFY`: byte for byte what pair_htlc.rs produced."""
    require(script[1:5] == bytes([OP_SIZE, 1, 32, 0x88]), "unexpected template")
    return script[:1] + script[5:]


def main(zebrad: str, litecoind: str, evidence: str) -> None:
    require_isolation()
    with tempfile.TemporaryDirectory(prefix="preimage-") as tmp, open(evidence, "w") as log:
        root = Path(tmp)
        keys = {n: EphemeralKey(root, n) for n in ("miner", "alice", "bob")}
        alice, bob = DirectSigner(keys["alice"]), DirectSigner(keys["bob"])
        zec = Daemon("zebrad", zebrad, root / "zec", miner_key=keys["miner"])
        ltc = Daemon("litecoind", litecoind, root / "ltc")

        def record(scenario, **data):
            line = json.dumps({"scenario": scenario, "status": "PASS", **data})
            log.write(line + "\n")
            print(line)

        def refused(node, raw):
            try:
                node.send(raw)
            except RpcError as error:
                return str(error)[:160]
            raise RuntimeError("transaction unexpectedly accepted")

        def lock(node, script):
            txid, raw = node.funding(script, node.cfg["amount"])
            require(node.send(raw) == txid, "funding txid differs")
            node.mine()
            spk = node.lock_spk(script).hex()
            n = next(i for i, o in enumerate(node.tx(txid)["vout"]) if o["scriptPubKey"]["hex"] == spk)
            return (txid, n)

        try:
            zec.start(), ltc.start()
            zec.mine(110), ltc.mine(110)
            record("provenance", nodes=[zec.spec["version"], ltc.spec["version"]])
            secret = os.urandom(33)
            digest = hashlib.sha256(secret).digest()

            t_ltc, t_zec = ltc.height() + 12, zec.height() + 6
            s_ltc = build_synthetic_htlc_script(digest, bob.public, alice.public, t_ltc)
            s_old = old_zec_template(build_synthetic_htlc_script(digest, alice.public, bob.public, t_zec))
            a_lock, b_lock = lock(ltc, s_ltc), lock(zec, s_old)
            theft = zec.send(zec.spend(s_old, b_lock, zec.cfg["amount"], zec.new_spk(), alice, branch="claim",
                                       preimage=secret))
            zec.mine()
            require(zec.tx(theft)["confirmations"] >= 1, "theft not confirmed")
            why = refused(ltc, ltc.spend(s_ltc, a_lock, ltc.cfg["amount"], ltc.new_spk(), bob, branch="claim",
                                         preimage=secret))
            ltc.mine(t_ltc - ltc.height())
            back = ltc.send(ltc.spend(s_ltc, a_lock, ltc.cfg["amount"], ltc.new_spk(), alice, branch="refund",
                                      locktime=t_ltc))
            ltc.mine()
            require(ltc.tx(back)["confirmations"] >= 1, "Alice's refund not confirmed")
            record("old_template_allows_theft", secretBytes=33, aliceTakesZec=theft, bobClaimRefusedOnLtc=why,
                   aliceTakesLtcBack=back)

            t_zec = zec.height() + 6
            s_new = build_synthetic_htlc_script(digest, alice.public, bob.public, t_zec)
            b_lock = lock(zec, s_new)
            why = refused(zec, zec.spend(s_new, b_lock, zec.cfg["amount"], zec.new_spk(), alice, branch="claim",
                                         preimage=secret))
            zec.mine(t_zec - zec.height())
            refund = zec.send(zec.spend(s_new, b_lock, zec.cfg["amount"], zec.new_spk(), bob, branch="refund",
                                        locktime=t_zec))
            zec.mine()
            require(zec.tx(refund)["confirmations"] >= 1, "Bob's refund not confirmed")
            record("shared_template_stops_it", zecClaimRefused=why, bobRefundZec=refund)
        finally:
            zec.stop(), ltc.stop()


if __name__ == "__main__":
    main(*sys.argv[1:4])
