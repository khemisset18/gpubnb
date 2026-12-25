#!/usr/bin/env python3
"""One HTLC swap on PUBLIC TEST networks: Bitcoin Signet against Bitcoin Cash testnet4, Litecoin
testnet, Zcash testnet (transparent only, through Zebra or a public lightwalletd server), Pearl testnet2 or Dogecoin
testnet (public servers, dogetest_node.py).
Coins without any value. nodes.json holds one node per chain and so chooses the pair. Alice locks first, on the
long chain: Bitcoin unless named. Dogecoin may also lead against Bitcoin. Pearl may also lead against Bitcoin or Zcash, and Zcash against Pearl.

    public_swap.py address <directory> <nodes.json>                     where to send faucet coins; balances
    public_swap.py start   <directory> <nodes.json> <settle|refund> [long chain [txid:vout]]   new keys, signers, terms
    public_swap.py run     <directory> <nodes.json>                     tick both parties until the swap is over

The engine is the laboratory one, unchanged: it accepts "regtest" terms only. This runner replaces that single check
with a stricter one, and refuses every node that does not report a known test network. A main network is refused
whatever the options. Stopping `run` at any time is safe: start it again on the same directory.

refund: Bob never locks and Alice has to take her coins back after the time-lock.
txid:vout: Alice's lock spends that coin and nothing else, all of it but the fee: the coin she received in the
previous swap of a route (route_runner.py).
Limits: one node per chain, shared by both parties.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sys
import time
from decimal import Decimal
from pathlib import Path

import swap_engine
from lab_nodes import CHAINS, Daemon, Fail, FileKey, Node, RpcError, atomic, require
import legs  # needs the path set by lab_nodes
import taproot
from segwit_v0 import serialize_witness_tx
from lightwalletd import LightNode
from dogetest_node import MATURITY, DogeTestNode
from signer_service import SignerProcess

TEST_NETWORKS = {"bitcoin": {"signet"}, "bitcoin-cash": {"test4", "testnet4"}, "litecoin": {"test"},
                 "zcash": {"test"}, "pearl": {"testnet2"}, "dogecoin": {"test"}}
LONG, SHORTS = "bitcoin", ("bitcoin-cash", "litecoin", "zcash", "pearl", "dogecoin")  # the original direction
AMOUNT = {"bitcoin": 100_000, "bitcoin-cash": 50_000, "litecoin": 200_000, "zcash": 1_000_000, "pearl": 50_000_000,
          "dogecoin": 5 * 10**8}
# The laboratory ladder goes far above Signet fees, up to more than the amount itself.
FEES = {"bitcoin": [300, 5_000], "bitcoin-cash": [10_000], "litecoin": [3_000, 20_000],
        "zcash": [40_000], "pearl": [2_000, 20_000], "dogecoin": [1_000_000, 5_000_000]}
# Measured on 25/12 over 10 000 blocks: 39 s, not 60. So 20 blocks before a refund to be sure a claim gets in.
TIMING = {"dogecoin": {"seconds": 38, "margin": 20}}
BLOCKS = {"settle": {"long": 34, "bitcoin-cash": 14, "litecoin": 48, "zcash": 300, "pearl": 40, "dogecoin": 220},
          "refund": {"long": 20, "bitcoin-cash": 7, "litecoin": 20, "zcash": 120, "pearl": 20, "dogecoin": 115}}
# Other directions: (long, short) -> blocks per mode. Measured on 21/12 Signet ran up to three times slower than
# 10 minutes and Pearl testnet2 faster than its nominal 194 s (about 140 s): these keep the order of the two refunds
# even then, beyond what safe_order assumes.
OTHER_PAIRS = {("pearl", "bitcoin"): {"settle": (180, 10), "refund": (130, 7)},
               ("dogecoin", "bitcoin"): {"settle": (700, 10), "refund": (500, 7)},
               ("pearl", "zcash"): {"settle": (150, 300), "refund": (80, 120)},
               ("zcash", "pearl"): {"settle": (816, 40), "refund": (480, 20)}}


def blocks(mode: str, long: str, short: str) -> tuple[int, int]:
    if long == LONG:
        require(short in SHORTS, f"{long}/{short}: pair not offered")
        return BLOCKS[mode]["long"], BLOCKS[mode][short]
    require((long, short) in OTHER_PAIRS, f"{long}/{short}: pair not offered")
    return OTHER_PAIRS[long, short][mode]
NETWORK = "public-test"


def check_terms(t: dict) -> None:
    pair = (t["long"], t["short"])
    require(t["network"] == NETWORK and (pair in OTHER_PAIRS or (t["long"] == LONG and t["short"] in SHORTS)),
            "public test network terms only")
    swap_engine_check({**t, "network": "regtest"})


swap_engine_check, swap_engine.check_terms = swap_engine.check_terms, check_terms
for _chain, _fees in FEES.items():
    CHAINS[_chain]["fees"] = _fees
for _chain, _timing in TIMING.items():
    CHAINS[_chain].update(_timing)


class KeyFunding:
    """No wallet on Zcash nor Pearl: the faucet coins belong to one test key, and change goes back to it."""

    def funding(self, script: bytes, amount: int) -> tuple[str, bytes]:
        """Swaps running side by side share the key: each coin is reserved, under a lock, before it is spent.
        Without this two of them picked the same coin on 21/12 and the second deposit could never confirm."""
        reserved = Path(self.spec["minerKey"] + ".reserved")
        with open(reserved, "a+") as book:
            fcntl.flock(book, fcntl.LOCK_EX)
            book.seek(0)
            taken = set(book.read().split())
            txid, raw, point = self._funding(script, amount, taken)
            book.write(point + "\n")
            book.flush()
            os.fsync(book.fileno())
        return txid, raw

    def _funding(self, script: bytes, amount: int, taken: set[str], only: str | None = None) -> tuple[str, bytes, str]:
        key, own, fee = FileKey(Path(self.spec["minerKey"])), self.new_spk(), self.cfg["fees"][0]
        for u in self.coins(own):
            value, change = u["satoshis"], u["satoshis"] - amount - fee
            # 100 blocks for a mining reward, which the rehearsal spends; one for any other coin.
            depth = 1 if only else (MATURITY if self.chain == "dogecoin" else 100) if u.get("coinbase", True) else 1
            point = f"{u['txid']}:{u['outputIndex']}"
            if only and point != only:
                continue
            if (change != 0 if only else change < 100_000) or u["height"] > self.height() + 1 - depth \
                    or u["script"] != own.hex() or point in taken:
                continue
            inputs = [{"txid": u["txid"], "vout": u["outputIndex"], "sequence": 0xFFFFFFFE}]
            outputs = [(amount, self.lock_spk(script))] + ([(change, own)] if change else [])
            if self.chain == "pearl":  # key path of the untweaked test key, as in the laboratory
                sig = taproot.sign_with_key(key, taproot.digest(inputs, 0, [(value, own)], outputs, 0))
                return taproot.txid(inputs, outputs, 0), serialize_witness_tx(2, inputs, outputs, [[sig]], 0), point
            if self.chain == "dogecoin":
                return *self.sign_coin(key, u, outputs), point
            branch = self.next_branch()
            sig = key.sign(legs.zip244_sighash(branch, inputs, 0, [(value, own)], outputs, 0))
            return (legs.v5_txid(branch, inputs, outputs, 0),
                    legs.serialize_v5(branch, inputs, [legs.push(sig) + legs.push(key.public)], outputs, 0), point)
        raise Fail(f"{self.chain}: no spendable test coin on this key" + (f" ({only}, confirmed, all of it)" if only else ""))

    def fund_exact(self, script: bytes, amount: int, point: str) -> tuple[str, bytes]:
        reserved = Path(self.spec["minerKey"] + ".reserved")
        with open(reserved, "a+") as book:
            fcntl.flock(book, fcntl.LOCK_EX)
            book.seek(0)
            taken = set(book.read().split())
            txid, raw, point = self._funding(script, amount, taken, only=point)
            book.write(point + "\n")
            book.flush()
            os.fsync(book.fileno())
        return txid, raw


def coin_value(node, point: str) -> int:
    """Value of an unspent coin that Alice's side holds: on the test key, or in the node's wallet."""
    txid, vout = point.split(":")
    if isinstance(node, KeyFunding):
        found = [u for u in node.coins(node.new_spk()) if (u["txid"], u["outputIndex"]) == (txid, int(vout))]
        require(len(found) >= 1, f"{node.chain}: {point} is not an unspent coin of the test key")
        return found[0]["satoshis"]
    out = node.rpc("gettxout", txid, int(vout), True)
    require(out is not None and out["confirmations"] >= 1, f"{node.chain}: {point} is not a confirmed unspent output")
    return atomic(out["value"])


def wallet_fund_exact(node, script: bytes, amount: int, point: str) -> tuple[str, bytes]:
    """Bitcoin-like node with a wallet: the lock spends exactly `point`, the rest is the fee. Not broadcast."""
    txid, vout = point.split(":")
    decoded = node.rpc("decodescript", script.hex())
    if node.cfg["sighash"] == "bip143":
        decoded = decoded["segwit"]
        require(decoded["hex"] == node.lock_spk(script).hex(), "P2WSH mismatch")
        address = decoded.get("address") or decoded["addresses"][0]
    else:
        address = decoded["p2sh"]
    raw = node.rpc("createrawtransaction", [{"txid": txid, "vout": int(vout), "sequence": 0xFFFFFFFE}],
                   {address: str(Decimal(amount) / 10**8)})
    signed = node.rpc("signrawtransactionwithwallet", raw)
    require(signed["complete"], f"{node.chain}: route funding not signed")
    return node.rpc("decoderawtransaction", signed["hex"])["txid"], bytes.fromhex(signed["hex"])


class ZebraWithKey(KeyFunding, Node):
    def coins(self, _spk: bytes) -> list[dict]:
        found = self.rpc("getaddressutxos", {"addresses": [Daemon._miner_address(self)]})  # "tm": Testnet and Regtest
        return [u for u in found if self.rpc("gettxout", u["txid"], u["outputIndex"], True) is not None]


class LightWithKey(KeyFunding, LightNode):
    pass


class DogeWithKey(KeyFunding, DogeTestNode):
    pass


class PearlWithKey(KeyFunding, Node):
    def coins(self, spk: bytes) -> list[dict]:
        """Needs pearld --addrindex. Unspent outputs paying the test key, from the node's own index."""
        found, tip = [], self.height()
        try:
            txs = self.rpc("searchrawtransactions", taproot.address(spk, "tprl"), 1, 0, 1000)
        except RpcError:  # no transaction yet for this address
            return []
        for tx in txs:
            for out in tx["vout"]:
                if out["scriptPubKey"]["hex"] == spk.hex() and self.rpc("gettxout", tx["txid"], out["n"], True):
                    found.append({"txid": tx["txid"], "outputIndex": out["n"], "script": spk.hex(),
                                  "satoshis": atomic(out["value"]), "height": tip + 1 - (tx.get("confirmations") or 0),
                                  "coinbase": "coinbase" in tx["vin"][0]})
        return found


def attach(path: str) -> dict[str, Node]:
    nodes = {}
    for spec in json.loads(Path(path).read_text()):
        node = {"zebrad": ZebraWithKey, "lightwalletd": LightWithKey, "pearld": PearlWithKey}.get(spec["kind"], Node)
        node = DogeWithKey(spec) if spec["chain"] == "dogecoin" else node(spec)
        if spec["chain"] == "dogecoin":
            node.genuine()
        network = node.rpc("getblockchaininfo")["chain"]
        require(network in TEST_NETWORKS[node.chain], f"{node.chain}: network {network!r} refused, test networks only")
        nodes[node.chain] = node
    require(len(nodes) == 2, "one node on each of two test networks expected")
    return nodes


def address(root: Path, nodes) -> None:
    require(not {"zcash", "pearl", "dogecoin"} & set(nodes), "the Zcash, Pearl or Dogecoin test address is the one of the key in nodes.json")
    saved = root / "faucet.json"
    if not saved.exists():
        saved.write_text(json.dumps({c: n.rpc("getnewaddress") for c, n in nodes.items()}))
    for chain, value in json.loads(saved.read_text()).items():
        n, info = nodes[chain], nodes[chain].rpc("getblockchaininfo")
        print(json.dumps({"chain": chain, "network": info["chain"], "address": value, "height": info["blocks"],
                          "synced": not info["initialblockdownload"], "confirmed": str(n.rpc("getbalance")),
                          "needed": AMOUNT[chain] / 1e8}))


def signer(root: Path, party: str) -> SignerProcess:
    out = object.__new__(SignerProcess)
    out.directory, out.process = root / f"signer-{party}", None
    out.public = bytes.fromhex((root / f"signer-{party}.pub").read_text())
    return out


def fresh(node) -> bool:
    """The node shows the present, not the past. One that was stopped for hours first reports its old tip as if it
    were current: terms made from it have time-locks that are too short."""
    info = node.rpc("getblockchaininfo")
    age = time.time() - node.rpc("getblockheader", node.block_hash(info["blocks"]), True)["time"]
    if isinstance(node, DogeTestNode) and not node.confirmed_elsewhere():
        return False
    return info["blocks"] >= info.get("headers", 0) and age < max(600, 6 * node.cfg["seconds"])


def short_of(nodes, long: str) -> str:
    require(long in nodes, f"no {long} node")
    return next(c for c in nodes if c != long)


def start(root: Path, nodes, mode: str, long: str = LONG, fund_from: str | None = None) -> None:
    short = short_of(nodes, long)
    long_blocks, short_blocks = blocks(mode, long, short)
    require(not (root / "mode").exists(), "this directory already holds a swap")
    amount = AMOUNT[long]
    if fund_from:
        amount = coin_value(nodes[long], fund_from) - FEES[long][0]
        require(amount >= AMOUNT[long] // 2, f"{long}: {fund_from} is too small for a swap")
        (root / "route.json").write_text(json.dumps({"fundFrom": fund_from, "amount": amount}))
    while not all([fresh(n) for n in nodes.values()]):
        print("waiting for a recent block on both chains", file=sys.stderr, flush=True)
        time.sleep(10)
    secret, public = os.urandom(32), {}
    legs = {"long": nodes[long], "short": nodes[short]}
    dest = {p: {leg: n.new_spk().hex() for leg, n in legs.items()} for p in ("alice", "bob")}
    for p in ("alice", "bob"):
        policy = {n.chain: {"allowed": [dest[p][leg]], "maxFee": FEES[n.chain][-1]}
                  for leg, n in legs.items()}
        public[p] = SignerProcess(root / f"signer-{p}", policy).public
        (root / f"signer-{p}.pub").write_text(public[p].hex())
    heights = {leg: n.height() for leg, n in legs.items()}
    terms = {"version": 1, "network": NETWORK, "long": long, "short": short, "feeBps": 0,
             "secretHash": hashlib.sha256(secret).hexdigest(), **{p: k.hex() for p, k in public.items()},
             "longAmount": amount, "shortAmount": AMOUNT[short],
             **{leg + "Start": h for leg, h in heights.items()},
             "longLock": heights["long"] + long_blocks, "shortLock": heights["short"] + short_blocks}
    check_terms(terms)
    for p in ("alice", "bob"):
        d = root / p
        d.mkdir(mode=0o700)
        (d / "terms.json").write_text(json.dumps(terms))
        if p == "alice":
            (d / "secret").write_text(secret.hex())
        (d / "runtime.json").write_text(json.dumps({
            "role": p, "fresh": True, "signer": str(root / f"signer-{p}" / "socket"), "destinations": dest[p],
            "nodes": {leg: [n.spec] for leg, n in legs.items()}}))
    (root / "mode").write_text(mode)
    print(json.dumps(terms))


def run(root: Path, nodes, pause=45) -> None:
    pair = json.loads((root / "alice" / "terms.json").read_text())
    long, short = pair["long"], pair["short"]
    require(long in nodes and short in nodes, f"this swap needs a {long} node and a {short} node")
    mode, final = (root / "mode").read_text(), ("settled", "refunded", "unexposed", "LOST")
    guard = open(root / "run.lock", "w")  # held until this process ends, however it ends
    fcntl.flock(guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
    if (root / "route.json").exists():  # Alice's lock spends the coin of the previous swap, and only it
        route, node = json.loads((root / "route.json").read_text()), nodes[long]
        require(route["amount"] == pair["longAmount"], "route amount and terms differ")
        exact = node.fund_exact if isinstance(node, KeyFunding) else \
            (lambda script, amount, point: wallet_fund_exact(node, script, amount, point))
        node.funding = lambda script, amount: exact(script, amount, route["fundFrom"])
    signers = [signer(root, p).start() for p in ("alice", "bob")]
    last = {}
    try:
        while True:
            states = {}
            for p in ("alice", "bob"):
                if p == "bob" and mode == "refund":
                    continue
                try:
                    journal = root / p / "journal.jsonl"
                    if not (journal.exists() and '"FUND"' in journal.read_text()):  # nothing at stake yet
                        require(all([fresh(n) for n in nodes.values()]), "a node is late: no new exposure")
                    engine = swap_engine.Engine(root / p, nodes={"long": [nodes[long]], "short": [nodes[short]]})
                    try:
                        states[p] = engine.tick()
                    finally:
                        engine.close()
                except Fail as error:  # a node or signer that does not answer: say it and try again
                    states[p] = {"state": "waiting", "notes": [str(error)]}
                row = {k: states[p].get(k) for k in ("state", "ownLock", "notes")}
                if row != last.get(p) and (row["notes"] or row["state"] != (last.get(p) or {}).get("state")):
                    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "party": p,
                                       "tips": states[p].get("tips"), **row})
                    with open(root / "public-log.jsonl", "a") as log:
                        log.write(line + "\n")
                    print(line, flush=True)
                last[p] = row
            if all(s["state"] in final for s in states.values()):
                break
            time.sleep(pause)
    finally:
        for s in signers:
            s.process.terminate()
    terms, out = json.loads((root / "alice" / "terms.json").read_text()), {}
    for leg, chain in (("long", long), ("short", short)):
        n = nodes[chain]
        view = n.scan(n.lock_spk(swap_engine.scripts(terms)[leg]), terms[leg + "Start"])
        out[leg] = {"chain": chain, "locks": [f"{t}:{i}" for t, i in view["outputs"]],
                    "spends": [s["txid"] for s in view["spends"].values()]}
    print(json.dumps({"mode": mode, "result": {p: s["state"] for p, s in states.items()}, **out}))


def main() -> None:
    os.umask(0o077)
    command, root, nodes = sys.argv[1], Path(sys.argv[2]), attach(sys.argv[3])
    root.mkdir(mode=0o700, exist_ok=True)
    {"address": address, "start": start, "run": run}[command](root, nodes, *sys.argv[4:])


if __name__ == "__main__":
    main()
