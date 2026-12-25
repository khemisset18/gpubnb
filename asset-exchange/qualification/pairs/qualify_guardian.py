#!/usr/bin/env python3
"""The guardian on real Regtest nodes: a party disappears for good, its coins must not.

    qualify_guardian.py <nodes.json> <evidence.jsonl> <long:short ...>

Outcomes are read from the chains by Swap.verdict(), as in qualify_swaps.py: a one-sided loss is a failure.
Each pair also gets a control WITHOUT guardian, which must end with Bob's loss: it proves that the danger is real and
that the guardian is what removes it.
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from lab_nodes import CHAINS, Fail, require, require_isolation  # first: it sets the path of the others
from account_terms import ACCOUNT_CHAINS
from guardian import Courier, Guardian, prepare
from qualify_swaps import Lab, own_lock
from swap_engine import scripts


class Watch:
    """Hands over the packages like the wallet does, then lets the guardian work."""

    def __init__(self, swap, lab, parties=("alice", "bob")):
        self.swap, self.dirs, self.acted, self.points = swap, {}, [], {p: {} for p in parties}
        if swap.terms["long"] in ACCOUNT_CHAINS and "alice" in parties:
            self.points["alice"] = None  # no signature needed there: handed over before the deposit, like the wallet does
        self.courier = Courier(lab.root / "courier")
        for chain in {swap.terms["long"], swap.terms["short"]} & set(ACCOUNT_CHAINS):
            if (chain, "paid") not in lab.__dict__.setdefault("paid", set()):
                lab.chains[chain].give(self.courier.addresses[chain], CHAINS[chain]["amount"])
                lab.paid.add((chain, "paid"))
        self.nodes = {leg: swap.pairs[leg].of("bob") for leg in ("long", "short")}

    def step(self, states=None):
        s = self.swap
        for p, known in self.points.items():
            runtime = json.loads((s.root / p / "runtime.json").read_text())
            dest = {k: bytes.fromhex(v) for k, v in runtime["destinations"].items()}
            seen = {}
            for leg in ("long", "short"):
                node = self.nodes[leg][0]
                view = node.scan(node.lock_spk(self._code(leg)), s.terms[leg + "Start"])
                found = [q for q, o in view["outputs"].items() if o["value"] == s.terms[leg + "Amount"]]
                if found:
                    seen[leg] = found[0]
            online = states is None or states.get(p)
            if seen != known and online and p not in getattr(self, "gone", ()):
                package = prepare(s.terms, p, s.signers[p].client(), {k: v[0] for k, v in self.nodes.items()}, seen, dest)
                Guardian.install(s.root / f"guard-{p}", package)
                self.points[p] = seen
        for p in self.points:
            if (s.root / f"guard-{p}" / "package.json").exists():
                result = Guardian(s.root / f"guard-{p}", self.courier, nodes=self.nodes).tick()
                self.acted += [f"{p}: {n}" for n in result["notes"]]

    def _code(self, leg):
        return scripts(self.swap.terms)[leg]


def run(swap, watch, gone, rounds=None):
    """gone(party, states) -> True once that party has disappeared for good."""
    states, lost = {"alice": None, "bob": None}, set()
    if watch:
        watch.step()
    for _ in range(rounds or swap.max_rounds + 6):
        for p in ("alice", "bob"):
            if p in lost:
                continue
            states[p] = swap.tick(p)
            if watch:
                watch.gone = lost
                watch.step(states)  # the wallet hands over its package in the same second as it sees a lock
            if gone(p, states, swap):
                lost.add(p)
                swap.signers[p].kill9()  # its computer is off: no signature can come from there any more
        if watch:
            watch.gone = lost
            watch.step(states)
        swap.mine()
        try:
            result = swap.verdict({p: {"state": "gone"} for p in states})
            if result["outcome"] != "NOTHING LOCKED":
                return result | {"guardian": watch.acted[:6] if watch else [], "gone": sorted(lost)}
        except Fail:
            continue
    return swap.verdict({p: {"state": "gone"} for p in states}) | {"guardian": watch.acted[:6] if watch else []}


def deposited(party):
    return lambda p, states, swap: p == party and bool(own_lock(states, party) or any(
        '"FUND"' in x for x in (swap.root / party / "journal.jsonl").read_text().splitlines()))


def alice_claimed(p, _states, swap):
    return p == "alice" and "CLAIM_SHORT" in (swap.root / "alice" / "journal.jsonl").read_text()


def scenarios(lab, long, short):
    lab.case("Bob gone for good after his deposit: the guardian claims for him", long, short,
             lambda s: run(s, Watch(s, lab), deposited("bob")), expect="SETTLED")
    lab.case("each party gone right after its own deposit: the guardian refunds both", long, short,
             lambda s: run(s, Watch(s, lab), lambda p, st, sw: deposited(p)(p, st, sw)), expect="REFUNDED")
    lab.case("Alice gone just after her claim, Bob gone after his deposit", long, short,
             lambda s: run(s, Watch(s, lab), lambda p, st, sw: deposited("bob")(p, st, sw) or alice_claimed(p, st, sw)),
             expect="SETTLED")

    def control(s):
        try:
            result = run(s, None, deposited("bob"))
        except Fail as error:
            require("claimed" in str(error) or "still locked" in str(error), str(error))
            return {"outcome": "BOB LOSES", "proof": str(error)[:200]}
        raise Fail(f"without a guardian the swap ended well: {result}")
    lab.case("CONTROL without guardian: Bob gone, Alice may take both", long, short, control, expect="BOB LOSES")


def main() -> int:
    require_isolation()
    config, pairs = json.loads(Path(sys.argv[1]).read_text()), [p.split(":") for p in sys.argv[3:]]
    with open(sys.argv[2], "a") as log:
        lab = Lab(config, sorted({c for p in pairs for c in p}), log)
        try:
            for long, short in pairs:
                scenarios(lab, long, short)
            lab.write({"suite": "guardian", **lab.results})
        finally:
            lab.stop()
    return 1 if lab.results["FAIL"] else 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
