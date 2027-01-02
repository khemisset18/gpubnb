#!/usr/bin/env python3
"""Crash-safe coordinator of one HTLC swap, for one party (Regtest laboratory).

The engine is a function of (signed terms, journal, what the nodes show). Each tick() looks at both chains
and does at most what is needed now, so that killing it anywhere and starting it again is always safe:

  * the funding transaction is signed, journalled (fsync) and only then broadcast: a restart sends the same
    bytes again and can never fund twice;
  * the preimage is journalled before it is used;
  * claims and refunds spend one fixed outpoint to one fixed address, so building them again is harmless.
    They are rebuilt, never replayed: a Zcash network upgrade invalidates a signature made before it;
  * NEW exposure needs every configured observer of both chains to be reachable and to agree on the tip.
    Claims and refunds of money already locked only need one working node of THEIR chain: an outage of the other
    chain, or an error there, must not hold them back;
  * Alice reveals the secret only if enough blocks remain before Bob's refund opens;
  * the order book plays no part once the terms are signed.

Without its journal, the engine restarts from the recovery bundle (terms.json, and secret for Alice). It then
finds the locks on chain by their script and may only claim or refund: it never funds.

Roles: Alice draws the secret, locks on `long` first, claims on `short`. Bob locks on `short`, claims on `long`.

    swap_engine.py tick <directory>        one tick; prints the state as JSON
Directory: terms.json, secret (Alice), runtime.json (nodes, signer socket, destinations), journal.jsonl.
Regtest only: Node objects come from lab_nodes, which refuses any other network.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import signal
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

import account_terms  # noqa: E402
import eth_leg  # noqa: E402
from account_terms import ACCOUNT_CHAINS  # noqa: E402
from candidate_htlc import build_synthetic_htlc_script  # noqa: E402
from lab_nodes import CHAINS, Fail, Node, RpcError, Unreachable, open_node, require  # noqa: E402
from signer_service import SignerClient  # noqa: E402

# Least values; lab_nodes.CHAINS asks for more where blocks are quick or cheap to replace (min_conf, final_conf, claim_margin).
MIN_CONF = 2           # confirmations of the other side's lock, on every observer, before acting on it
FINAL_CONF = 3         # confirmations of a spend before the swap is declared over
CLAIM_MARGIN = 3       # blocks that must remain before Bob's refund when Alice reveals the secret
BUMP_AFTER = 2         # blocks a spend may stay unconfirmed before its fee is raised
SAFETY_SECONDS = 1800  # Bob's refund opens at least this long before Alice's
# Blocks are random. The order of the two refunds must hold even if the long chain runs a third faster than
# its target while the short chain runs a third slower.
FAST, SLOW = 2 / 3, 4 / 3
ZERO = "0" * 64


class JournalCorrupt(Fail):
    pass


def crash_point(name: str) -> None:
    """Laboratory fault injection: die here, exactly like a power cut."""
    if os.environ.get("SWAP_CRASH_AT") == name:
        os.kill(os.getpid(), signal.SIGKILL)


class Journal:
    """Append-only, hash-chained, fsynced. A torn last line means its effect never started: it is kept aside."""

    def __init__(self, path: Path):
        self.path, self.records = path, []
        raw = path.read_bytes() if path.exists() else b""
        body, _, tail = raw.rpartition(b"\n")
        for n, line in enumerate(body.split(b"\n") if body else []):
            try:
                record = json.loads(line)
                digest = record.pop("digest")
            except (ValueError, KeyError, AttributeError):
                raise JournalCorrupt(f"journal line {n + 1} is unreadable") from None
            if record.get("seq") != n or record.get("prev") != self.head or digest != self._digest(record):
                raise JournalCorrupt(f"journal line {n + 1} breaks the hash chain")
            self.records.append(record | {"digest": digest})
        if tail:
            (path.parent / f"{path.name}.torn-{len(self.records)}").write_bytes(tail)
            with open(path, "r+b") as f:
                f.truncate(len(raw) - len(tail))
                os.fsync(f.fileno())

    @property
    def head(self) -> str:
        return self.records[-1]["digest"] if self.records else ZERO

    @staticmethod
    def _digest(record: dict) -> str:
        return hashlib.sha256(json.dumps(record, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def append(self, kind: str, **data) -> None:
        record = {"seq": len(self.records), "prev": self.head, "type": kind, "data": data}
        record["digest"] = self._digest(record)
        line = json.dumps(record).encode() + b"\n"
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        try:
            if os.environ.get("SWAP_CRASH_AT") == f"torn:{kind}":
                os.write(fd, line[:len(line) // 2])
                os.fsync(fd)
                os.kill(os.getpid(), signal.SIGKILL)
            os.write(fd, line)
            os.fsync(fd)
        finally:
            os.close(fd)
        if record["seq"] == 0:
            directory = os.open(self.path.parent, os.O_RDONLY)
            os.fsync(directory)
            os.close(directory)
        self.records.append(record)

    def last(self, kind: str) -> dict | None:
        return next((r["data"] for r in reversed(self.records) if r["type"] == kind), None)


def make_terms(*, long: str, short: str, secret_hash: bytes, alice: bytes, bob: bytes, long_height: int,
               short_height: int, long_blocks: int, short_blocks: int, accounts: dict | None = None,
               contracts: dict | None = None) -> dict:
    """Terms both parties sign before any money moves. Heights are absolute (on Solana: unix times).

    Ethereum and Solana only: accounts[party][chain] is the address of each party, contracts[chain] the contract."""
    terms = {
        "version": 1, "network": "regtest", "long": long, "short": short, "feeBps": 0,
        "secretHash": secret_hash.hex(), "alice": alice.hex(), "bob": bob.hex(),
        "longAmount": CHAINS[long]["amount"], "shortAmount": CHAINS[short]["amount"],
        "longLock": long_height + long_blocks, "shortLock": short_height + short_blocks,
        "longStart": long_height, "shortStart": short_height,
    }
    if accounts or contracts:
        terms |= {"accounts": accounts, "contracts": contracts}
    check_terms(terms)
    return terms


def check_terms(t: dict) -> None:
    require(t["version"] == 1 and t["network"] == "regtest", "Regtest terms only")
    require(t["feeBps"] == 0, "GPUbnb takes no commission: terms with a fee are refused")
    require(t["long"] in CHAINS and t["short"] in CHAINS and t["long"] != t["short"], "two known chains required")
    require(t["alice"] != t["bob"], "two distinct keys required")
    used = {t["long"], t["short"]} & set(ACCOUNT_CHAINS)
    require(set(t.get("contracts") or {}) == used, "one contract for each account chain, and no other")
    for party in ("alice", "bob"):
        own = (t.get("accounts") or {}).get(party) or {}
        require(set(own) == used, f"{party}: one address for each account chain, and no other")
        require("ethereum" not in own or own["ethereum"] == eth_leg.address(bytes.fromhex(t[party])),
                f"{party}: the Ethereum address does not belong to the key of the terms")
    require(safe_order(t["long"], t["longLock"] - t["longStart"], t["short"], t["shortLock"] - t["shortStart"]),
            "unsafe time-lock ordering")


def safe_order(long: str, long_blocks: int, short: str, short_blocks: int) -> bool:
    """True if the short refund opens SAFETY_SECONDS before the long one, with unlucky block times."""
    return short_blocks > 0 and (short_blocks * CHAINS[short]["seconds"] * SLOW + SAFETY_SECONDS
                                 <= long_blocks * CHAINS[long]["seconds"] * FAST)


def scripts(t: dict) -> dict[str, bytes]:
    def lock(leg: str, claimer: str, refunder: str) -> bytes:
        chain = t[leg]
        if chain in ACCOUNT_CHAINS:
            return account_terms.describe(
                chain=chain, network=t["contracts"][chain]["network"], contract=t["contracts"][chain]["address"],
                hash=t["secretHash"], claimer=t["accounts"][claimer][chain], refunder=t["accounts"][refunder][chain],
                amount=t[leg + "Amount"], lock=t[leg + "Lock"])
        return build_synthetic_htlc_script(*(bytes.fromhex(t[k]) for k in ("secretHash", claimer, refunder)),
                                           t[leg + "Lock"])
    return {"long": lock("long", "bob", "alice"), "short": lock("short", "alice", "bob")}


def claim_margin(chain: str) -> int:
    return CHAINS[chain].get("margin", CLAIM_MARGIN)


def min_conf(chain: str) -> int:
    return max(MIN_CONF, CHAINS[chain].get("minConf", MIN_CONF))


def final_conf(chain: str) -> int:
    return max(FINAL_CONF, CHAINS[chain].get("finalConf", FINAL_CONF))


class Side:
    """One chain of the swap, seen through all its observers."""

    def __init__(self, nodes: list[Node], script: bytes, amount: int, start: int):
        self.nodes, self.script, self.amount = nodes, script, amount
        self.chain, self.cfg = nodes[0].chain, nodes[0].cfg
        self.spk, self.start = nodes[0].lock_spk(script), start
        self.margin, self.is_account = claim_margin(self.chain), self.chain in ACCOUNT_CHAINS

    def look(self) -> None:
        self.views, self.live = [], []
        for node in self.nodes:
            try:
                self.views.append(node.scan(self.spk, self.start))
                self.live.append(node)
            except (Unreachable, RpcError):
                continue
        if not self.views:  # dark: nothing is known, so nothing here may be acted on or declared over
            self.best, self.tip, self.agreed = {"tip": None, "outputs": {}, "spends": {}}, None, False
            return
        self.best = max(self.views, key=lambda v: v["tip"])
        self.tip = self.best["tip"]
        # A lagging, partitioned or stopped observer shows as a different tip or a missing view.
        tips = [v["tip"] for v in self.views]
        self.agreed = len(self.views) == len(self.nodes) and isinstance(self.best.get("tipHash"), str) \
            and bool(self.best["tipHash"]) \
            and len({v.get("tipHash") for v in self.views}) == 1 \
            and max(tips) - min(tips) <= self.cfg.get("slack", 0)

    def conf(self, view, height) -> int:
        if height is None:
            return 0
        depth = view["tip"] - height + 1
        # A chain with its own finality mark: depth alone proves nothing.
        return depth if height <= view.get("final", height) else min(depth, 1)

    def lock(self):
        """(outpoint, value) of the lock worth acting on: exact amount, most confirmed first."""
        found = [(self.conf(self.best, o["height"]), p) for p, o in self.best["outputs"].items()
                 if o["value"] == self.amount]
        return max(found)[1] if found else None

    def confirmed_lock(self, point, depth: int) -> bool:
        """Every observer must attest the same unique exact deposit and inclusion height.

        Only for new exposure or declaring finality; recovery may still use one live node.
        An ambiguous repeated deposit is not automatic authority to expose funds or stop watching.
        """
        if point is None or not self.agreed or not self.views:
            return False
        funding = self.best["outputs"].get(point)
        if not funding or type(funding.get("height")) is not int:
            return False
        height = funding["height"]
        for view in self.views:
            out = view["outputs"].get(point)
            if (not out or type(out.get("value")) is not int or out["value"] != self.amount
                    or type(out.get("height")) is not int or out["height"] != height
                    or sum(o["value"] == self.amount for o in view["outputs"].values()) != 1
                    or (self.chain == "ethereum" and type(view.get("final")) is not int)
                    or self.conf(view, height) < depth):
                return False
        return True

    def safe_lock(self):
        """The lock only when all observers confirm the exact, unique and unspent deposit."""
        point = self.lock()
        if not self.confirmed_lock(point, min_conf(self.chain)):
            return None
        return point if all(point not in v["spends"] for v in self.views) else None

    def confirmed_spend(self, point):
        """Final agreement on the spend, not merely one observer reporting success."""
        if not self.confirmed_lock(point, min_conf(self.chain)):
            return None
        spend = self.best["spends"].get(point)
        if (not spend or not spend.get("txid") or type(spend.get("height")) is not int
                or spend["height"] < self.best["outputs"][point]["height"]):
            return None
        for view in self.views:
            seen = view["spends"].get(point)
            if (not seen or seen.get("txid") != spend["txid"] or type(seen.get("height")) is not int
                    or seen["height"] != spend["height"]
                    or seen.get("pushes") != spend.get("pushes")
                    or self.conf(view, spend["height"]) < final_conf(self.chain)):
                return None
        return spend

    def spend_of(self, point):
        """Best known spend of the lock: confirmed on the best chain, else seen anywhere."""
        if point in self.best["spends"]:
            return self.best["spends"][point]
        return next((v["spends"][point] | {"height": None} for v in self.views if point in v["spends"]), None)

    def send(self, raw: bytes) -> dict:
        """Give the transaction to every live node; one acceptance is enough."""
        ok, errors = [], []
        for node in self.live:
            try:
                ok.append(node.send(raw))
            except (RpcError, Unreachable) as error:
                text = str(error).lower()
                (ok if "already" in text or "in mempool" in text or "duplicate" in text else errors).append(text[:200])
        return {"ok": bool(ok), "errors": errors}


class Engine:
    def __init__(self, directory: Path, *, nodes: dict | None = None, secret: bytes | None = None):
        """secret: Alice's, when the caller has it; otherwise it is read from the file `secret` of this directory."""
        self.dir = Path(directory)
        self.guard = open(self.dir / "engine.lock", "w")
        try:
            fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Fail("another engine already runs on this swap") from None
        try:
            self._open(nodes, secret)
        except BaseException:  # a damaged journal: the caller repairs, and opens this directory again
            self.guard.close()
            raise

    def _open(self, nodes: dict | None, secret: bytes | None) -> None:
        self.terms = json.loads((self.dir / "terms.json").read_text())
        check_terms(self.terms)
        runtime = json.loads((self.dir / "runtime.json").read_text())
        self.role = runtime["role"]
        require(self.role in ("alice", "bob"), "unknown role")
        self.journal = Journal(self.dir / "journal.jsonl")
        digest = hashlib.sha256(json.dumps(self.terms, sort_keys=True).encode()).hexdigest()
        opened = self.journal.last("OPEN")
        if opened is None:
            # No journal: a fresh swap says so explicitly, anything else is a recovery and may not fund.
            self.journal.append("OPEN", terms=digest, role=self.role, mayFund=runtime.get("fresh") is True)
            opened = self.journal.last("OPEN")
        require(opened["terms"] == digest and opened["role"] == self.role, "journal belongs to other terms")
        self.may_fund = opened["mayFund"]
        self.signer = SignerClient(runtime["signer"], bytes.fromhex(self.terms[self.role]))
        # Ignored by the account chains: their contract only pays the addresses of the terms.
        self.dest = {k: bytes.fromhex(v) for k, v in runtime["destinations"].items()}
        code = scripts(self.terms)
        nodes = nodes or {leg: [open_node(s) for s in runtime["nodes"][leg]] for leg in ("long", "short")}
        self.side = {leg: Side(nodes[leg], code[leg], self.terms[leg + "Amount"], self.terms[leg + "Start"])
                     for leg in ("long", "short")}
        self.own, self.other = ("long", "short") if self.role == "alice" else ("short", "long")
        self.secret = None
        if self.role == "alice":
            self.secret = secret or bytes.fromhex((self.dir / "secret").read_text().strip())
            require(len(self.secret) == 32 and hashlib.sha256(self.secret).hexdigest() == self.terms["secretHash"],
                    "secret does not match the terms")
        self.notes: list[str] = []

    def close(self) -> None:
        self.guard.close()

    # --- actions -----------------------------------------------------------------------------
    def _fund(self) -> None:
        side = self.side[self.own]
        txid, raw = side.nodes[0].funding(side.script, side.amount, *([self.signer] if side.is_account else []))
        crash_point("before_fund_journal")
        self.journal.append("FUND", txid=txid, raw=raw.hex())
        crash_point("after_fund_journal")
        self._resend_funding()
        crash_point("after_fund_broadcast")

    def _resend_funding(self) -> None:
        result = self.side[self.own].send(bytes.fromhex(self.journal.last("FUND")["raw"]))
        self.notes.append(f"funding sent: {result}")

    def _spend(self, leg: str, point, branch: str, preimage: bytes = b"") -> None:
        """Broadcast, rebroadcast or speed up our spend of one lock."""
        side, kind = self.side[leg], f"{branch.upper()}_{leg.upper()}"
        seen = side.spend_of(point)
        if seen and seen["height"] is not None:
            return
        fees, last = side.cfg["fees"], self.journal.last(kind)
        level = last["level"] if last else 0
        if seen and last is None:
            # Sent before the journal was lost: start the clock now, or a cheap spend would never be sped up.
            self.journal.append(kind, level=0, height=side.tip, adopted=seen["txid"])
            return
        stuck = last is not None and side.tip - last["height"] >= side.cfg.get("bumpAfter", BUMP_AFTER)
        if seen and not stuck:
            return
        if stuck and seen and side.cfg["bump"] == "cpfp":
            child = side.live[0].cpfp(seen["txid"], fees[min(level + 1, len(fees) - 1)])
            self.journal.append(kind, level=level + 1, height=side.tip, child=child)
            self.notes.append(f"{kind}: child pays for parent")
            return
        if stuck and seen and (side.cfg["bump"] == "none" or level + 1 >= len(fees)):
            return  # already at the top of the ladder: nothing more to offer
        if stuck:
            level = min(level + 1, len(fees) - 1)
        while True:
            raw = side.live[0].spend(side.script, point, side.amount, self.dest[leg], self.signer, branch=branch,
                                     preimage=preimage, fee=fees[level],
                                     locktime=self.terms[leg + "Lock"] if branch == "refund" else 0)
            crash_point(f"before_{branch}_journal")
            self.journal.append(kind, level=level, height=side.tip)
            crash_point(f"after_{branch}_journal")
            result = side.send(raw)
            crash_point(f"after_{branch}_broadcast")
            self.notes.append(f"{kind} level {level}: {result}")
            if result["ok"] or level + 1 >= len(fees):
                return
            level += 1  # refused at this fee (full mempool, relay floor): offer more now

    # --- decisions ---------------------------------------------------------------------------
    def tick(self) -> dict:
        self.notes = []
        own, other = self.side[self.own], self.side[self.other]
        self._look()
        own_point, other_point = own.lock(), other.lock()
        own_spend = own.spend_of(own_point) if own_point else None
        other_spend = other.spend_of(other_point) if other_point else None
        funded = self.journal.last("FUND")

        if self.role == "bob" and self.secret is None:
            self._learn(own_spend)

        if own_point is None and own.views:
            dead = funded and own.is_account and own.live[0].expired(bytes.fromhex(funded["raw"]))
            if funded and not dead:
                if own.tip + own.margin < self.terms[self.own + "Lock"]:
                    self._resend_funding()  # reorganised out or evicted: same bytes again
            elif self._may_expose(own, other):  # never funded, or a Solana deposit that expired before landing
                self._fund()

        failed = None
        claiming = self.journal.last(f"CLAIM_{self.other.upper()}") is not None
        if self.secret and other_point and (other_spend is None or other_spend["height"] is None):
            # Alice publishes the secret by claiming. Once it is out, or for Bob, claim without conditions.
            if claiming or self.role == "bob" or (
                    own.safe_lock() and other.safe_lock()
                    and own.tip + own.margin < self.terms[self.own + "Lock"]
                    and other.tip + other.margin < self.terms[self.other + "Lock"]):
                if not (other_spend and self._is_refund(other_spend)):
                    try:
                        self._spend(self.other, other_point, "claim", self.secret)
                    except Fail as error:
                        failed = error  # our own refund may be due in this same tick: raise only afterwards

        if own_point and own.tip >= self.terms[self.own + "Lock"]:
            if own_spend is None or (own_spend["height"] is None and self._is_refund(own_spend)):
                self._spend(self.own, own_point, "refund")
        if failed:
            raise failed
        return self.state()

    def _look(self) -> None:
        for side in self.side.values():
            side.look()
        require(any(side.views for side in self.side.values()), "no node answers on either chain")
        self.notes += [f"{side.chain}: no node answers" for side in self.side.values() if not side.views]

    def _is_refund(self, spend: dict) -> bool:
        return not any(len(p) == 32 and hashlib.sha256(p).hexdigest() == self.terms["secretHash"]
                       for p in spend["pushes"])

    def _learn(self, own_spend) -> None:
        saved = self.journal.last("PREIMAGE")
        if saved:
            self.secret = bytes.fromhex(saved["preimage"])
        elif own_spend and not self._is_refund(own_spend):
            secret = next(p for p in own_spend["pushes"]
                          if hashlib.sha256(p).hexdigest() == self.terms["secretHash"] and len(p) == 32)
            crash_point("before_preimage_journal")
            self.journal.append("PREIMAGE", preimage=secret.hex())
            crash_point("after_preimage_journal")
            self.secret = secret

    def _may_expose(self, own: Side, other: Side) -> bool:
        if not self.may_fund:
            self.notes.append("recovery mode: never funds")
            return False
        if not (own.agreed and other.agreed):
            self.notes.append("observers disagree or are missing: no new exposure")
            return False
        if any(view["outputs"] for view in own.views):
            self.notes.append("an observer sees a deposit already: no new exposure")
            return False
        left = {leg: self.terms[leg + "Lock"] - self.side[leg].tip for leg in ("long", "short")}
        if not safe_order(self.terms["long"], left["long"], self.terms["short"],
                          left["short"]) or left["short"] <= self.side["short"].margin + min_conf(self.terms["short"]):
            self.notes.append("too late to lock safely")
            return False
        for side in (own, other):
            if side.is_account:
                try:
                    for node in side.nodes:
                        node.verify_contract(side.script)
                except Fail as error:
                    self.notes.append(f"contract refused: {error}")
                    return False
        if self.role == "bob" and other.safe_lock() is None:
            self.notes.append("Alice's lock is not confirmed on every observer")
            return False
        return True

    def observers_disagree(self) -> bool:
        return not all(side.agreed for side in self.side.values())

    # --- result ------------------------------------------------------------------------------
    def state(self) -> dict:
        """settled / refunded / unexposed are final; everything else means: keep ticking."""
        own, other = self.side[self.own], self.side[self.other]
        self._look()
        self.notes = list(dict.fromkeys(self.notes))
        own_point, other_point = own.lock(), other.lock()

        own_spend = own.confirmed_spend(own_point)
        other_spend = other.confirmed_spend(other_point)
        name = "running"
        if own_point is None and (not (own.agreed and other.agreed)
                                  or any(v["outputs"] for v in own.views)
                                  or self.journal.last("FUND") is not None):
            pass  # unknown is not the same as unexposed
        elif own_point is None:
            over = min(own.tip - self.terms[self.own + "Lock"], other.tip - self.terms[self.other + "Lock"]) >= 0
            if over or not (self.may_fund or self.observers_disagree()):
                name = "unexposed"
        elif own_spend:
            if self._is_refund(own_spend):
                name = "refunded"
            elif other_spend and not self._is_refund(other_spend):
                name = "settled"
            elif other_spend:
                name = "LOST"  # the other side took both: must never happen
        return {"role": self.role, "state": name, "ownLock": own_point, "notes": self.notes,
                "tips": {self.own: own.tip, self.other: other.tip}}


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "tick":
        sys.exit(__doc__)
    engine = Engine(Path(sys.argv[2]))
    print(json.dumps(engine.tick()))
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
