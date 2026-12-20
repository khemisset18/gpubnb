#!/usr/bin/env python3
"""Fault-injection qualification of swap_engine on real Regtest nodes.

    qualify_swaps.py <nodes.json> <evidence.jsonl> <suite> [long:short ...]

nodes.json: {"bitcoin": [["bitcoind", path], ["bitcoind", path]], ...}, two observers per chain.
Suites:
  pairs    settlement and refund of each direction, both parties through external signers
  crash    SIGKILL at every durable step of each party, and torn journal writes
  faults   outage, reorganisations, killed and lagging nodes, lost journal, lost order book, dead signer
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

from lab_nodes import (CHAINS, Daemon, EphemeralKey, Fail, Node, Pair, RpcError, require, require_isolation)
from signer_service import SignerProcess
from swap_engine import CLAIM_MARGIN, FAST, SLOW, Engine, make_terms, scripts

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
    def __init__(self, root: Path, chains: dict[str, Pair], long: str, short: str, *, amounts=None, short_lock=None):
        root.mkdir(mode=0o700)
        self.root, self.pairs, self.chains = root, {"long": chains[long], "short": chains[short]}, chains
        self.step = max(150, CHAINS[long]["seconds"], CHAINS[short]["seconds"])  # simulated seconds per round
        rounds = 10
        self.secret, self.signers, self.nodes, self.ticks = os.urandom(32), {}, {}, 0
        dest = {p: {leg: self.pairs[leg].of(p)[0].new_spk().hex() for leg in ("long", "short")} for p in ("alice", "bob")}
        for p in ("alice", "bob"):
            policy = {self.pairs[leg].first.chain: {"allowed": [dest[p][leg]],
                                                    "maxFee": CHAINS[self.pairs[leg].first.chain]["fees"][-1]}
                      for leg in ("long", "short")}
            self.signers[p] = SignerProcess(root / f"signer-{p}", policy).start()
        # Room for the locks to be mined before Bob checks the order again.
        short_blocks = short_lock or rounds * self.per_round("short")
        worst = short_blocks * CHAINS[short]["seconds"] * SLOW + 1800
        long_rounds = math.ceil(worst / FAST / CHAINS[long]["seconds"] / self.per_round("long")) + 5
        self.terms = make_terms(long=long, short=short, secret_hash=hashlib.sha256(self.secret).digest(),
                                alice=self.signers["alice"].public, bob=self.signers["bob"].public,
                                long_height=self.pairs["long"].first.height(),
                                short_height=self.pairs["short"].first.height(),
                                long_blocks=long_rounds * self.per_round("long"),
                                short_blocks=short_blocks)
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
            self.nodes[p] = {leg: [Node(n.spec) for n in self.pairs[leg].of(p)] for leg in ("long", "short")}

    def runtime(self, party: str, *, fresh: bool, dest=None):
        path = self.root / party / "runtime.json"
        dest = dest or json.loads(path.read_text())["destinations"]
        path.write_text(json.dumps({
            "role": party, "fresh": fresh, "signer": str(self.root / f"signer-{party}" / "socket"),
            "destinations": dest,
            "nodes": {leg: [n.spec for n in self.pairs[leg].of(party)] for leg in ("long", "short")}}))

    def per_round(self, leg: str) -> int:
        return self.step // self.pairs[leg].first.cfg["seconds"]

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


def suite_faults(lab, long, short):
    def mempool_lost(s):
        """Alice dies just after broadcasting her lock, and both nodes lose their mempool."""
        require(s.tick("alice", "after_fund_broadcast") is None, "Alice did not crash")
        pair = s.pairs["long"]
        signed = next(r["data"]["txid"] for r in map(json.loads, (s.root / "alice" / "journal.jsonl").read_text()
                                                     .splitlines()) if r["type"] == "FUND")
        lose_mempool(pair)
        result = s.run()
        # Someone may still hold the first transaction: a second one, signed anew, could lock her coins twice.
        mined = [p[0] for p in pair.first.scan(pair.first.lock_spk(scripts(s.terms)["long"]),
                                               s.terms["longStart"])["outputs"]]
        require(mined == [signed], f"Alice signed another funding transaction: {mined} instead of {signed}")
        return result
    lab.case("funding lost with both mempools", long, short, mempool_lost, expect="SETTLED")

    def late(s):
        """Alice comes back when too few blocks remain before Bob's refund: she must keep her secret."""
        pair, locked = s.pairs["short"], []

        def hook(_, n, states):
            if own_lock(states, "bob") and not locked:
                locked.append(n)
                pair.mine(s.terms["shortLock"] - pair.first.height() - CLAIM_MARGIN)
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
    lab.case("reorg of alice's lock", long, short, reorg_of("long", "alice"), expect="SETTLED")
    lab.case("reorg of bob's lock", long, short, reorg_of("short", "bob"), expect="SETTLED")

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
        result = s.run(hook=hook)
        require(done, "the reorganisation never happened")
        return result | {"reorgedBlock": done[0]}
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
        lab.case(f"kill -9 of the main {leg} node", long, short, kill_nodes(leg, 0), expect="SETTLED")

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
    lab.case("observer missing then back", long, short, lagging)

    def stale(s):
        """The second observer answers but is stuck on an old tip after Bob locked: Alice must not reveal."""
        pair, frozen = s.pairs["short"], []
        late = pair.of("alice")[1]

        def hook(_, n, states):
            if own_lock(states, "bob") and not frozen:
                if pair.p2p:
                    late.rpc("setnetworkactive", False)
                pair.frozen.add(late)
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
            if own_lock(states, "bob") and not down:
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
    lab.case("bob loses his journal before locking", long, short, lost_journal("bob", "alice"), expect="REFUNDED")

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
    lab.case("bob's signer unplugged", long, short, dead_signer, expect="SETTLED")


def suite_blackout(lab, long, short):
    """Every node of one chain is unreachable for one party, while the other chain asks for action."""
    def dark(s, leg):
        return [Node(n.spec | {"rpcPort": 1}) for n in s.nodes["alice"][leg]]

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
                     "blackout": suite_blackout}[suite](lab, long, short)
                    if suite == "faults":
                        book_match(lab, long, short)
                for k, v in lab.results.items():
                    total[k] += v
    print(json.dumps({"suite": suite, **total}))
    return 1 if total["FAIL"] or not total["PASS"] else 0


if __name__ == "__main__":
    sys.exit(main())
