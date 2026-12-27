"""The automatic stop. It only ever answers one question: "may something NEW be risked on these two coins, now?"

Asked before an offer is published, accepted or confirmed, before terms are made or checked, and once more just before a
deposit is signed. Claims, refunds and the guardian never ask it: money already locked must always be able to come back.

Two kinds of reasons:
  live      looked at every few seconds, and gone as soon as the cause is gone: a server that does not answer, two servers
            that do not tell the same story, no recent block, dear network fees, a guardian that is off or without coins,
            a full disk. No answer, or no look for a while, counts as a reason: silence never opens anything.
  latched   something that must not happen: a block replaced deeper than the confirmations we ask for, a swap that was
            lost, a damaged journal, a contract that is not ours. Written on disk; only the user takes it away, with the
            password.
The user can also stop one pair by hand. Everything is per coin or per pair: the other pairs go on."""
from __future__ import annotations

import json
import shutil
import threading
import time
from pathlib import Path

from common import CHAINS, PROFILE, Fail, require, write_json
from account_terms import ACCOUNT_CHAINS
from swap_engine import min_conf

EVERY = 6 if PROFILE == "lab" else 90  # seconds between two looks
STALE = 90 if PROFILE == "lab" else 600  # a chain that was not looked at for so long is closed
ROOM = 200 * 2**20  # bytes free on the disk: a journal that cannot be written protects nobody
ALL = "all"


def pair(a: str, b: str) -> str:
    return "+".join(sorted((a, b)))


class Safety:
    def __init__(self, path: Path, clock=time.monotonic):
        self.path, self.clock, self.lock = path, clock, threading.RLock()
        self.live, self.seen, self.deep = {}, {}, {}  # key -> {code: why}; chain -> last look; chain -> (height, hash)
        self.kept, self.fees = {"latched": {}, "paused": {}}, []  # fees: where each guardian wants its network fees
        if path.exists():
            try:
                kept = json.loads(path.read_text())
                require(set(kept) == {"latched", "paused"} and all(isinstance(v, dict) for v in kept.values()), "shape")
                self.kept = kept
            except (Fail, OSError, ValueError, TypeError):  # unreadable: what it said is unknown, so nothing is open
                path.replace(path.with_name(f"{path.name}.unreadable-{int(time.time())}"))
                self.latch(ALL, "file", "the safety file was unreadable")

    # --- reasons -----------------------------------------------------------------------------
    def set(self, key: str, code: str, why: str | None) -> None:
        with self.lock:
            reasons = self.live.setdefault(key, {})
            if why:
                reasons[code] = str(why)[:200]
            else:
                reasons.pop(code, None)

    def latch(self, key: str, code: str, why: str) -> None:
        with self.lock:
            if code not in self.kept["latched"].get(key, {}):
                self.kept["latched"].setdefault(key, {})[code] = {"why": str(why)[:200], "at": int(time.time())}
                write_json(self.path, self.kept)

    def pause(self, key: str) -> None:
        with self.lock:
            self.kept["paused"][key] = int(time.time())
            write_json(self.path, self.kept)

    def resume(self, key: str) -> None:
        """The user looked, and decided. What is still wrong closes it again at the next look."""
        with self.lock:
            self.kept["latched"].pop(key, None)
            self.kept["paused"].pop(key, None)
            if key in CHAINS:
                self.deep.pop(key, None)
            write_json(self.path, self.kept)

    def reasons(self, a: str, b: str) -> list[dict]:
        out = []
        with self.lock:
            for key in (ALL, a, b, pair(a, b)):
                if key in self.kept["paused"]:
                    out.append({"key": key, "code": "paused", "why": "stopped by the user", "kept": True})
                out += [{"key": key, "code": c, "why": x["why"], "kept": True} for c, x in self.kept["latched"].get(key, {}).items()]
                out += [{"key": key, "code": c, "why": w, "kept": False} for c, w in self.live.get(key, {}).items()]
            for chain in (a, b):
                at = self.seen.get(chain)
                if at is None or self.clock() - at > STALE:
                    out.append({"key": chain, "code": "unseen", "why": "not checked for a while", "kept": False})
        return out

    def require_open(self, a: str, b: str) -> None:
        found = self.reasons(a, b)
        if found:
            raise Fail("suspended for safety: " + "; ".join(f"{r['key']} {r['code']}: {r['why']}" for r in found)[:400])

    def view(self, chains) -> dict:
        chains = sorted(chains)
        return {"pairs": {pair(a, b): self.reasons(a, b) for i, a in enumerate(chains) for b in chains[i + 1:]},
                "fees": self.fees}

    # --- looks -------------------------------------------------------------------------------
    def look_at_chain(self, chain: str, ask, too_old) -> None:
        """ask(request) reads one server; too_old(number) says why a view is not the present, or None."""
        why = self._chain(chain, ask, too_old)
        if why["servers"]:  # free servers sometimes miss one question: asked once more before anything is closed
            why = self._chain(chain, ask, too_old)
        for code, text in why.items():
            self.set(chain, code, text)
        self.seen[chain] = self.clock()

    def _chain(self, chain: str, ask, too_old) -> dict:
        why = {"servers": None, "old": None, "fees": None}
        try:
            heights = [ask({"op": "height", "chain": chain, "node": n}) for n in (0, 1)]
            slack = max(3, CHAINS[chain].get("slack", 0))
            if abs(heights[0] - heights[1]) > slack:
                why["servers"] = f"the two servers are {abs(heights[0] - heights[1])} blocks apart"
            elif chain != "solana":  # only reads finalized blocks, which have no other version
                self._history(chain, min(heights) - min_conf(chain), ask, why)
            why["old"] = next((w for w in map(too_old, (0, 1)) if w), None)
            now, dearest = ask({"op": "fee-now", "chain": chain, "node": 0}), CHAINS[chain]["fees"][-1]
            if now is not None and 2 * now > dearest:
                why["fees"] = f"the network asks {now}, more than half of the {dearest} we may pay to save a deposit"
        except (Fail, KeyError, TypeError, ValueError, IndexError) as error:
            why["servers"] = f"a server does not answer: {error}"
        return why

    def _history(self, chain: str, height: int, ask, why: dict) -> None:
        """Both servers must show the same block where we already act; and that block must stay."""
        hashes = [ask({"op": "hash-at", "chain": chain, "node": n, "height": height}) for n in (0, 1)]
        if hashes[0] != hashes[1]:
            why["servers"] = f"the two servers show different blocks at height {height}"
            return
        old = self.deep.get(chain)
        if old and old[0] <= height and ask({"op": "hash-at", "chain": chain, "node": 0, "height": old[0]}) != old[1]:
            self.latch(chain, "reorganised", f"block {old[0]} was replaced after {min_conf(chain)} confirmations")
        self.deep[chain] = (height, hashes[0])

    def look_at_guardians(self, guards, needed: int, chains) -> None:
        """A first look, not a proof: the signed receipt asked just before a deposit is the real protection."""
        off, poor, fees = [], {}, []
        for guard in guards:
            try:
                info = guard.ask({"op": "info"})
                require(info.get("guardian") == guard.public, "another guardian answers there")
                for chain, one in (info.get("fees") or {}).items():
                    require(chain in ("ethereum", "solana") and len(one["address"]) < 64, "unknown fee address")
                    fees.append({"guardian": guard.public, "chain": chain, "address": one["address"], "enough": one["enough"] is True})
                for chain, problem in (info.get("trouble") or {}).items():
                    poor[chain] = f"{guard.place}: {problem}"
            except (Fail, AttributeError, KeyError, TypeError, ValueError) as error:
                off.append(f"{guard.place}: {error}")
        self.fees = fees
        why = "; ".join(off) or (f"{len(guards)} guardian(s), {needed} needed" if len(guards) < needed else None)
        self.set(ALL, "guardian", why)
        for chain in chains:
            self.set(chain, "guardian", poor.get(chain))

    def look_at_disk(self) -> None:
        free = shutil.disk_usage(self.path.parent).free
        self.set(ALL, "disk", f"only {free // 2**20} MB left on the disk" if free < ROOM else None)


def fee_now(node) -> int | None:
    """What one of our spends must pay today to be taken soon, in the unit of CHAINS[...]["fees"]. None: this kind of
    server does not say, or the fee is fixed by the rules of the network."""
    chain = node.chain
    if chain == "ethereum":
        return int(node.rpc("eth_gasPrice"), 16)
    if chain in ACCOUNT_CHAINS or chain in ("zcash", "pearl"):
        return None
    if hasattr(node, "fee_rate"):  # public server: satoshis per virtual byte
        return int(node.fee_rate() * 330)
    return int(node.rpc("getmempoolinfo")["mempoolminfee"] * 10**8 * 330 / 1000)


__all__ = ["ALL", "EVERY", "Safety", "fee_now", "pair"]
