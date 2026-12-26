#!/usr/bin/env python3
"""Fault-injection qualification of swap_engine on real Regtest nodes.

    qualify_swaps.py <nodes.json> <evidence.jsonl> <suite> [long:short ...]

nodes.json: {"bitcoin": [["bitcoind", path], ["bitcoind", path]], ...}, two observers per chain.
Suites:
  pairs    settlement and refund of each direction, both parties through external signers
  crash    SIGKILL at every durable step of each party, and torn journal writes
  faults   outage, reorganisations, killed and lagging nodes, lost journal, lost order book, dead signer
  accounts Ethereum and Solana only: buyer without network fee, congestion, lost deposit, killed validator
  upgrade  Zcash network upgrade between the lock and the refund (needs a Zebra that knows NU8)

Invariant checked after every scenario, from the chain itself and not from the engine's opinion: both parties
settled, or every lock that was funded went back to its owner; and no party ever funded twice.
Both parties share the two observers of each chain, unless OWN_NODES=1: each party then has its own two nodes and
its own wallets, and only blocks and relayed transactions go from one side to the other. No real funds.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import time
import traceback
from contextlib import contextmanager
from pathlib import Path

from account_lab import PAIRS
from account_terms import ACCOUNT_CHAINS
from lab_nodes import (CHAINS, Daemon, EphemeralKey, Fail, Pair, RpcError, open_node, require, require_isolation)
from signer_service import SignerProcess
from swap_engine import FAST, SLOW, Engine, claim_margin, make_terms, scripts

HERE = Path(__file__).resolve().parent
ENGINE = HERE / "swap_engine.py"
OWN_NODES = os.environ.get("OWN_NODES") == "1"
ALICE_FUND = ["before_fund_journal", "torn:FUND", "after_fund_journal", "after_fund_broadcast"]
ALICE_CLAIM = ["before_claim_journal", "torn:CLAIM_SHORT", "after_claim_journal", "after_claim_broadcast"]
BOB_CLAIM = ["before_preimage_journal", "torn:PREIMAGE", "after_preimage_journal", "before_claim_journal",
             "torn:CLAIM_LONG", "after_claim_journal", "after_claim_broadcast"]
REFUND = ["before_refund_journal", "after_refund_journal", "after_refund_broadcast"]


def stable(pair: Pair, fn, timeout=30):
    """All the nodes of a pair must give the same answer."""
    deadline = time.monotonic() + timeout
    while True:
        values = [fn(n) for n in pair.nodes]
        if all(v == values[0] for v in values):
            return values[0]
        require(time.monotonic() < deadline, f"{pair.first.chain}: observers give different answers")
        time.sleep(0.05)


def reorg(pair: Pair, txid: str) -> str:
    """Remove the block holding txid from every observer."""
    if hasattr(pair, "reorg"):
        return pair.reorg(txid)
    block = pair.first.tx(txid).get("blockhash")
    if not block:  # Zebra: find it by height
        block = next(h for h in (pair.first.block_hash(x) for x in range(pair.first.height(), 0, -1))
                     if any(t["txid"] == txid for t in pair.first.block_txs(h)))
    for node in pair.nodes:
        node.rpc("invalidateblock", block)
    time.sleep(1.1)  # a new block template needs another timestamp to be another block
    return block


def lose_mempool(pair: Pair) -> None:
    """Both nodes are killed and come back with the same blocks and an empty mempool."""
    if hasattr(pair, "restart_all"):
        pair.restart_all()
        return
    chain = [pair.first.rpc("getblock", pair.first.block_hash(h), 0) for h in range(1, pair.first.height() + 1)]
    for node in pair.nodes:
        node.kill9()
    for node in pair.nodes:
        node.start()
        # A killed Regtest node also forgets blocks it had not flushed: give them back, not the mempool.
        for block in chain[node.height():]:
            require(node.rpc("submitblock", block) in (None, "duplicate", "inconclusive"), "block refused")
        if node.height() > len(chain):  # Zebra also restores a block that was invalidated just before
            node.rpc("invalidateblock", node.block_hash(len(chain) + 1))
        require(node.height() == len(chain), f"{node.kind}: height {node.height()} instead of {len(chain)}")
        require(not node.mempool(), f"{node.kind}: the mempool was not lost")
    pair.link()
    pair.sync()


class Swap:
    def __init__(self, root: Path, chains: dict[str, Pair], long: str, short: str, *, amounts=None, short_lock=None,
                 no_gas=(), rounds=None, restarts=False):
        root.mkdir(mode=0o700)
        self.root, self.pairs, self.chains = root, {"long": chains[long], "short": chains[short]}, chains
        used = {long, short} & set(ACCOUNT_CHAINS)
        # Finality takes 64 blocks on Ethereum, two real seconds on Solana, and up to six blocks elsewhere.
        self.step = max(300, CHAINS[long]["seconds"], CHAINS[short]["seconds"])  # simulated seconds
        rounds, self.owed = rounds or 14, 0.0
        if "solana" in used and restarts:  # that clock does not wait while a program starts again
            rounds *= 2
        self.secret, self.signers, self.nodes, self.ticks = os.urandom(32), {}, {}, 0
        dest = {p: {leg: "" if chain in ACCOUNT_CHAINS else self.pairs[leg].of(p)[0].new_spk().hex()
                    for leg, chain in (("long", long), ("short", short))} for p in ("alice", "bob")}
        for p in ("alice", "bob"):
            policy = {}
            for leg, chain in (("long", long), ("short", short)):
                policy[chain] = {"maxFee": CHAINS[chain]["fees"][-1]} | ({
                    "network": self.pairs[leg].network, "contract": self.pairs[leg].contract,
                    "maxLock": CHAINS[chain]["amount"]} if chain in ACCOUNT_CHAINS else {"allowed": [dest[p][leg]]})
            self.signers[p] = SignerProcess(root / f"signer-{p}", policy).start()
        # Room for the locks to be mined before Bob checks the order again.
        short_blocks = short_lock or rounds * self.per_round("short")
        worst = short_blocks * CHAINS[short]["seconds"] * SLOW + 1800
        long_rounds = math.ceil(worst / FAST / CHAINS[long]["seconds"] / self.per_round("long")) + 5
        extra = {}
        if used:
            own = {p: s.client().accounts() for p, s in self.signers.items()}
            extra = {"accounts": {p: {c: own[p][c] for c in used} for p in own},
                     "contracts": {c: {"network": chains[c].network, "address": chains[c].contract} for c in used}}
            for chain in used:  # the coins to sell for one, a little for the network fees for both
                for p, sells in (("alice", chain == long), ("bob", chain == short)):
                    gas = CHAINS[chain]["amount"] // 10
                    if (p, chain) not in no_gas:
                        chains[chain].give(own[p][chain], gas + (CHAINS[chain]["amount"] if sells else 0))
        self.terms = make_terms(**extra, long=long, short=short, secret_hash=hashlib.sha256(self.secret).digest(),
                                alice=self.signers["alice"].public, bob=self.signers["bob"].public,
                                long_height=self.pairs["long"].first.height(),
                                short_height=self.pairs["short"].first.height(),
                                long_blocks=long_rounds * self.per_round("long"),
                                short_blocks=short_blocks)
        self.clock = next((self.terms[leg + "Start"] for leg in ("long", "short") if self.terms[leg] == "solana"), None)
        if amounts:
            self.terms["longAmount"], self.terms["shortAmount"] = amounts
        self.max_rounds = long_rounds + 12
        for p in ("alice", "bob"):
            d = root / p
            d.mkdir(mode=0o700)
            (d / "terms.json").write_text(json.dumps(self.terms))
            if p == "alice":
                (d / "secret").write_text(self.secret.hex())
            self.runtime(p, fresh=True, dest=dest[p])
            self.nodes[p] = {leg: [open_node(n.spec) for n in self.pairs[leg].of(p)] for leg in ("long", "short")}

    def runtime(self, party: str, *, fresh: bool, dest=None):
        path = self.root / party / "runtime.json"
        dest = dest or json.loads(path.read_text())["destinations"]
        path.write_text(json.dumps({
            "role": party, "fresh": fresh, "signer": str(self.root / f"signer-{party}" / "socket"),
            "destinations": dest,
            "nodes": {leg: [n.spec for n in self.pairs[leg].of(party)] for leg in ("long", "short")}}))

    def per_round(self, leg: str) -> int:
        return max(1, self.step // self.pairs[leg].first.cfg["seconds"])

    def tick(self, party: str, crash: str | None = None) -> dict | None:
        """One tick. With `crash`, in a child process that kills itself there; returns None if it died."""
        self.ticks += 1
        try:
            return self._tick(party, crash)
        finally:
            if OWN_NODES:  # what one party broadcast reaches the other before the next block
                for pair in self.pairs.values():
                    pair.gossip()

    def _tick(self, party: str, crash: str | None) -> dict | None:
        if crash is None:
            engine = Engine(self.root / party, nodes=self.nodes[party])
            try:
                return engine.tick()
            finally:
                engine.close()
        done = subprocess.run([sys.executable, "-B", str(ENGINE), "tick", str(self.root / party)],
                              env=os.environ | {"SWAP_CRASH_AT": crash}, capture_output=True, text=True, timeout=120)
        if done.returncode == -9:
            return None
        require(done.returncode == 0, f"engine failed: {done.stderr[-800:]}")
        return json.loads(done.stdout)

    def mine(self, rounds=1):
        clock = next((leg for leg in ("long", "short") if self.pairs[leg].first.chain == "solana"), None)
        if clock:  # Solana's clock runs by itself: the other chain follows it, whatever this computer's speed
            seen = self.pairs[clock].wait_until(max(self.clock + self.per_round(clock) * rounds,
                                                    self.pairs[clock].now()))
            passed, self.clock = (seen - self.clock) * CHAINS["solana"]["seconds"], seen
            other = self.pairs["short" if clock == "long" else "long"]
            if getattr(other, "load", 0):
                # Congested blocks take longer to build than Solana's clock allows: catching up would never end, and
                # would jump over time-locks between two ticks. The congested chain is simply slower for a while.
                self.owed = 0
                other.mine(self.per_round("short" if clock == "long" else "long") * rounds)
                return
            self.owed += passed / other.first.cfg["seconds"]
            if int(self.owed):
                other.mine(int(self.owed))
                self.owed -= int(self.owed)
            return
        for leg in ("long", "short"):
            self.pairs[leg].mine(self.per_round(leg) * rounds)

    def run(self, *, crash=None, hook=None, absent=lambda party, n: False) -> dict:
        """Tick both parties and mine until both are done. crash: {party: point}. hook(swap, n, states)."""
        crash, fired, states = dict(crash or {}), [], {"alice": None, "bob": None}
        final = ("settled", "refunded", "unexposed", "LOST")
        for n in range(self.max_rounds):
            for party in ("alice", "bob"):
                if absent(party, n):
                    continue
                state = self.tick(party, crash.get(party))
                if state is None:
                    fired.append(f"{party}:{crash.pop(party)}")
                    state = self.tick(party)  # restarted: same directory, new process state
                states[party] = state
            if os.environ.get("SWAP_TRACE"):
                print(f"{time.monotonic():.1f} round {n}", {p: x and (x["state"], x["tips"], x["notes"])
                                                            for p, x in states.items()}, flush=True)
            if hook:
                hook(self, n, states)
            if all(s and s["state"] in final for s in states.values()):
                break
            self.mine()
        require(not crash, f"crash point never reached: {crash}")
        return self.verdict(states) | {"rounds": n + 1, "crashes": fired}

    def verdict(self, states) -> dict:
        """Read the outcome from the chain with the terms alone."""
        code, out = scripts(self.terms), {}
        for leg in ("long", "short"):
            pair = self.pairs[leg]
            view = pair.first.scan(pair.first.lock_spk(code[leg]), self.terms[leg + "Start"])
            require(len(view["outputs"]) <= 1, f"{leg}: funded {len(view['outputs'])} times")
            if not view["outputs"]:
                out[leg] = "never funded"
                continue
            spend = view["spends"].get(next(iter(view["outputs"])))
            require(spend and spend["height"] is not None, f"{leg}: funds still locked, engine says {states}")
            out[leg] = "claimed" if self.secret in spend["pushes"] else "refunded"
        good = {("claimed", "claimed"): "SETTLED", ("refunded", "refunded"): "REFUNDED",
                ("refunded", "never funded"): "REFUNDED", ("never funded", "never funded"): "NOTHING LOCKED"}
        result = good.get((out["long"], out["short"]))
        require(result, f"unfair outcome {out}; engine says {states}")
        engine = {p: s["state"] for p, s in states.items() if s}
        require("LOST" not in engine.values() and "running" not in engine.values(), f"engine state {engine}")
        return {"outcome": result, "long": out["long"], "short": out["short"], "engine": engine}

    def destroy(self):
        for s in self.signers.values():
            s.destroy()


class Lab:
    def __init__(self, config: dict, names: list[str], log, *, activations=None):
        self.log, self.results = log, {"PASS": 0, "FAIL": 0}
        self.tmp = tempfile.TemporaryDirectory(prefix="exchange-lab-")
        self.root, self.chains, self.count = Path(self.tmp.name), {}, 0
        self.miners = {n: EphemeralKey(self.root, f"miner-{n}") for n in names if n in ("zcash", "pearl")}
        try:
            for name in names:
                if name in PAIRS:
                    self.chains[name] = PAIRS[name](config[name], self.root)
                    self.chains[name].mine(2 if name == "solana" else 70)  # Ethereum: past its first finality
                    continue
                pair = []
                for i, (kind, path, *heights) in enumerate(config[name] * (2 if OWN_NODES else 1)):
                    extra = {"miner_key": self.miners[name]} if name in self.miners else {}
                    if name == "zcash" and (activations or heights):
                        extra["activations"] = activations or heights[0]
                    pair.append(Daemon(kind, path, self.root / f"{name}{i}", **extra).start())
                self.chains[name] = Pair(*pair)
                self.chains[name].link()
                if OWN_NODES and name not in self.miners:
                    # A node still at the genesis block asks one peer only for headers: give all of them a first block.
                    self.chains[name].mine(1)
                    self.chains[name].of("bob")[0].mine(25)  # coins for the wallet of Bob's own node
                    self.chains[name].sync()
                self.chains[name].mine(440 if name == "litecoin" else 130)  # LTC: with MWEB active, as on Mainnet
        except BaseException:
            self.stop()
            raise
        self.write({"scenario": "provenance", "status": "INFO", "commit": os.environ.get("GPUBNB_COMMIT"),
                    "ownNodes": OWN_NODES,
                    "nodes": {n: [x.spec["version"] for x in p.nodes] for n, p in self.chains.items()},
                    "sha256": {n: [x.spec["sha256"] for x in p.nodes] for n, p in self.chains.items()}})

    def write(self, row: dict):
        self.log.write(json.dumps(row, default=str) + "\n")
        self.log.flush()
        print(json.dumps(row, default=str)[:420], flush=True)

    def case(self, name: str, long: str, short: str, body, *, expect=None, **options):
        if not re.search(os.environ.get("SWAP_ONLY", ""), name):
            return
        self.count += 1
        swap, start = None, time.monotonic()
        row = {"scenario": name, "pair": f"{long}:{short}"}
        try:
            swap = Swap(self.root / f"swap{self.count}", self.chains, long, short, **options)
            result = body(swap)
            if expect:
                require(result["outcome"] == expect, f"expected {expect}, got {result}")
            row |= {"status": "PASS", **result}
        except Exception as error:  # record and go on: one failure must not hide the others
            row |= {"status": "FAIL", "error": f"{type(error).__name__}: {error}"[:1500]}
            if not isinstance(error, Fail):
                row["trace"] = traceback.format_exc()[-1200:]
            self.heal()
        finally:
            if swap:
                swap.destroy()
        self.results[row["status"]] += 1
        self.write(row | {"seconds": round(time.monotonic() - start, 1)})

    def skip(self, name: str, long: str, short: str, reason: str):
        """Not a success: the scenario has no meaning on this chain, or cannot be produced here."""
        if re.search(os.environ.get("SWAP_ONLY", ""), name):
            self.write({"scenario": name, "pair": f"{long}:{short}", "status": "NOT APPLICABLE", "reason": reason})

    def heal(self):
        for pair in self.chains.values():
            for node in pair.nodes:
                if node.process.poll() is not None:
                    node.start()
            pair.link()
            try:
                pair.mine(1)
            except Fail:
                pass

    def stop(self):
        for pair in self.chains.values():
            pair.stop()
        for key in self.miners.values():
            key.destroy()
        self.tmp.cleanup()


# --- suites ------------------------------------------------------------------------------------

def suite_pairs(lab, long, short):
    lab.case("settlement", long, short, lambda s: s.run(), expect="SETTLED")
    lab.case("bob_never_locks", long, short,
             lambda s: s.run(absent=lambda p, n: p == "bob" and n < s.max_rounds - 2), expect="REFUNDED")

    def alice_vanishes(s):
        """Alice locks, then comes back only after both time-locks: both refund."""
        back = (s.terms["longLock"] - s.terms["longStart"]) // s.per_round("long")
        return s.run(absent=lambda p, n: p == "alice" and 0 < n < back)
    lab.case("alice_vanishes", long, short, alice_vanishes, expect="REFUNDED")


def suite_crash(lab, long, short):
    for point in ALICE_FUND + ALICE_CLAIM:
        lab.case(f"crash alice {point}", long, short, lambda s, x=point: s.run(crash={"alice": x}), expect="SETTLED")
    for point in ALICE_FUND + BOB_CLAIM:
        lab.case(f"crash bob {point}", long, short, lambda s, x=point: s.run(crash={"bob": x}), expect="SETTLED")
    for point in REFUND:
        def both_refund(s, x=point):
            back = (s.terms["longLock"] - s.terms["longStart"]) // s.per_round("long")
            return s.run(crash={"alice": x, "bob": x}, absent=lambda p, n: p == "alice" and 0 < n < back)
        lab.case(f"crash both {point}", long, short, both_refund, expect="REFUNDED")


def own_lock(states, party):
    return states[party]["ownLock"] if states[party] else None


def journal(s, party, kind):
    path = s.root / party / "journal.jsonl"
    lines = path.read_text().splitlines() if path.exists() else []
    return [x["data"] for x in map(json.loads, lines) if x["type"] == kind]


def bob_deposited(s, states):
    """Solana is final before the next round: waiting to SEE the deposit would leave Alice the time to claim."""
    return own_lock(states, "bob") or (s.terms["short"] == "solana" and journal(s, "bob", "FUND"))


def suite_faults(lab, long, short):
    def mempool_lost(s):
        """Alice dies just after broadcasting her lock, and both nodes lose their mempool."""
        require(s.tick("alice", "after_fund_broadcast") is None, "Alice did not crash")
        pair = s.pairs["long"]
        signed = next(r["data"]["txid"] for r in map(json.loads, (s.root / "alice" / "journal.jsonl").read_text()
                                                     .splitlines()) if r["type"] == "FUND")
        lose_mempool(pair)
        result = s.run()
        if long == "solana":  # no mempool, and one deposit account per swap: a second deposit cannot exist
            return result
        # Someone may still hold the first transaction: a second one, signed anew, could lock her coins twice.
        mined = [p[0] for p in pair.first.scan(pair.first.lock_spk(scripts(s.terms)["long"]),
                                               s.terms["longStart"])["outputs"]]
        require(mined == [signed], f"Alice signed another funding transaction: {mined} instead of {signed}")
        return result
    lab.case("funding lost with both mempools", long, short, mempool_lost, expect="SETTLED", restarts=True)

    def late(s):
        """Alice comes back when too few blocks remain before Bob's refund: she must keep her secret."""
        pair, locked = s.pairs["short"], []

        def hook(_, n, states):
            if own_lock(states, "bob") and not locked:
                locked.append(n)
                pair.mine(s.terms["shortLock"] - pair.first.height() - claim_margin(short))
            require(not any("CLAIM" in x for x in states["alice"]["notes"]), "Alice revealed her secret too late")
        result = s.run(hook=hook, absent=lambda p, n: p == "alice" and n > 0 and not locked)
        require(locked, "Bob never locked")
        return result
    lab.case("alice too late to reveal", long, short, late, expect="REFUNDED")

    def bob_outage(s):
        """Bob is off from his lock until Alice has long claimed, and comes back before her refund."""
        locked = []

        def watch(_, n, states):
            if own_lock(states, "bob") and not locked:
                locked.append(n)
        return s.run(hook=watch, absent=lambda p, n: p == "bob" and bool(locked) and n < locked[0] + 8)
    lab.case("bob offline while alice claims", long, short, bob_outage, expect="SETTLED")

    def reorg_of(leg, party):
        def body(s):
            done = []

            def hook(_, n, states):
                point = own_lock(states, party)
                pair = s.pairs[leg]
                if point and not done and pair.first.scan(pair.first.lock_spk(scripts(s.terms)[leg]),
                                                          s.terms[leg + "Start"])["outputs"][tuple(point)]["height"]:
                    done.append(reorg(pair, point[0]))
            result = s.run(hook=hook)
            require(done, "the reorganisation never happened")
            return result | {"reorgedBlock": done[0]}
        return body
    final = "the engine only reads the finalized state of Solana, which cannot be reorganised"
    for name, chain, body in (("reorg of alice's lock", long, reorg_of("long", "alice")),
                              ("reorg of bob's lock", short, reorg_of("short", "bob"))):
        if chain == "solana":
            lab.skip(name, long, short, final)
        else:
            lab.case(name, long, short, body, expect="SETTLED")

    def reorg_claim(s):
        """Alice's confirmed claim is reorganised out after Bob learnt the secret, and no node remembers it."""
        done = []

        def hook(_, n, states):
            if done or not own_lock(states, "bob"):
                return
            pair = s.pairs["short"]
            view = pair.first.scan(pair.first.lock_spk(scripts(s.terms)["short"]), s.terms["shortStart"])
            spend = view["spends"].get(tuple(own_lock(states, "bob")))
            if spend and spend["height"]:
                done.append(reorg(pair, spend["txid"]))
                if any(spend["txid"] in node.mempool() for node in pair.nodes):
                    lose_mempool(pair)  # Core-like nodes put it back by themselves: the engine must not rely on it
                require(not any(spend["txid"] in node.mempool() for node in pair.nodes), "claim still known")
                # The claim may already have been final for both (FINAL_CONF): asked again, they must see it is not.
                for party in ("alice", "bob"):
                    states[party] = s.tick(party)
        result = s.run(hook=hook)
        require(done, "the reorganisation never happened")
        return result | {"reorgedBlock": done[0]}
    if short == "solana":
        lab.skip("reorg of alice's claim", long, short, final)
    else:
        lab.case("reorg of alice's claim", long, short, reorg_claim, expect="SETTLED")

    def kill_nodes(leg, index):
        def body(s):
            pair, killed = s.pairs[leg], []

            def hook(_, n, states):
                if own_lock(states, "alice") and not killed:
                    pair.nodes[index].kill9()
                    states["alice"], states["bob"] = s.tick("alice"), s.tick("bob")
                    killed.append({p: states[p]["notes"] for p in states})
                    pair.nodes[index].start()
                    pair.link()
                    pair.sync()
            result = s.run(hook=hook)
            return result | {"whileDown": killed}
        return body
    for leg in ("long", "short"):
        lab.case(f"kill -9 of the main {leg} node", long, short, kill_nodes(leg, 0), expect="SETTLED",
                 restarts=True)

    def lagging(s):
        """Bob's second observer of Alice's chain is stuck: he must not lock until it catches up."""
        pair, seen = s.pairs["long"], []
        gone = pair.of("bob")[1]
        gone.stop()

        def hook(_, n, states):
            if n < 4:
                require(own_lock(states, "bob") is None, "Bob locked funds on an incomplete view")
                seen.append(states["bob"]["notes"])
            elif n == 4:
                gone.start()
                pair.link()
                pair.sync()
        return s.run(hook=hook) | {"bobRefusals": seen}
    lab.case("observer missing then back", long, short, lagging, restarts=True)

    def stale(s):
        """The second observer answers but is stuck on an old tip after Bob locked: Alice must not reveal."""
        pair, frozen = s.pairs["short"], []
        late, past = pair.of("alice")[1], {}
        solana = s.terms["short"] == "solana"

        def hook(_, n, states):
            if solana and not bob_deposited(s, states):
                past.update(late.capture(scripts(s.terms)["short"]))
            if bob_deposited(s, states) and not frozen:
                if pair.p2p:
                    late.rpc("setnetworkactive", False)
                pair.frozen.add(late)
                if solana:  # final at once: freezing now could already show the deposit, and nobody would disagree
                    require(past, "no view from before the deposit")
                    late.frozen.update(past)
                frozen.append(n)
            if frozen:
                require(not any("CLAIM_SHORT" in x for x in states["alice"]["notes"]),
                        "Alice revealed the secret while her observers disagreed")
        try:
            result = s.run(hook=hook)
        finally:
            pair.frozen.clear()
            if pair.p2p:
                late.rpc("setnetworkactive", True)
                pair.link()
            pair.sync()
        require(frozen, "observer never frozen")
        return result
    lab.case("observer stuck on an old tip", long, short, stale, expect="REFUNDED")

    def missing(s):
        """One of Alice's observers is down when she should reveal: the other one alone is not enough."""
        pair, down = s.pairs["short"], []
        gone = pair.of("alice")[1]

        def hook(_, n, states):
            if bob_deposited(s, states) and not down:
                gone.stop()
                down.append(n)
            require(not any("CLAIM_SHORT" in x for x in states["alice"]["notes"]),
                    "Alice revealed the secret with a single observer")
        try:
            result = s.run(hook=hook)
        finally:
            if down:
                gone.start()
            pair.link()
            pair.sync()
        require(down, "observer never stopped")
        return result
    lab.case("observer down when alice should reveal", long, short, missing, expect="REFUNDED")

    def lost_journal(party, when):
        def body(s):
            lost = []

            def hook(_, n, states):
                if not lost and own_lock(states, when):
                    (s.root / party / "journal.jsonl").unlink()
                    s.runtime(party, fresh=False)
                    lost.append(n)
            result = s.run(hook=hook)
            require(lost, "journal never lost")
            return result
        return body
    lab.case("alice loses her journal after locking", long, short, lost_journal("alice", "alice"), expect="SETTLED")
    lab.case("bob loses his journal after locking", long, short, lost_journal("bob", "bob"), expect="SETTLED")

    def lost_before(s):
        """Bob is away while Alice locks, and comes back without his journal. Solana is final so fast that he would
        otherwise lock in the same round, before losing anything."""
        lost = []
        require(s.tick("bob")["ownLock"] is None and (s.root / "bob" / "journal.jsonl").exists(), "Bob has no journal")

        def hook(_, n, states):
            if not lost and own_lock(states, "alice"):
                require(not journal(s, "bob", "FUND"), "Bob locked while away")
                (s.root / "bob" / "journal.jsonl").unlink()
                s.runtime("bob", fresh=False)
                lost.append(n)
        result = s.run(hook=hook, absent=lambda party, _: party == "bob" and not lost)
        require(lost, "journal never lost")
        require(result["short"] == "never funded", "Bob locked without his journal")
        return result
    lab.case("bob loses his journal before locking", long, short, lost_before, expect="REFUNDED")

    def dead_signer(s):
        """Bob's signer is unplugged when he needs it, then plugged back with the same key."""
        state = []

        def hook(_, n, states):
            if own_lock(states, "bob") and not state:
                s.signers["bob"].kill9()
                state.append(n)
            elif state and len(state) == 1 and n >= state[0] + 4:
                s.signers["bob"].start()
                state.append(n)
        real = s.tick

        def tolerant(party, crash=None):
            try:
                return real(party, crash)
            except Fail as error:
                require("signer unavailable" in str(error), str(error))
                return {"role": party, "state": "running", "ownLock": None, "notes": [str(error)]}
        s.tick = tolerant
        result = s.run(hook=hook)
        require(len(state) == 2, "signer was never restarted")
        return result
    lab.case("bob's signer unplugged", long, short, dead_signer, expect="SETTLED", restarts=True)


def suite_blackout(lab, long, short):
    """Every node of one chain is unreachable for one party, while the other chain asks for action."""
    def dark(s, leg):
        return [open_node(n.spec | {"rpcPort": 1}) for n in s.nodes["alice"][leg]]

    def refund(s):
        """Bob never locks and Alice loses sight of his chain for good: she must still take her coins back."""
        def hook(_, n, states):
            if own_lock(states, "alice"):
                s.nodes["alice"]["short"] = dark(s, "short")
        return s.run(hook=hook, absent=lambda p, n: p == "bob")
    lab.case("alice refunds while the other chain is dark", long, short, refund, expect="REFUNDED")

    def claim(s):
        """Bob dies just after saving the secret. When he restarts, the chain where he read it is dark."""
        seen, back = s.nodes["bob"]["short"], []
        s.nodes["bob"]["short"] = dark(s, "short")  # used from the restart on: the crashing child reads runtime.json

        def hook(_, n, states):
            if not back and states["alice"]["state"] == "settled":  # Bob's claim is final although he is half blind
                require(states["bob"]["state"] == "running", "Bob declared the swap over without seeing it")
                s.nodes["bob"]["short"] = seen
                back.append(n)
        result = s.run(hook=hook, crash={"bob": "after_preimage_journal"})
        require(back, "Bob's claim waited for the dark chain")
        return result
    lab.case("bob claims while the other chain is dark", long, short, claim, expect="SETTLED")


def suite_accounts(lab, long, short):
    """Failures that only exist on an account chain."""
    def penniless(leg, claimer):
        """The buyer has no coin to pay the network fee of the claim, and receives some later."""
        chain = long if leg == "long" else short

        def body(s):
            waited, given = [], []

            def hook(_, n, states):
                if journal(s, claimer, f"CLAIM_{leg.upper()}"):
                    waited.append(n)
                if len(waited) >= 2 and not given:
                    require(states[claimer]["state"] == "running", "claimed without paying the network")
                    s.chains[chain].give(s.terms["accounts"][claimer][chain], CHAINS[chain]["amount"] // 10)
                    given.append(n)
            result = s.run(hook=hook)
            require(given, "the missing fee was never noticed")
            return result | {"toppedUpAtRound": given[0]}
        lab.case(f"{claimer} has no {chain} coin for the claim fee, then gets some", long, short, body, expect="SETTLED",
                 no_gas=((claimer, chain),))
    if long in ACCOUNT_CHAINS:
        penniless("long", "bob")
    if short in ACCOUNT_CHAINS:
        penniless("short", "alice")

    if "ethereum" in (long, short):
        leg, claimer = ("long", "bob") if long == "ethereum" else ("short", "alice")

        def congestion(s):
            """Full blocks push the base fee above the first price offered for the claim."""
            pair, base = s.chains["ethereum"], []

            def hook(_, n, states):
                if own_lock(states, "bob") and not base:
                    pair.raise_base_fee(CHAINS["ethereum"]["fees"][0] * 3 // 2)
                    base.append(pair.base_fee())
            try:
                result = s.run(hook=hook)
            finally:
                pair.load = 0
            levels = [x["level"] for x in journal(s, claimer, f"CLAIM_{leg.upper()}")]
            require(base and levels and max(levels) >= 1, f"the claim was not made dearer: {levels}")
            return result | {"baseFeeWei": base[0], "claimLevels": levels}
        # The base fee has fallen to almost nothing: some 190 full blocks bring it up, more on a busy computer, where not
        # all are full. The clock runs meanwhile: longer time-locks for this case.
        lab.case("ethereum base fee above the first claim price", long, short, congestion, expect="SETTLED",
                 rounds=28)

    if "solana" in (long, short):
        leg, payer = ("long", "alice") if long == "solana" else ("short", "bob")

        def lost(s):
            """The nodes accept the deposit and lose it, until its blockhash has expired."""
            pair, first = s.chains["solana"], []
            for node in pair.nodes:
                node.swallow = True
            try:
                while not journal(s, payer, "FUND"):
                    s.tick("alice")
                    s.tick("bob")
                    s.mine()
                first += journal(s, payer, "FUND")
                node = s.nodes[payer][leg][0]
                deadline = time.monotonic() + 120
                while not node.expired(bytes.fromhex(first[0]["raw"])):
                    require(time.monotonic() < deadline, "the blockhash never expires")
                    time.sleep(0.5)
            finally:
                for node in pair.nodes:
                    node.swallow = False
            result = s.run()
            deposits = journal(s, payer, "FUND")
            require(len(deposits) == 2 and deposits[0]["txid"] != deposits[1]["txid"], f"{len(deposits)} deposits signed")
            return result | {"signedDeposits": 2, "landed": 1}
        # The clock runs while the blockhash expires (150 blocks): longer time-locks for this case.
        lab.case("solana deposit lost until it expires", long, short, lost, expect="SETTLED", rounds=70)

        def killed(s):
            done = []

            def hook(_, n, states):
                if own_lock(states, "bob") and not done:
                    s.chains["solana"].restart_all()
                    done.append(n)
            result = s.run(hook=hook)
            require(done, "the validator was never killed")
            return result
        lab.case("kill -9 of the solana validator", long, short, killed, expect="SETTLED",
                 restarts=True)


def book_match(lab, long, short):
    """Terms come from two order-book nodes that no longer exist when the swap runs."""
    amounts = [CHAINS[long]["amount"] // 2, CHAINS[short]["amount"] // 2]
    tool = HERE.parents[1] / "p2p-node" / "tools" / "regtest-match.mjs"
    match = json.loads(subprocess.run(
        [os.environ.get("NODE", "node"), str(tool), "--long", long, "--short", short, "--long-amount", str(amounts[0]),
         "--short-amount", str(amounts[1])], capture_output=True, text=True, check=True, timeout=60).stdout)
    require([int(match[x]["amountAtomic"]) for x in ("long", "short")] == amounts, "match has other amounts")
    require(set(match["feesAtomic"]) == {"0"} and match["custody"] == "NONE", "match is not free and non-custodial")
    lab.case("order book lost after the match", long, short,
             lambda s: s.run(crash={"alice": "after_claim_journal"}) | {"matchId": match["matchId"], "amounts": amounts},
             expect="SETTLED", amounts=amounts)


def suite_upgrade(lab, long, short, height):
    """Both locks are funded under NU7; NU8 activates before either refund."""
    def body(s):
        legs_ = {leg: s.pairs[leg] for leg in ("long", "short") if s.pairs[leg].first.chain == "zcash"}
        (leg, pair), = legs_.items()
        party, early, checked = ("alice" if leg == "long" else "bob"), [], []
        code = scripts(s.terms)[leg]
        dest = bytes.fromhex(json.loads((s.root / party / "runtime.json").read_text())["destinations"][leg])
        lock = s.terms[leg + "Lock"]

        def hook(_, n, states):
            point, node = own_lock(states, party), pair.first
            if point and not early:
                early.append((node.next_branch(), node.spend(
                    code, tuple(point), s.terms[leg + "Amount"], dest, s.signers[party].client(), branch="refund",
                    locktime=lock)))
            if early and not checked and node.height() >= lock:
                require(node.next_branch() != early[0][0], "the upgrade did not activate before the refund")
                try:
                    node.send(early[0][1])
                    raise Fail("a refund signed for the old branch was accepted")
                except RpcError as error:
                    checked.append(str(error)[:200])
        # Whoever is not the Zcash side stays away, so that the Zcash lock has to be refunded.
        back = (s.terms["longLock"] - s.terms["longStart"]) // s.per_round("long")
        away = (lambda p, n: p == "alice" and 0 < n < back) if leg == "short" else (lambda p, n: p == "bob" and n < back)
        order = s.tick

        def tick(p, crash=None):  # check the stale refund just before the engine sends its own
            if p == party and early:
                hook(s, 0, {party: {"ownLock": list(early_point)}})
            state = order(p, crash)
            if p == party and state["ownLock"]:
                early_point[:] = state["ownLock"]
                hook(s, 0, {party: state})
            return state
        early_point: list = []
        s.tick = tick
        result = s.run(absent=away)
        require(checked, "old-branch refund never tried")
        return result | {"oldBranch": hex(early[0][0]), "newBranch": hex(pair.first.next_branch()),
                         "activation": height, "oldBranchRefundRefused": checked[0]}
    lab.case("network upgrade before the refund", long, short, body, expect="REFUNDED")


@contextmanager
def laboratory(config, names, log, **options):
    lab = Lab(config, names, log, **options)
    try:
        yield lab
    finally:
        lab.stop()


def main() -> int:
    require_isolation()
    config, suite = json.loads(Path(sys.argv[1]).read_text()), sys.argv[3]
    if any(set(item.split(":")) == set(ACCOUNT_CHAINS) for item in sys.argv[4:]):
        require(len(sys.argv) == 5, "Ethereum against Solana runs alone: it changes the pace of the laboratory")
        os.environ["LAB_SOLANA_SECONDS"] = "60"  # read by the engines started as other processes
        CHAINS["solana"]["seconds"] = 60
    total = {"PASS": 0, "FAIL": 0}
    with open(sys.argv[2], "a") as log:
        for item in sys.argv[4:]:
            long, short = item.split(":")
            # A round lasts as long as one block of the slowest chain (150 s at least). Bob locks by the third
            # round and the first refund opens at the tenth: the upgrade comes in between.
            turn = max(150, CHAINS[long]["seconds"], CHAINS[short]["seconds"]) // CHAINS["zcash"]["seconds"]
            upgrade = 130 + 5 * turn
            options = {"activations": {"NU5": 1, "NU7": 2, "NU8": upgrade}} if suite == "upgrade" else {}
            with laboratory(config, [long, short], log, **options) as lab:
                if suite == "upgrade":
                    suite_upgrade(lab, long, short, upgrade)
                else:
                    {"pairs": suite_pairs, "crash": suite_crash, "faults": suite_faults,
                     "blackout": suite_blackout, "accounts": suite_accounts}[suite](lab, long, short)
                    if suite == "faults":
                        book_match(lab, long, short)
                for k, v in lab.results.items():
                    total[k] += v
    print(json.dumps({"suite": suite, **total}))
    return 1 if total["FAIL"] or not total["PASS"] else 0


if __name__ == "__main__":
    sys.exit(main())
