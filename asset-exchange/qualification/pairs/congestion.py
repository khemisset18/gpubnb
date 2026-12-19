#!/usr/bin/env python3
"""Refunds and claims when blocks are full and fees are high, on real Regtest nodes.

    congestion.py <nodes.json> <evidence.jsonl> [chain ...]

For each chain: lock funds in an HTLC, fill the mempool with paying traffic for several blocks, let the
time-lock expire under that traffic, then check from mined blocks that
  1. a refund sent at the bottom of the engine's fee ladder stays out of full blocks (control: the congestion
     is real), when the chain allows such a refund at all;
  2. the swap engine still gets the refund mined while the traffic goes on, and in how many blocks;
  3. a refund evicted from a mempool that is too small can be sent again with the same outpoint.

How a stuck refund is sped up depends on the chain: BTC and DOGE replace it (RBF), LTC 0.21 does not relay
replacements and needs a child that pays (CPFP), BCH and ZEC offer neither, so the first version must already
pay more than the traffic.

"Full" is relative: blocks are capped at 100 kB (400 000 weight units) so that a laptop can fill them, except on
Zebra which has no such option and gets real 2 MB of traffic. Absolute Mainnet fee levels are NOT measured here.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

from lab_nodes import (CHAINS, Daemon, DirectSigner, EphemeralKey, Fail, FileKey, Node, Pair, RpcError, atomic, require,
                       legs, require_isolation, serialize_witness_tx, taproot)
from candidate_htlc import build_synthetic_htlc_script
from swap_engine import Engine, Side

CAP = {"bitcoind": ["-blockmaxweight=400000"], "litecoind": ["-blockmaxweight=400000"],
       # no free space for old coins, as a miner who sorts by fee only
       "dogecoind": ["-blockmaxsize=100000", "-blockprioritysize=0"], "bchn": ["-blockmaxsize=100000"], "zebrad": [],
       "pearld": ["--blockmaxvsize=100000"]}
# fee rate of the traffic, atomic units per kB: above the bottom rung, below the top rung of the engine's ladder
TRAFFIC_RATE = {"bitcoin": 100_000, "litecoin": 100_000, "dogecoin": 50_000_000, "bitcoin-cash": 5_000, "pearl": 100_000}
DEPTH = 8  # blocks of backlog


DUST = {"bitcoin": 2_000, "litecoin": 10_000, "dogecoin": 2_000_000, "bitcoin-cash": 2_000, "pearl": 2_000}
# Outputs per transaction: three large ones, then smaller and smaller ones so that no gap is left in a block.
SIZES = [1000, 1000, 1000, 500, 250, 120, 60, 30, 15, 8, 4, 2, 1, 1, 1, 1, 1]


def sign(node: Node, raw: str) -> str:
    signed = node.rpc("signrawtransaction" if node.kind == "dogecoind" else "signrawtransactionwithwallet", raw)
    require(signed["complete"], "traffic not signed")
    return signed["hex"]


def unsigned(inputs: bytes, outputs: list) -> str:
    return (legs.struct.pack("<i", 2) + inputs + legs.compact(len(outputs)) + legs.serialize_outputs(outputs)
            + b"\x00" * 4).hex()


class PearlTraffic:
    """pearld has no wallet: coins of the laboratory miner key, spent through their Taproot key path."""

    def __init__(self, node: Node, count: int):
        self.node, self.spk, self.size, self.coins = node, node.new_spk(), coin_size("pearl"), []
        self.key = FileKey(Path(node.spec["minerKey"]))
        while len(self.coins) < count:
            n = min(200, count - len(self.coins))
            txid, raw = node.coinbase_spend([(self.size, self.spk)] * n)
            require(node.send(raw) == txid, "txid differs")
            self.coins += [(txid, i) for i in range(n)]

    def __call__(self) -> list[str]:
        sent = []
        require(len(self.coins) >= len(SIZES), "pearl: not enough laboratory coins for the traffic")
        for rank, count in enumerate(SIZES):
            txid, n = self.coins.pop()
            outputs = [(DUST["pearl"], b"\x51\x20" + legs.hashlib.sha256(b"%d" % i).digest()) for i in range(count)]
            fee = TRAFFIC_RATE["pearl"] * (112 + 43 * count) * (100 - rank) // 100_000
            outputs.append((self.size - fee - count * DUST["pearl"], self.spk))
            inputs = [{"txid": txid, "vout": n, "sequence": 0xFFFFFFFD}]
            sig = taproot.sign_with_key(self.key, taproot.digest(inputs, 0, [(self.size, self.spk)], outputs, 0))
            sent.append(self.node.send(serialize_witness_tx(2, inputs, outputs, [[sig]], 0)))
        return sent


def coin_size(chain: str) -> int:
    return 2 * (1000 * DUST[chain] + 44 * TRAFFIC_RATE[chain])


def split_coins(node: Node, count: int) -> None:
    """Independent confirmed coins, so that the traffic is not one long chain of transactions."""
    spk = node.new_spk()
    raw = unsigned(b"\x00", [(coin_size(node.chain), spk)] * count)
    node.rpc("sendrawtransaction", sign(node, node.rpc("fundrawtransaction", raw)["hex"]))


def filler(node: Node) -> list[str]:
    """About 130 kB of independent transactions, 1.3 blocks, all paying the traffic fee rate."""
    size, rate, sent = coin_size(node.chain), TRAFFIC_RATE[node.chain], []
    coins = [u for u in node.rpc("listunspent", 1) if atomic(u["amount"]) == size]
    require(len(coins) >= len(SIZES), f"{node.chain}: not enough laboratory coins for the traffic")
    change = node.new_spk()
    for rank, (coin, count) in enumerate(zip(coins, SIZES)):
        outputs = [(DUST[node.chain], legs.p2sh_spk(b"%d" % n)) for n in range(count)]
        # Smaller ones pay slightly less per byte: miners take them last, to fill what the large ones leave.
        fee = rate * (110 + 32 * count) * (100 - rank) // 100_000
        outputs.append((size - fee - count * DUST[node.chain], change))
        source = b"\x01" + legs.outpoint(coin["txid"], coin["vout"]) + b"\x00" + legs.struct.pack("<I", 0xFFFFFFFD)
        sent.append(node.rpc("sendrawtransaction", sign(node, unsigned(source, outputs))))
    return sent


def zcash_filler(node: Node, count: int) -> list[str]:
    """Real traffic for Zebra: 90 kB transactions of P2SH outputs, each at four times the ZIP 317 fee,
    the weight cap of the block template, so nothing can outbid them."""
    sent = []
    for i in range(count):
        outputs = [(1000, legs.p2sh_spk(i.to_bytes(4, "big") + n.to_bytes(4, "big"))) for n in range(2800)]
        txid, raw = node.coinbase_spend(outputs)
        require(node.send(raw) == txid, "traffic txid differs")
        sent.append(txid)
    return sent


class OneLeg:
    """The refund side of the swap engine on a single chain, without a counter-party."""

    def __init__(self, pair: Pair, signer, script, lock, start, dest):
        self.engine = object.__new__(Engine)
        e = self.engine
        e.terms, e.signer, e.notes = {"longLock": lock}, signer, []
        e.side = {"long": Side([Node(n.spec) for n in pair.nodes], script, pair.first.cfg["amount"], start)}
        e.dest = {"long": dest}
        e.journal = MemoryJournal()

    def tick(self):
        side = self.engine.side["long"]
        side.look()
        point = side.lock()
        if side.tip >= self.engine.terms["longLock"]:
            self.engine._spend("long", point, "refund")
        side.look()
        return side.spend_of(point)


class MemoryJournal:
    def __init__(self):
        self.rows = []

    def append(self, kind, **data):
        self.rows.append((kind, data))

    def last(self, kind):
        return next((d for k, d in reversed(self.rows) if k == kind), None)


def full(node: Node, block: str) -> dict:
    info = node.rpc("getblock", block, 1)
    return {"height": info["height"], "bytes": info.get("size"), "weight": info.get("weight"), "vsize": info.get("vsize"),
            "txs": len(info["tx"])}


def one_chain(chain: str, config, root: Path, record) -> None:
    miner = EphemeralKey(root, f"miner-{chain}")
    extra = {"miner_key": miner, "activations": (config[chain][0] + [None])[2]} if chain == "zcash" else {"miner_key": miner} if chain == "pearl" else {}
    pair = Pair(*(Daemon(kind, path, root / f"{chain}{i}", extra=CAP[kind], **extra).start()
                  for i, (kind, path, *_) in enumerate(config[chain])))
    keys = [EphemeralKey(root, f"{chain}-{n}") for n in ("refund", "other")]
    try:
        pair.link()
        node, cfg = pair.first, CHAINS[chain]
        pair.mine({"zcash": 260, "litecoin": 440}.get(chain, 220))
        pearl = PearlTraffic(node, 600) if chain == "pearl" else None
        if chain != "zcash":
            if not pearl:
                split_coins(node, 600)
            pair.mine(1)
        signer, secret = DirectSigner(keys[0]), os.urandom(32)
        lock = node.height() + 4
        start = node.height()
        script = build_synthetic_htlc_script(legs.hashlib.sha256(secret).digest(), keys[1].public, keys[0].public, lock)
        txid, raw = node.funding(script, cfg["amount"])
        node.send(raw)
        pair.mine(3)

        def traffic():
            if chain == "zcash":
                return zcash_filler(node, 24)          # about 2.2 MB, one full block
            return pearl() if pearl else filler(node)  # 1.3 blocks for each block mined

        backlog = []
        for _ in range(3 if chain == "zcash" else DEPTH):
            backlog += traffic()
        dest = node.new_spk()
        one = OneLeg(pair, signer, script, lock, start, dest)
        blocks, first, control = [], None, None
        # Control: the cheapest refund the ladder knows, sent first and left alone for three full blocks.
        low = cfg["fees"][0]
        cheap_is_cheap = cfg["bump"] != "none"
        blocks += pair.mine(1)
        require(node.height() >= lock, "time-lock not reached")
        if cheap_is_cheap:
            point = (txid, next(n for n, o in enumerate(node.tx(txid)["vout"])
                                if o["scriptPubKey"]["hex"] == node.lock_spk(script).hex()))
            cheap = node.send(node.spend(script, point, cfg["amount"], dest, signer, branch="refund", locktime=lock,
                                         fee=low))
            for _ in range(3):
                traffic()
                blocks += pair.mine(1)
                require(cheap in node.mempool(), f"{chain}: the cheap refund was mined, so blocks were not full")
            control = {"fee": low, "leftOutOfBlocks": 3}
        # The engine, with traffic still arriving before every block.
        began, waited = node.height(), 0
        for waited in range(1, 25):
            traffic()
            spend = one.tick()
            blocks += pair.mine(1)
            spend = one.engine.side["long"].nodes[0].scan(node.lock_spk(script), start)["spends"]
            spend = next(iter(spend.values()), None)
            if spend and spend["height"]:
                break
        else:
            raise Fail(f"{chain}: refund not mined after 24 full blocks; {one.engine.journal.rows}")
        fees = [cfg["fees"][min(d["level"], len(cfg["fees"]) - 1)] for _, d in one.engine.journal.rows]
        sizes = [full(node, b) for b in blocks]
        left = len(node.mempool())
        require(left > 0, f"{chain}: the backlog was empty, no congestion")
        used = [b["weight"] / 400_000 if cfg["sighash"] == "bip143" else b["vsize"] / 100_000 if chain == "pearl" else
                b["bytes"] / (2_000_000 if chain == "zcash" else 100_000) for b in sizes]
        require(min(used) >= 0.95, f"{chain}: blocks were not full: {used}")
        record(chain=chain, scenario="refund through full blocks", status="PASS", bump=cfg["bump"], control=control,
               blocksWaited=waited, startedAt=began, refund=spend["txid"], minedAt=spend["height"], feesTried=fees,
               backlogLeft=left, blocks=sizes[-8:], nodes=[n.spec["version"] for n in pair.nodes])
    finally:
        pair.stop()
        for k in (miner, *keys):
            k.destroy()


def eviction(chain: str, config, root: Path, record) -> None:
    """A 5 MB mempool overflows: the cheap refund is evicted, the engine sends it again at a fee that enters."""
    kind, path, *_ = config[chain][0]
    node = Daemon(kind, path, root / f"{chain}-small", extra=["-maxmempool=5", *CAP[kind]]).start()
    keys = [EphemeralKey(root, f"{chain}-ev-{n}") for n in ("refund", "other")]
    try:
        node.mine(440 if chain == "litecoin" else 330)
        split_coins(node, 900)
        node.mine(1)
        start, lock = node.height(), node.height() + 2
        script = build_synthetic_htlc_script(legs.hashlib.sha256(b"e" * 32).digest(), keys[1].public, keys[0].public, lock)
        txid, raw = node.funding(script, node.cfg["amount"])
        node.send(raw)
        node.mine(2)
        dest, signer = node.new_spk(), DirectSigner(keys[0])
        point = node.scan(node.lock_spk(script), start)["outputs"]
        cheap = node.send(node.spend(script, next(iter(point)), node.cfg["amount"], dest, signer, branch="refund",
                                     locktime=lock, fee=node.cfg["fees"][0]))
        for _ in range(60):
            try:
                filler(node)
            except RpcError as error:
                require("mempool" in str(error), str(error))
                break
            if cheap not in node.mempool():
                break
        require(cheap not in node.mempool(), f"{chain}: the cheap refund was never evicted")
        floor = node.rpc("getmempoolinfo")["mempoolminfee"]
        pair = type("Solo", (), {"first": node, "nodes": [node]})()
        one = OneLeg(pair, signer, script, lock, start, dest)
        for waited in range(1, 12):
            one.tick()
            node.mine(1)
            spend = next(iter(node.scan(node.lock_spk(script), start)["spends"].values()), None)
            if spend and spend["height"]:
                break
        else:
            raise Fail(f"{chain}: evicted refund never mined")
        record(chain=chain, scenario="refund evicted then sent again", status="PASS", evicted=cheap,
               mempoolMinFee=str(floor), refund=spend["txid"], blocksWaited=waited,
               levels=[d["level"] for _, d in one.engine.journal.rows], nodes=[node.spec["version"]])
    finally:
        node.stop()
        for k in keys:
            k.destroy()


def main() -> int:
    require_isolation()
    config, failed = json.loads(Path(sys.argv[1]).read_text()), 0
    with open(sys.argv[2], "a") as log, tempfile.TemporaryDirectory(prefix="congestion-") as tmp:
        def record(**row):
            row["commit"] = os.environ.get("GPUBNB_COMMIT")
            log.write(json.dumps(row, default=str) + "\n")
            log.flush()
            print(json.dumps(row, default=str)[:900], flush=True)

        for chain in sys.argv[3:] or list(CHAINS):
            for case in (one_chain, eviction) if chain in ("bitcoin", "litecoin") else (one_chain,):
                began = time.monotonic()
                try:
                    case(chain, config, Path(tmp), record)
                except Exception as error:
                    failed += 1
                    record(chain=chain, scenario=case.__name__, status="FAIL",
                           error=f"{type(error).__name__}: {error}"[:1500], seconds=round(time.monotonic() - began))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
