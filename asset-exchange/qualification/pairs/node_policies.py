#!/usr/bin/env python3
"""Measure, on real nodes, the relay and script rules the swap engine relies on.

    node_policies.py <nodes.json> <evidence.jsonl>

  replacement   a second spend of the same HTLC, paying ten times more, is offered while the first is in the
                mempool. Accepted on BTC, DOGE and PRL; refused on LTC 0.21, BCH and ZEC, where the engine uses
                a child transaction or pays a high fee from the start.
  relative lock Zcash: an output locked for 100 blocks by CHECKSEQUENCEVERIFY is spent in the next block.
                If that works, Zcash has no relative time-lock: adaptor-signature designs that need one do not apply.
"""
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path

from lab_nodes import CHAINS, Daemon, DirectSigner, EphemeralKey, RpcError, legs, require, require_isolation
from candidate_htlc import build_synthetic_htlc_script

EXPECTED = {"rbf": True, "cpfp": False, "none": False}


def replacement(node, keys) -> dict:
    start = node.height()
    script = build_synthetic_htlc_script(hashlib.sha256(b"p" * 32).digest(), keys[1].public, keys[0].public, start + 1)
    node.send(node.funding(script, node.cfg["amount"])[1])
    node.mine(2)
    (point,) = node.scan(node.lock_spk(script), start)["outputs"]
    fee, dest = max(node.cfg["fees"][0], 2_000), node.new_spk()
    raw = [node.spend(script, point, node.cfg["amount"], dest, DirectSigner(keys[0]), branch="refund",
                      locktime=start + 1, fee=fee * k) for k in (1, 10)]
    first = node.send(raw[0])
    try:
        second, reason = node.send(raw[1]), None
    except RpcError as error:
        second, reason = None, str(error)[:200]
    pool = node.mempool()
    require((second in pool, first in pool) == ((True, False) if second else (False, True)), "unclear mempool")
    return {"fee": fee, "replaced": second is not None, "refusal": reason}


def relative_lock(node) -> dict:
    script = b"\x01\x64\xb2\x75\x51"  # 100 CHECKSEQUENCEVERIFY DROP 1
    txid, raw = node.coinbase_spend([(100_000, legs.p2sh_spk(script))])
    node.send(raw)
    node.mine(1)
    inputs, outputs = [{"txid": txid, "vout": 0, "sequence": 0}], [(60_000, node.new_spk())]
    spent = node.send(legs.serialize_v5(node.next_branch(), inputs, [legs.push(script)], outputs, 0))
    node.mine(1)
    require(node.tx(spent).get("confirmations", 0) >= 1, "spend not mined")
    return {"lockedBlocks": 100, "spentAfterBlocks": 1, "relativeLockEnforced": False, "txid": spent}


def main() -> int:
    require_isolation()
    config, failed = json.loads(Path(sys.argv[1]).read_text()), 0
    with open(sys.argv[2], "a") as log, tempfile.TemporaryDirectory(prefix="policies-") as tmp:
        root = Path(tmp)
        for chain, cfg in CHAINS.items():
            for i, (kind, path, *heights) in enumerate(config[chain]):
                keys = [EphemeralKey(root, f"{chain}{i}-{n}") for n in range(3)]
                extra = {"miner_key": keys[2], "activations": (heights or [None])[0]} if chain in ("zcash", "pearl") else {}
                node = Daemon(kind, path, root / f"{chain}{i}", **extra).start()
                cases = [("replacement", lambda: replacement(node, keys))]
                cases += [("relative lock", lambda: relative_lock(node))] if chain == "zcash" else []
                try:
                    node.mine(110)
                    for name, case in cases:
                        row = {"chain": chain, "node": node.spec["version"], "case": name,
                               "commit": os.environ.get("GPUBNB_COMMIT")}
                        try:
                            row |= case()
                            row["status"] = "PASS" if name != "replacement" or row["replaced"] == EXPECTED[cfg["bump"]] \
                                else "FAIL"
                        except Exception as error:  # record it and measure the other nodes
                            row |= {"status": "FAIL", "error": f"{type(error).__name__}: {error}"[:500]}
                        failed += row["status"] == "FAIL"
                        log.write(json.dumps(row) + "\n")
                        print(json.dumps(row), flush=True)
                finally:
                    node.stop()
                    for key in keys:
                        key.destroy()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
