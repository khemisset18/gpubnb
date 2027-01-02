#!/usr/bin/env python3
"""The wallet: balances, and the engine of every swap of this user. Holds no key (vault.py) and no user interface
(server.mjs). TEST MODE, coins without value.

    wallet.py <directory> <hub.json>          answers on <directory>/wallet.sock

One directory per swap, in <directory>/swaps/<id>: swap.json (what this file knows), terms.json and journal.jsonl (the
engine's own files). Killing this program, or the computer, at any moment is safe: it goes on where it was.

Rule added to the engine: Bob deposits nothing, and nobody deposits Ethereum or Solana, until EVERY guardian of this
wallet has just proved that it is looking after the package of this very swap (watching.py). Alice's other deposits need
no guardian: if she disappears, they wait for her. Refunds and claims never wait for a guardian. See guardian.py.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import hublink  # noqa: E402  (asks the hub for the speed of the clock before anything else is imported)
from common import (CHAINS, CONTRACTS, DECIMALS, EXTRA, GAS, GAS_PRICE, MAXIMUM, MINIMUM, PAY_AGAIN, PLANS, PROFILE, REAL,  # noqa: E402
                    SLOW_SHORT, SPEED, TERMS_NETWORK, TICK, Fail, Unreachable, alone, ask, leave_with_parent,
                    network_id, require, serve, write_json)

import eth_leg  # noqa: E402
import sol_leg  # noqa: E402
from account_nodes import EthNode, SolNode  # noqa: E402
from account_terms import ACCOUNT_CHAINS  # noqa: E402
from electrum_node import read_transaction  # noqa: E402
from guardian import prepare  # noqa: E402
from lab_nodes import Node  # noqa: E402
from swap_engine import (FAST, SLOW, Engine, JournalCorrupt, check_terms, claim_margin, final_conf, min_conf,  # noqa: E402
                         safe_order)
import destination  # noqa: E402
import safety  # noqa: E402
from vault import DUST, MAX_INPUTS, UTXO, network_fee  # noqa: E402
from watching import Keeper, digest, oldest  # noqa: E402

FINAL = ("settled", "refunded", "unexposed", "LOST")


class CoinNode(Node):
    """A coin chain seen through the hub; deposits are signed by the vault."""

    def __init__(self, chain, number, wallet, swap=None):  # pylint: disable=super-init-not-called
        self.chain, self.kind, self.cfg = chain, "hub", CHAINS[chain]
        self.wallet, self.swap, self.number = wallet, swap, number

    def _ask(self, op, **more):
        return self.wallet.hub.node({"op": op, "chain": self.chain, "node": self.number, **more})

    def rpc(self, method, *params, **_):
        return self._ask("rpc", method=method, params=params)

    def height(self):
        return self._ask("height")

    def next_branch(self):
        return self._ask("next-branch")

    def scan(self, spk, since):
        view = self._ask("scan", spk=spk.hex(), since=since)
        view["outputs"] = {(t, n): o for t, n, o in view["outputs"]}
        view["spends"] = {(t, n): s | {"pushes": [bytes.fromhex(x) for x in s["pushes"]]} for t, n, s in view["spends"]}
        return view

    def send(self, raw):
        return self._ask("send", raw=raw.hex())

    def funding(self, script, amount):
        return self.wallet.deposit(self.swap, self)

    def cpfp(self, parent, fee):
        value = next(o["value"] for o in self.rpc("getrawtransaction", parent, 1)["vout"] if o["n"] == 0)
        coin = {"txid": parent, "vout": 0, "value": int(Decimal(value) * 10**8)}
        return self.send(bytes.fromhex(self.wallet.vault({"op": "child", "chain": self.chain, "coin": coin,
                                                          "fee": fee})["raw"]))


def account_node(chain, number, wallet):
    node = {"ethereum": EthNode, "solana": SolNode}[chain]({"chain": chain, "kind": "hub", "rpcPort": 0})
    node.rpc = lambda method, *params, **_: wallet.hub.node(
        {"op": "rpc", "chain": chain, "node": number, "method": method, "params": params})
    return node


ASK_GUARDIANS = 20 if PROFILE == "lab" else 120  # seconds between two questions while a swap runs
LANDS_WITHIN, KNOWN_FOR = 300, 86_400  # seconds: a Solana payment not in a block by then never will be; servers forget old ones
# Coins whose contract any other wallet can pay. Real Zcash wallets use formats that zcash_node.py does not read.
FROM_OUTSIDE = (set(UTXO) | {"ethereum", "solana"}) - ({"zcash"} if REAL else set())
LATE_DAYS = 14  # days during which a payment that came too late, twice or with a wrong amount is still given back
PAYOUT_PATIENCE = 900  # seconds; then what a swap brought stays in this wallet


def out_of_date(wallet, chain: str, number: int) -> str | None:
    """Why the view of this server may not be the present, or None. Two servers stopped at the same old block agree
    with each other: without this, a deposit could be made with time-locks that are already too short, or the secret
    given away when the other side can already take its coins back. Public networks only: a private one makes a block
    only when somebody needs it."""
    if PROFILE == "lab":
        return None
    age = time.time() - wallet.hub.node({"op": "tip-time", "chain": chain, "node": number})
    if age > oldest(chain):
        return f"{chain}: the last block is {int(age // 60)} minutes old, nothing new is risked before the next one"
    # Bitcoin allows a block to be dated two hours ahead. More than that: the clock of this computer is wrong.
    if age < (-600 if chain in ACCOUNT_CHAINS else -7200):
        return f"{chain}: the clock of this computer is late, nothing new is risked"
    return None


PROTECTED = ("dogecoin", "litecoin")


def require_peers(hub):
    guards = hub.guards
    hosts = [g.place.rsplit(":", 1)[0].lower().rstrip(".") for g in guards]
    hosts = ["localhost" if h in ("localhost", "127.0.0.1", "::1", "[::1]") else h for h in hosts]
    require(len(set(hosts)) >= 2 and len(guards) >= max(2, hub.needed)
            and all(isinstance(g.public, str) and re.fullmatch(r"[a-f0-9]{64}", g.public) for g in guards)
            and len({g.public for g in guards}) == len(guards)
            and len({g.place.lower() for g in guards}) == len(guards),
            "two distinct refund guardians required")


class GuardedEngine(Engine):
    wallet = None
    guarded, stopped = None, False  # the lock of Alice covered by the guardian; the user changed their mind
    handed = False  # the guardians hold a package for this swap
    cover = None  # asks every guardian now: why the swap is not covered, or None
    outside, payable = False, False  # the user pays the contract from another wallet; now is a safe moment to do it
    recovered = False  # its journal was lost: a deposit may exist that nothing here remembers

    def state(self):
        """Without a journal, "nothing was deposited" is only sure once both time-locks are over."""
        out = super().state()
        if (self.recovered or self.journal.last("SHOWN") is not None) and out["state"] == "unexposed":
            over = all(s.tip is not None and s.tip >= self.terms[leg + "Lock"] for leg, s in self.side.items())
            out["state"] = "unexposed" if over else "running"
        return out

    def _fund(self):
        """From another wallet: nothing is signed here. The address of the contract is shown, and only as long as every
        condition of a deposit holds. As soon as anything has arrived there, it is never shown again."""
        if not self.outside:
            if REAL and self.side[self.own].chain in PROTECTED:
                require_peers(self.wallet.hub)
            super()._fund()
        elif self.side[self.own].best["outputs"]:
            self.notes.append("another amount was received: it comes back after the delay")
        else:
            if self.journal.last("SHOWN") is None:
                self.journal.append("SHOWN")  # from now on a payment may exist that is not seen yet
            self.payable = True

    def _resend_funding(self):
        # Both the initial broadcast and journal replay pass through this gate.
        own = self.side[self.own]
        if REAL and own.chain in PROTECTED:
            if self.outside or self.recovered or self.stopped:
                return
            record = self.journal.last("FUND")
            tx = read_transaction(bytes.fromhex(record["raw"]))
            outputs = [o for o in tx["vout"] if o["spk"] == own.spk.hex()]
            require(tx["txid"] == record["txid"] and len(outputs) == 1
                    and outputs[0]["value"] == own.amount, "unexpected funding output")
            point = [tx["txid"], outputs[0]["n"]]
            if not self.before_broadcast(self, point):
                self.notes.append("waiting for signed refund coverage before broadcast")
                return
            # Recheck both chains after remote calls. An earlier safe window may have closed.
            self._look()
            if any(view["outputs"] for view in own.views) or not self._may_expose(own, self.side[self.other]):
                return
            if not self.refund_current(point):
                return
        super()._resend_funding()

    def pay_before(self) -> float:
        """Until when a payment made now by hand is still in time, with the usual pace of the blocks."""
        short = self.side["short"]
        left = self.terms["shortLock"] - short.tip - short.margin - min_conf(short.chain)
        return time.time() + left * (1 if short.chain == "solana" else CHAINS[short.chain]["seconds"] / SPEED)

    def give_back(self, send: bool = True) -> bool:
        """Once the swap is over: whatever is still on our contract, a payment too late, twice or of another amount, comes
        back after the time-lock. True when nothing is left there."""
        side, clear = self.side[self.own], True
        if not side.agreed:  # the value of a coin is only believed when every server says the same
            return False
        for point, seen in side.best["outputs"].items():
            fee, spend = side.cfg["fees"][0], side.spend_of(point)
            if spend and spend["height"] is not None or seen["value"] <= 2 * fee:
                continue
            clear = False
            if any((view["outputs"].get(point) or {}).get("value") != seen["value"] for view in side.views):
                continue
            if send and spend is None and side.tip >= self.terms[self.own + "Lock"]:
                raw = side.live[0].spend(side.script, point, seen["value"], self.dest[self.own], self.signer, branch="refund",
                                         fee=fee, locktime=self.terms[self.own + "Lock"])
                self.notes.append(f"given back: {side.send(raw)}")
        return clear

    def _look(self):
        """A side seen in the past counts as one whose observers disagree: no deposit, and the secret stays secret.
        Refunds, and claims whose secret is already out, go on."""
        super()._look()
        for side in self.side.values():
            for number in range(len(side.nodes)) if side.agreed else ():
                try:
                    reason = out_of_date(self.wallet, side.chain, number)
                except (Fail, KeyError, TypeError, ValueError) as error:
                    reason = f"{side.chain}: the age of the last block is unknown ({error})"
                if reason:
                    side.agreed = False
                    self.notes.append(reason)
                    break

    def _may_expose(self, own, other):
        if self.stopped:
            self.notes.append("cancelled by the user before any deposit")
            return False
        if self.role == "bob" and list(other.safe_lock() or ()) != self.guarded:
            self.notes.append("waiting for the guardian before any deposit")
            return False
        if self.role == "alice" and own.is_account and not self.handed:
            self.notes.append("waiting for the guardian before any deposit")
            return False
        if not super()._may_expose(own, other):
            if any(n.startswith("contract refused") for n in self.notes):
                for side in (own, other):
                    if side.is_account:
                        self.wallet.safety.latch(side.chain, "contract", "the contract on this network is not ours")
            return False
        try:
            self.wallet.safety.require_open(own.chain, other.chain)
        except Fail as error:
            self.notes.append(str(error))
            return False
        if self.role == "bob" or own.is_account:  # last, so that the answer is seconds old when the deposit is signed
            reason = self.cover()  # pylint: disable=not-callable
            if reason:
                self.notes.append(f"waiting for the guardian before any deposit: {reason}")
                return False
        return True


class Swap:
    def __init__(self, wallet, folder: Path):
        self.wallet, self.dir, self.id = wallet, folder, folder.name
        self.lock, self.engine = threading.RLock(), None
        self.watched, self.asked = {}, 0.0  # what each guardian said last, and when they were asked
        self.lost, self.slow, self.asking = set(), {}, None  # who lost the package; who hangs until when; the thread
        self.data = json.loads((folder / "swap.json").read_text())
        self.live = {}

    def save(self, **changes):
        self.data |= changes
        write_json(self.dir / "swap.json", self.data)

    @property
    def terms(self):
        return self.data["terms"]

    @property
    def role(self):
        return self.data["role"]

    def nodes(self):
        out = {}
        for leg in ("long", "short"):
            chain = self.terms[leg]
            out[leg] = [account_node(chain, i, self.wallet) if chain in ACCOUNT_CHAINS
                        else CoinNode(chain, i, self.wallet, self.id) for i in (0, 1)]
        return out

    def legs(self):
        return ("long", "short") if self.role == "alice" else ("short", "long")

    # --- steps -------------------------------------------------------------------------------
    def step(self):
        with self.lock:
            phase = self.data["phase"]
            if phase == "prepare" and self._gas_ready():
                self._open_engine_files()
                self.save(phase="run")
            elif phase == "run":
                self._run()
            elif phase == "sweep" and self._swept():
                if self.data.get("state") == "refunded" and self.data.get("back"):  # the deposit goes home instead
                    self.data["payout"], self.data["returning"] = self.data.pop("back"), True
                on = self.data.get("payout") and (self.data.get("state") == "settled" or self.data.get("returning"))
                self.save(phase="payout" if on else "done",
                          endedAt=self.data.get("endedAt") or int(time.time()))
            elif phase == "payout" and self._paid_out():
                self.save(phase="done", endedAt=self.data.get("endedAt") or int(time.time()))
            if self.data["phase"] == "done" and self.data.get("shown"):  # the address was shown: somebody may still pay it
                self.save(phase="late")
            if self.data["phase"] == "late" and time.time() - self.data.get("lookedLate", 0) > (30 if PROFILE == "lab" else 1800):
                self._late()

    def _late(self):
        """Over for the user. A payment that comes now would be nobody's business: it is looked for, and given back."""
        self.data["lookedLate"] = time.time()
        engine = self._engine()
        chain = self.terms[self.legs()[0]]
        try:
            engine._look()  # pylint: disable=protected-access
            account = self.terms["accounts"][self.role][chain] if chain in ACCOUNT_CHAINS else None
            if account and not engine.give_back(send=False) and self.wallet.balance_of(chain, account) < GAS[chain] // 4:
                self.wallet.pay_gas(self.id, chain)  # what was left for the fees has gone back to the wallet already
            clear = engine.give_back()
        finally:
            engine.close()
        if clear and self.data.get("onContract") and not self._swept():
            clear = False
        old = time.time() - self.data["endedAt"] > LATE_DAYS * 86_400
        if not clear:
            self._blocks_wanted([chain])
        self.save(phase="done" if clear and old else "late", shown=not (clear and old), onContract=not clear)

    def _gas_ready(self) -> bool:
        """Ethereum and Solana: this swap has its own account, filled from the wallet before anything else."""
        if self.data.get("cancelled"):
            self.save(phase="sweep", state="unexposed")
            return False
        ready = True
        for chain in sorted({self.terms["long"], self.terms["short"]} & set(ACCOUNT_CHAINS)):
            own = self.terms[self.legs()[0]] == chain and not self.data.get("outside")
            need = GAS[chain] // 2 + (self.terms[self.legs()[0] + "Amount"] if own else 0)
            if self.wallet.balance_of(chain, self.terms["accounts"][self.role][chain]) >= need:
                continue
            ready = False
            sent = self.data.setdefault("gas", {})
            if time.time() - sent.get(chain, 0) > PAY_AGAIN * 1.5:  # never two payments for one need, unless the first was lost
                sent[chain] = time.time()
                self.save()
                self.wallet.pay_gas(self.id, chain)
        return ready

    def _open_engine_files(self, fresh=True):
        opened = self.wallet.vault({"op": "open", "id": self.id, "role": self.role, "terms": self.terms})
        write_json(self.dir / "terms.json", self.terms)
        write_json(self.dir / "runtime.json", {"role": self.role, "fresh": fresh, "signer": opened["socket"],
                                               "destinations": opened["destinations"], "nodes": {}})

    def _recover(self, why: str):
        """The journal cannot be trusted. The chains and the vault know enough to claim or refund, never to deposit."""
        journal = self.dir / "journal.jsonl"
        if journal.exists():  # kept for whoever looks into it
            journal.replace(journal.with_name(f"journal.jsonl.damaged-{int(time.time())}"))
        self.save(recovered=True)
        self._open_engine_files(fresh=False)
        self.wallet.safety.latch(safety.ALL, "journal", why)

    def _blocks_wanted(self, chains) -> None:
        """The private lab only makes blocks for swaps it knows from a guardian. A payment of another amount has none: without
        this the time-lock would never end there. Real chains never stop."""
        for chain in chains if PROFILE == "lab" else ():
            self.wallet.hub.node({"op": "waiting", "chain": chain, "node": 0})

    def _engine(self):
        secret = None
        if self.role == "alice":  # it comes from the seed each time: whoever reads it could take her deposit
            secret = bytes.fromhex(self.wallet.vault({"op": "secret", "id": self.id}))
            (self.dir / "secret").unlink(missing_ok=True)  # written there by the first versions
        try:
            engine = GuardedEngine(self.dir, nodes=self.nodes(), secret=secret)
        except JournalCorrupt as error:
            self._recover(f"swap {self.id[:8]}: {error}")
            engine = GuardedEngine(self.dir, nodes=self.nodes(), secret=secret)
        engine.recovered = bool(self.data.get("recovered"))
        engine.wallet, engine.cover = self.wallet, self.uncovered
        engine.before_broadcast, engine.refund_current = self._before_broadcast, self._refund_current
        engine.guarded = self.data.get("guarded", {}).get("long")
        engine.handed = "guarded" in self.data
        engine.outside = bool(self.data.get("outside"))
        return engine

    def _run(self):
        if self.engine is None:
            self.engine = self._engine()
        engine = self.engine
        engine.stopped, engine.payable = bool(self.data.get("cancelled")), False
        try:
            engine._look()  # pylint: disable=protected-access
            self._give_to_guardian(engine)
            state = engine.tick()
            self._give_to_guardian(engine)
            self._ask_guardians()
            shown = engine.journal.last("SHOWN") is not None
            if shown and not self.data.get("shown"):  # written down before anybody can see the address
                self.save(shown=True)
            if shown and state["state"] == "running":
                self._blocks_wanted(self.terms[leg] for leg in ("long", "short"))
        except BaseException:
            engine.close()
            self.engine = None  # start again from the files, exactly like after a power cut
            raise
        self.live = {"state": state["state"], "notes": state["notes"], "legs": self._progress(engine), "at": time.time()}
        if engine.payable and state["state"] == "running" and not (REAL and self.terms[engine.own] in PROTECTED):
            side = engine.side[engine.own]
            to, call = side.spk.hex(), {}
            if side.chain in ("dogecoin", "litecoin"):
                # The UI independently decodes the payment address before exposing the QR.
                call["outputScript"] = to
            if side.chain == "solana":  # no address to send to: see outside_deposit
                to = self.terms["contracts"]["solana"]["address"]
            elif side.chain == "ethereum":
                to, call = self.terms["contracts"]["ethereum"]["address"], {"data": "0x" + eth_leg.deposit_data(side.script).hex()}
            self.live["pay"] = {"chain": side.chain, "amount": str(side.amount), "to": destination.show(side.chain, to),
                                "before": int(engine.pay_before()), **call}
        # Nothing was ever deposited, and nothing can be any more: no reason to keep the user waiting.
        idle = engine.stopped and engine.journal.last("FUND") is None and not shown and not self.data.get("recovered")
        if state["state"] in FINAL or idle:
            self.save(phase="sweep", state="unexposed" if idle else state["state"], legs=self.live["legs"],
                      endedAt=int(time.time()))
            engine.close()
            self.engine = None
            if state["state"] == "LOST":  # must never happen: nothing new before somebody has understood why
                self.wallet.safety.latch(safety.pair(self.terms["long"], self.terms["short"]), "lost", f"swap {self.id[:8]} was lost")

    def _refund_current(self, point):
        guards = self.wallet.hub.guards
        try:
            require_peers(self.wallet.hub)
        except Fail:
            return False
        made = self.data.get("package") or {}
        return (made.get("points", {}).get(self.legs()[0]) == point
                and all(self.data.get("given", {}).get(g.place) == made["hash"]
                        and self._guardian_view(g)["state"] == "active"
                        and not self._guardian_view(g)["why"] for g in guards))

    def _before_broadcast(self, engine, point):
        require_peers(self.wallet.hub)
        self._give_to_guardian(engine, point)
        return self.uncovered() is None and self._refund_current(point)

    def _give_to_guardian(self, engine, proposed=None):
        """One package, the same for every guardian, until something new is seen on the chains. A guardian that did not
        take it is asked again at the next look; meanwhile nothing new is deposited."""
        points = {}
        for leg, side in engine.side.items():
            point = side.lock()
            # Alice's lock as Bob will act on it: only once every node agrees that it is buried.
            if leg != self.legs()[0]:
                point = side.safe_lock() if self.role == "bob" and engine.journal.last("FUND") is None else point
            if point:
                points[leg] = list(point)
        made = self.data.get("package")
        if proposed is not None:
            own = self.legs()[0]
            previous = (made or {}).get("points", {}).get(own)
            require(previous in (None, proposed) and points.get(own, proposed) == proposed,
                    "another funding output is already tracked")
            points[own] = proposed
        # Ethereum and Solana refunds need no signature: Alice's package leaves before her deposit does. Waiting to see
        # the deposit would leave it unguarded if her computer stopped between the two.
        early = self.role == "alice" and made is None and (
            self.terms["long"] in ACCOUNT_CHAINS or
            (self.data.get("outside") and self.terms["long"] in ("dogecoin", "litecoin")))
        points = (made["points"] if made else {}) | points  # a server that is silent now takes nothing back
        package = None
        if (points or early) and (made is None or points != made["points"] or (package := self._package(made)) is None):
            package = json.loads(json.dumps(prepare(
                self.terms, self.role, engine.signer, {k: v.nodes[0] for k, v in engine.side.items()},
                {k: tuple(v) for k, v in points.items()}, engine.dest)))
            made = {"points": points, "hash": digest(package), "number": (made or {}).get("number", 0) + 1}
            write_json(self.dir / "package.json", package)
            self.save(package=made)
            # Do not let the previous acknowledgement cover the new deposit.
            self.asked = 0.0
        if made is None:
            return
        name, given = f"{self.id}-{self.role}", dict(self.data.get("given") or {})
        late = [g for g in self.wallet.hub.guards if given.get(g.place) != made["hash"] or g.place in self.lost]
        late = [g for g in late if time.monotonic() > self.slow.get(g.place, 0)]
        if late:
            package = package or self._package(made)
            proof = self.wallet.vault({"op": "guard-proof", "id": self.id, "number": made["number"], "package": made["hash"]})
            own = self.legs()[0]
            protected = self.data.get("outsideQr") or (REAL and not self.data.get("outside"))
            if protected and own in points and self.terms[own] in PROTECTED:
                # Persist the exact authorization before the first network call.
                # A locked restart can deliver it but cannot sign or fund anything.
                self.save(refundDelivery={"profile": PROFILE, "hash": made["hash"], "number": made["number"],
                                          "proof": proof, "targets": {g.place: g.public for g in self.wallet.hub.guards}})
        for guard in late:
            began = time.monotonic()
            try:
                guard.give(name, package, made["number"], proof)
            except Fail as error:
                if time.monotonic() - began > 3:  # it hangs: the swap itself must not wait for it at every look
                    self.slow[guard.place] = time.monotonic() + 60
                engine.notes.append(f"guardian {guard.place}: {error}")
                continue
            given[guard.place] = made["hash"]
            self.lost.discard(guard.place)
            self.save(given=given)
        if late and all(given.get(g.place) == made["hash"] for g in self.wallet.hub.guards):
            self.save(guarded=points)
            engine.guarded, engine.handed = points.get("long"), True

    def _package(self, made: dict) -> dict | None:
        """The package as it was given: signing it again would make another one."""
        try:
            package = json.loads((self.dir / "package.json").read_text())
        except (OSError, ValueError):
            return None
        return package if digest(package) == made["hash"] else None

    def uncovered(self) -> str | None:
        """Why this swap is not looked after at this very moment, or None. Every guardian must prove it, for the exact
        package it was given last."""
        guards, made = self.wallet.hub.guards, self.data.get("package")
        self.asked = time.time()
        if not guards or made is None:
            return "no guardian has the package"
        reasons = []
        for guard in guards:
            try:
                state, why, until = guard.observation(f"{self.id}-{self.role}", made["hash"])
            except Fail as error:  # silent, or an answer that proves nothing
                state, why = "unknown", str(error)[:200]
                until = 0.0
            if self.data.get("package") != made:
                return "guardian package changed"
            self.watched[guard.place] = {"state": state, "why": why, "at": time.time(),
                                         "hash": made["hash"], "until": until, "identity": guard.public}
            if state == "unknown" and why == "it does not have this package":
                self.lost.add(guard.place)  # it is given again at the next look
            protected = {self.terms["long"], self.terms["short"]} == set(PROTECTED)
            if state != "active" or (protected and why is not None):
                # Older guardian versions can still report "active" along with
                # an observation failure. Fail closed for DOGE/LTC.
                reasons.append(f"{guard.place}: {state}{f' ({why})' if why else ''}")
        if not reasons and not all(self._guardian_view(g)["state"] == "active" for g in guards):
            return "guardian receipt expired during verification"
        return "; ".join(reasons) or None

    def _guardian_view(self, guard) -> dict:
        record = self.watched.get(guard.place) or {}
        made = self.data.get("package") or {}
        result = {"place": guard.place, "state": "unknown", "why": None, "at": None}
        if not made or record.get("hash") != made["hash"] or record.get("identity") != guard.public:
            return result
        result.update({k: record[k] for k in ("state", "why", "at")})
        if result["state"] == "active" and time.monotonic() >= record["until"]:
            result.update(state="received", why="its last look at the chains is too old")
        return result

    def _ask_guardians(self) -> None:
        """During the swap too: the user must know when nobody looks after it any more. Aside, so that a guardian that
        hangs never delays a claim or a refund."""
        if self.data.get("package") and time.time() - self.asked > ASK_GUARDIANS and not (self.asking and self.asking.is_alive()):
            self.asking = threading.Thread(target=self.uncovered, daemon=True)
            self.asking.start()

    def _progress(self, engine) -> dict:
        out = {}
        for leg, side in engine.side.items():
            point = side.lock()
            view = {"chain": side.chain, "tip": side.tip, "lock": self.terms[leg + "Lock"], "need": min_conf(side.chain),
                    "final": final_conf(side.chain), "deposit": None, "spend": None}
            if point:
                seen = side.best["outputs"][point]["height"]
                view["deposit"] = {"txid": point[0], "vout": point[1], "confirmations": self._depth(side, seen)}
                spend = side.spend_of(point)
                if spend:
                    view["spend"] = {"txid": spend["txid"], "confirmations": self._depth(side, spend["height"]),
                                     "refund": engine._is_refund(spend)}  # pylint: disable=protected-access
            out[leg] = view
        return out

    @staticmethod
    def _depth(side, height):
        depth = side.conf(side.best, height)
        return min(depth, 99) if side.chain != "solana" else (3 if depth >= 1 else 0)

    def _swept(self) -> bool:
        """What is left on the Ethereum or Solana account of this swap goes back to the wallet."""
        done = True
        for chain in sorted({self.terms["long"], self.terms["short"]} & set(ACCOUNT_CHAINS)):
            account = self.terms["accounts"][self.role][chain]
            left = self.wallet.balance_of(chain, account)
            price = self.wallet.sweep_price() if chain == "ethereum" else None
            keep = 21_000 * price if price else 5_000
            if left <= 2 * keep:
                continue
            done = False
            sent = self.data.setdefault("swept", {})
            if time.time() - sent.get(chain, 0) > PAY_AGAIN:
                sent[chain] = time.time()
                self.save()
                self.wallet.sweep(self.id, chain, account, left - keep, price)
        return done

    def _paid_out(self) -> bool:
        """What the swap brought, or gave back, goes on to the address the user gave. If it cannot, it simply stays in the wallet."""
        back = bool(self.data.get("returning"))
        order, leg = self.data["payout"], self.legs()[0 if back else 1]
        if order.get("state") in ("sent", "failed"):
            return True
        since = order.setdefault("since", time.time())
        claim = ((self.data.get("legs") or {}).get(leg) or {}).get("spend") or {}
        try:
            order |= self.wallet.forward(self.id, self.terms[leg], self.terms[leg + "Amount"], claim.get("txid"), back)
        except Unreachable:
            raise
        except Fail as error:  # coins already used by the user, for instance
            order["problem"] = str(error)[:200]
        late = time.time() - since > PAYOUT_PATIENCE
        if late and not order.get("txid"):
            order["state"] = "failed"
        self.save()
        return late or order.get("state") in ("sent", "failed")

    def begin_payment(self, expected: dict, payer: str) -> dict:
        """Reserve one external wallet prompt before returning anything signable."""
        # Do not keep the swap lock while waiting for remote guardians. Claims
        # and refunds must be able to proceed even if a guardian stops replying.
        with self.lock:
            require(not self.data.get("outsideAttempt"), "external payment already requested")
            require(self.engine is not None and self.live.get("pay") and self.data.get("outside")
                    and not self.data.get("cancelled"), "not the moment to pay this swap")
            own, other = self.legs()
            require(not (REAL and self.terms[own] in PROTECTED), "fund the local wallet before swapping")
            needs_cover = self.role == "bob" or self.terms[own] in ACCOUNT_CHAINS or self.terms[own] in ("dogecoin", "litecoin")
            package = self.data.get("package")
        if needs_cover:
            require(package and self.uncovered() is None, "outside payment guardian unavailable")
        with self.lock:
            require(not self.data.get("outsideAttempt"), "external payment already requested")
            require(not needs_cover or package == self.data.get("package"), "outside payment guardian unavailable")
            now = time.time()
            pay = self.live.get("pay")
            require(self.engine is not None and self.data.get("phase") == "run" and self.data.get("outside")
                    and not self.data.get("cancelled") and not self.data.get("recovered")
                    and self.live.get("state") == "running" and pay and 0 <= now - self.live["at"] < 4 * TICK + 10
                    and expected.get("chain") in ("ethereum", "solana", "pearl")
                    and all(pay.get(k) == expected.get(k) for k in ("chain", "amount", "to", "data"))
                    and min(pay["before"], expected["before"]) > now, "not the moment to pay this swap")
            self.wallet.safety.require_open(self.terms[own], self.terms[other])
            result = self.outside_deposit(payer) if pay["chain"] == "solana" else {}
            require(min(pay["before"], expected["before"]) > time.time(), "not the moment to pay this swap")
            attempt = os.urandom(16).hex()
            self.save(outsideAttempt=attempt, outsideQr=False)
            return {**result, "attempt": attempt}

    def refused_payment(self, attempt: str) -> dict:
        """Only the initiating prompt can release its reservation on a definite refusal."""
        with self.lock:
            require(not self.data.get("outsideQr") and bool(attempt) and self.data.get("outsideAttempt") == attempt, "external payment already requested")
            self.save(outsideAttempt=None)
            return {}

    def outside_deposit(self, payer: str) -> dict:
        """Solana: one transaction for the wallet of the user to sign and send, with our signature already in it. It takes the
        exact amount from that wallet and makes the deposit, both or neither, within about a minute. Never made when a
        deposit would not be safe."""
        source = destination.parse("solana", payer)
        with self.lock:
            require(self.engine is not None and self.live.get("pay") and self.terms[self.legs()[0]] == "solana"
                    and time.time() - self.live["at"] < 4 * TICK + 10, "not the moment to pay this swap")
            side, signer = self.engine.side[self.legs()[0]], self.engine.signer
            price = side.cfg["fees"][0]
            blockhash = sol_leg.unb58(side.nodes[0].rpc("getLatestBlockhash", {"commitment": "confirmed"})["value"]["blockhash"])
            sig = signer.sign_account(chain="solana", lock=side.script, action="lock-from", blockhash=blockhash.hex(), price=price,
                                      preimage=b"", payer=source.hex())
            message = sol_leg.paid_by_another(side.script, source, blockhash, price)
        return {"transaction": base64.b64encode(b"\2" + bytes(64) + sig + message).decode()}

    def _deposited(self) -> bool:
        return any(leg["deposit"] for name, leg in (self.live.get("legs") or {}).items() if name == self.legs()[0])

    def cancel(self):
        with self.lock:
            require(not self.data.get("outsideQr"), "external payment already requested")
            journal = self.dir / "journal.jsonl"
            require(self.data["phase"] in ("prepare", "run") and not self.data.get("recovered") and not (journal.exists() and '"FUND"' in journal.read_text()),
                    "too late to cancel: the deposit is signed; it comes back by itself if the other party stops")
            require(not (self.data.get("shown") and self._deposited()),
                    "too late to cancel: the deposit was made; it comes back by itself if the other party stops")
            self.live.pop("pay", None)
            self.save(cancelled=True)
            return self.view()

    def _refund_monitor(self, own: str, guardians: list) -> str | None:
        if self.terms[own] not in ("litecoin", "dogecoin") or self.data["phase"] != "run":
            return None
        leg = (self.live.get("legs") or {}).get(own) or {}
        deposit = leg.get("deposit")
        made = self.data.get("package") or {}
        point = made.get("points", {}).get(own)
        if not deposit:
            if point:
                if REAL and not self.data.get("outside") and not self.data.get("recovered") and not self.data.get("outsideAttempt"):
                    return "prepared" if self._refund_current(point) else "preparing"
                return "missing"
            return "awaiting" if self.data.get("outsideAttempt") else None
        if self.live.get("error") or not 0 <= time.time() - self.live.get("at", 0) < 4 * TICK + 10:
            return "pending"
        if leg.get("spend"):
            return "spend"
        if point != [deposit["txid"], deposit.get("vout")] or not guardians:
            return "pending"
        if not all(g["state"] == "active" and not g["why"] and
                   self.data.get("given", {}).get(g["place"]) == made["hash"] for g in guardians):
            return "pending"
        return "observed"

    def view(self) -> dict:
        d = self.data
        own, other = self.legs()
        guardians = [self._guardian_view(g) for g in self.wallet.hub.guards]
        return {"id": self.id, "role": self.role, "phase": "done" if d["phase"] == "late" else d["phase"], "outside": bool(d.get("outside")),
                "paymentPending": bool(d.get("outsideAttempt")), "pay": self.live.get("pay"), "onContract": bool(d.get("onContract")), "state": self.live.get("state") or d.get("state") or "running",
                "createdAt": d["createdAt"], "endedAt": d.get("endedAt"), "cancelled": bool(d.get("cancelled")), "recovered": bool(d.get("recovered")),
                "returning": bool(d.get("returning")), "payout": d.get("payout") and {k: d["payout"].get(k) for k in ("to", "state", "txid", "amount")},
                "peer": d.get("peer"), "give": {"chain": self.terms[own], "amount": str(self.terms[own + "Amount"])},
                "get": {"chain": self.terms[other], "amount": str(self.terms[other + "Amount"] - EXTRA.get(self.terms[other], 0))},
                "own": own, "legs": self.live.get("legs") or d.get("legs") or {}, "guarded": sorted(d.get("guarded") or {}),
                "guardians": guardians, "refundMonitor": self._refund_monitor(own, guardians),
                "notes": self.live.get("notes") or [], "error": self.live.get("error"),
                "secondsPerBlock": {leg: CHAINS[self.terms[leg]]["seconds"] / SPEED if self.terms[leg] != "solana" else 1
                                    for leg in ("long", "short")}}


class Wallet:
    def __init__(self, root: Path, hub):
        self.root, self.hub, self.swaps, self.money = root, hub, {}, threading.RLock()
        self.cache, self.reserved_path = {}, root / "reserved.json"
        self.reserved = self._read(self.reserved_path, {})
        self.own = self.vault({"op": "wallet"})
        self.sent_path, self.spent = root / "sent.json", set()
        self.sent = self._read(self.sent_path, [])
        known = {one.get("order") for one in self.sent}
        for order in self.vault({"op": "orders"}):  # signed just before a power cut, and not written down here
            if order["order"] not in known:
                self.sent.insert(0, self._entry(order))
        for one in self.sent:  # a payment nobody could confirm: its coins stay aside
            self.spent |= set(one.get("points") or [])
        (root / "swaps").mkdir(mode=0o700, exist_ok=True)
        self.safety = safety.Safety(root / "safety.json")
        for one in self.vault({"op": "opened"}):
            self._restore(one)
        for folder in (root / "swaps").iterdir():
            if (folder / "swap.json").exists():
                self.swaps[folder.name] = Swap(self, folder)
        self.unusable = [n for n in self.vault({"op": "damaged"})]
        if self.unusable:
            self.safety.latch(safety.ALL, "vault", f"unreadable files in the vault: {', '.join(self.unusable)}")

    def _restore(self, one: dict) -> None:
        """A swap that the vault knows and this directory does not, or not any more: a damaged file, or a wallet brought
        back on another computer from its backup. It can still be claimed or refunded; it never deposits."""
        folder = self.root / "swaps" / one["id"]
        path = folder / "swap.json"
        try:
            kept = json.loads(path.read_text())
            if kept["terms"] == one["terms"] and kept["role"] == one["role"] and kept["phase"]:
                return
        except (OSError, ValueError, KeyError, TypeError):
            pass
        folder.mkdir(mode=0o700, exist_ok=True)
        if path.exists():
            path.replace(path.with_name(f"swap.json.damaged-{int(time.time())}"))
            self.safety.latch(safety.ALL, "swap-file", f"the file of swap {one['id'][:8]} was damaged")
        # An intact journal still knows what was deposited: it is used. Otherwise a new one says "never deposit".
        write_json(path, {"role": one["role"], "terms": one["terms"], "phase": "run", "peer": None, "plan": None, "recovered": True,
                          "shown": one["terms"]["long" if one["role"] == "alice" else "short"] in FROM_OUTSIDE,
                          "payout": self.vault({"op": "payout-of", "id": one["id"]}),
                          "back": self.vault({"op": "payout-of", "id": one["id"], "back": True}), "createdAt": one["at"]})
        opened = self.vault({"op": "open", "id": one["id"], "role": one["role"], "terms": one["terms"]})
        write_json(folder / "terms.json", one["terms"])
        write_json(folder / "runtime.json", {"role": one["role"], "fresh": False, "signer": opened["socket"],
                                             "destinations": opened["destinations"], "nodes": {}})

    @staticmethod
    def _read(path: Path, otherwise):
        """A file that helps, but that nothing depends on: damaged, it is put aside and made again."""
        try:
            return json.loads(path.read_text()) if path.exists() else otherwise
        except (OSError, ValueError):
            path.replace(path.with_name(f"{path.name}.damaged-{int(time.time())}"))
            return otherwise

    def _look(self):
        """Everything the automatic stop depends on."""
        while True:
            chains = []
            try:
                chains = list(self.hub.info()["chains"])
                self.safety.set(safety.ALL, "networks", None)
            except Fail as error:
                self.safety.set(safety.ALL, "networks", str(error))
            try:
                self.safety.look_at_disk()
                self.safety.look_at_guardians(self.hub.guards, self.hub.needed, chains)
                for chain in chains:
                    self.safety.look_at_chain(chain, self.hub.node, lambda n, c=chain: out_of_date(self, c, n))
            except Exception as error:  # pylint: disable=broad-except
                self.safety.set(safety.ALL, "watch", f"{type(error).__name__}: {error}")
            else:
                self.safety.set(safety.ALL, "watch", None)
            time.sleep(safety.EVERY)

    def vault(self, request):
        return ask(self.root / "vault" / "vault.sock", request, timeout=90)

    # --- money -------------------------------------------------------------------------------
    def balance_of(self, chain, address) -> int:
        return self.hub.node({"op": "balance", "chain": chain, "address": address})

    def coins(self, chain):
        found = self.hub.node({"op": "coins", "chain": chain, "spk": self.own["spk"][chain]})
        taken = {p for points in self.reserved.values() for p in points} | self.spent
        found["coins"] = [c for c in found["coins"] if f"{c['txid']}:{c['vout']}" not in taken]
        return found

    def deposit(self, swap: str, node) -> tuple[str, bytes]:
        """Coins are reserved on disk before they are signed: two swaps can never spend the same one."""
        terms = self.swaps[swap].terms
        leg = self.swaps[swap].legs()[0]
        with self.money:
            self.reserved.pop(swap, None)  # a first try that never reached the journal
            coins, picked, total = sorted(self.coins(node.chain)["coins"], key=lambda c: -c["value"]), [], 0
            for c in coins:
                picked.append(c)
                total += c["value"]
                if total >= terms[leg + "Amount"] + network_fee(node.chain, len(picked), 2):
                    break
            else:
                raise Fail(f"{node.chain}: not enough free coins for this deposit")
            self.reserved[swap] = [f"{c['txid']}:{c['vout']}" for c in picked]
            write_json(self.reserved_path, self.reserved)
            if node.chain == "dogecoin":
                for c in picked:
                    c["raw"] = node.rpc("getrawtransaction", c["txid"], 0)
            done = self.vault({"op": "deposit", "id": swap, "coins": picked,
                               "branch": node.next_branch() if node.chain == "zcash" else None})
        return done["txid"], bytes.fromhex(done["raw"])

    def _account_options(self, chain, address):
        node = account_node(chain, 0, self)
        if chain == "ethereum":
            return node, {"nonce": int(node.rpc("eth_getTransactionCount", "0x" + address, "pending"), 16)}
        import sol_leg  # pylint: disable=import-outside-toplevel
        found = node.rpc("getLatestBlockhash", {"commitment": "confirmed"})["value"]["blockhash"]
        return node, {"blockhash": sol_leg.unb58(found).hex()}

    def pay_gas(self, swap, chain):
        with self.money:
            self.vault({"op": "open", "id": swap, "role": self.swaps[swap].role, "terms": self.swaps[swap].terms})
            node, options = self._account_options(chain, self.own["accounts"][chain])
            node.send(bytes.fromhex(self.vault({"op": "gas", "id": swap, "chain": chain,
                                                      "outside": bool(self.swaps[swap].data.get("outside")), **options})["raw"]))

    def sweep_price(self) -> int:
        """Twice the price of the moment, paid in full: nothing stays behind on the account of the swap. With the dearest
        price allowed instead, the unused part (up to 0.0063 ETH for each swap) would never come back."""
        return min(GAS_PRICE, max(2 * 10**9, 2 * self.hub.node({"op": "fee-now", "chain": "ethereum", "node": 0})))

    def sweep(self, swap, chain, account, value, price=None):
        node, options = self._account_options(chain, account)
        options |= {"price": price} if price else {}
        node.send(bytes.fromhex(self.vault({"op": "sweep", "id": swap, "chain": chain, "value": str(value),
                                            **options})["raw"]))

    def unused(self, chain: str, to: bytes) -> bool:
        return chain in ACCOUNT_CHAINS and self.balance_of(chain, to.hex()) == 0 and (chain == "solana" or int(
            account_node(chain, 0, self).rpc("eth_getTransactionCount", "0x" + to.hex(), "latest"), 16) == 0)

    def doubt(self, chain: str, text: str, unused: bool | None = None) -> bool:
        """Nothing in a Solana address, or an Ethereum one without capitals, reveals a typing error: say it is unused."""
        to = destination.parse(chain, text)
        return (self.unused(chain, to) if unused is None else unused) and (
            chain == "solana" or text.strip() != destination.show(chain, to.hex()))

    def prepare(self, r: dict) -> tuple[dict, dict]:
        """What one payment to another person will be. Nothing is signed. amount: atomic units, or "all"."""
        chain, everything = r["chain"], r["amount"] == "all"
        to, amount = destination.parse(chain, r["to"]), 0 if everything else int(r["amount"])
        require(everything or amount > 0, "nothing to send")
        if chain in ACCOUNT_CHAINS:
            account = self.own["accounts"][chain]
            require(to.hex() != account, "this is the address of this wallet")
            free, extra = self.balance_of(chain, account), {}
            node, options = self._account_options(chain, account)
            unused = self.unused(chain, to)
            if chain == "ethereum":  # a new account, or one with a program, costs more to pay
                extra["new"] = unused or node.rpc("eth_getCode", "0x" + to.hex(), "latest") != "0x"
                fee = GAS_PRICE * (300_000 if extra["new"] else 21_000)
            else:
                fee = 5_000
                least = 890_880  # rent: Solana refuses a new account, or a remainder, below this
                left = free - fee - amount
                require(everything or left == 0 or left >= least, "solana: the remainder would be too small")
                require((free - fee if everything else amount) >= least or not unused,
                        "solana: amount too small for the network")
            amount = free - fee if everything else amount
            require(0 < amount <= free - fee, f"{chain}: not enough coins")
            return {"amount": str(amount), "fee": str(fee), "doubt": self.doubt(chain, r["to"], unused)}, {**options, **extra}
        require(to.hex() != self.own["spk"][chain], "this is the address of this wallet")
        coins, picked, total = sorted(self.coins(chain)["coins"], key=lambda c: -c["value"])[:MAX_INPUTS], [], 0
        for c in coins:
            picked.append(c)
            total += c["value"]
            if not everything and total >= amount + network_fee(chain, len(picked), 2):
                break
        fee = network_fee(chain, len(picked), 2)
        amount = total - fee if everything else amount
        require(picked and amount > 0 and total >= amount + fee, f"{chain}: not enough coins")
        require(amount >= DUST[chain], f"{chain}: amount too small for the network")
        left = total - amount - fee
        fee += left if left < DUST[chain] else 0  # too small to come back: the network takes it, and the user must see it
        return {"amount": str(amount), "fee": str(fee)}, {"coins": picked}

    def quote(self, r: dict) -> dict:
        """What the user is about to confirm, and whether it looks like something already sent."""
        seen = self.prepare(r)[0]
        same = [one for one in self.sent if (one["chain"], one["to"], one["amount"]) == (r["chain"], r["to"].strip(), seen["amount"])
                and (one["state"] == "unknown" or one["state"] == "sent" and time.time() - one["at"] < 86_400)]
        return seen | {"network": network_id(r["chain"]), "similar": same and {k: same[0][k] for k in ("at", "state")} or None}

    @staticmethod
    def _entry(order: dict) -> dict:
        return {"at": order["at"], "chain": order["chain"], "to": order["to"], "amount": order["amount"], "fee": order["fee"],
                "txid": order["txid"], "state": "unknown", "points": order["points"], "order": order["order"]}

    @staticmethod
    def _public(one: dict) -> dict:
        return {k: v for k, v in one.items() if k != "points"}

    def send(self, r: dict) -> dict:
        """The amount and the fee are the ones the user has seen. The order number was made by the page when the user
        confirmed: asked again with it, whatever happened in between, nothing new is signed."""
        with self.money:
            known = self.vault({"op": "order-of", "order": r["order"]})
            if known:
                # The vault compares every detail, and gives back the payment it has.
                known = self.vault({**{k: r[k] for k in ("order", "network", "chain", "to", "amount", "fee", "password")}, "op": "send"})
                return self._again(known)
            seen, options = self.prepare(r)
            require(int(seen["fee"]) <= int(r["fee"]), "the network fee has changed: check again")
            one = self._pay(r["chain"], r["to"], seen, options, {"op": "send", "password": r["password"], "order": r["order"],
                                                                 "network": r["network"], "fee": r["fee"]})
        require(one["state"] != "refused", "the network refused this payment: nothing left the wallet")
        return self._public(one)

    def order(self, number: str) -> dict:
        """What became of an order, for a page that did not get the answer. Never signs."""
        with self.money:
            known = self.vault({"op": "order-of", "order": number})
            return self._again(known) if known else {"state": "none"}

    def _again(self, order: dict) -> dict:
        """First the network, then the same signed payment once more if it can still be accepted. Never another one."""
        one = next((s for s in self.sent if s.get("order") == order["order"]), None)
        if one is None:
            one = self._entry(order)
            self.sent.insert(0, one)
            self.spent |= set(one["points"])
            write_json(self.sent_path, self.sent)
        if one["state"] in ("refused", "expired"):
            return self._public(one)
        chain, state = order["chain"], self._found(order)
        if state == "absent":
            # Refused now: it may have been accepted before by somebody else. Only the network knows.
            state = "sent" if self._broadcast(chain, order["raw"], order["txid"]) == "sent" else "unknown"
        if one["state"] == "sent":  # a node had it: that it cannot be found any more proves nothing
            state = "sent"
        one["state"] = state
        if state == "expired":  # it can never be accepted any more
            self.spent -= set(one["points"])
            one["points"] = []
        write_json(self.sent_path, self.sent)
        return self._public(one)

    def _found(self, order: dict) -> str:
        """sent: a node knows it. expired: both nodes say that it can no longer be accepted, then that they never saw it.
        absent: both answered, and it may still be sent. unknown: no certainty. Saying "expired" too early would make the
        user pay twice: the slightest doubt is "unknown"."""
        chain, dead, answers, age = order["chain"], [], [], time.time() - order["at"]
        for n in (0, 1):
            node = account_node(chain, n, self) if chain in ACCOUNT_CHAINS else None
            try:
                if chain == "ethereum":
                    dead.append(int(node.rpc("eth_getTransactionCount", "0x" + self.own["accounts"][chain], "latest"), 16) > order["nonce"])
                    answers.append(node.rpc("eth_getTransactionByHash", order["txid"]) is not None)
                elif chain == "solana":
                    import sol_leg  # pylint: disable=import-outside-toplevel
                    dead.append(not node.rpc("isBlockhashValid", sol_leg.b58(bytes.fromhex(order["blockhash"])), {"commitment": "processed"})["value"])
                    answers.append(node.rpc("getSignatureStatuses", [order["txid"]], {"searchTransactionHistory": True})["value"][0] is not None)
                else:
                    dead.append(False)
                    answers.append(self.hub.node({"op": "known", "chain": chain, "node": n, "txid": order["txid"]}))
            except Fail:
                continue
        if any(answers):
            return "sent"
        if len(answers) < 2:
            return "unknown"
        if not any(dead):
            return "absent"
        return "expired" if all(dead) and (chain != "solana" or age > LANDS_WITHIN) and age < KNOWN_FOR else "unknown"

    def forward(self, swap: str, chain: str, amount: int, claim: str | None, back: bool = False) -> dict:
        """The coins a swap brought, or gave back, go on to the address the user gave with the password. The vault signs this once:
        asked again, it gives the same payment, so that trying again can never pay twice."""
        with self.money:
            one = next((s for s in self.sent if s.get("swap") == swap), None)
            if one:
                done = self.vault({"op": "forward", "id": swap, "back": back})
                again = self._broadcast(chain, done["raw"], done["txid"])
                # Refused the second time: the first try has probably been accepted. Only the network knows.
                one["state"] = "sent" if again == "sent" else "unknown"
                write_json(self.sent_path, self.sent)
            else:
                to = self.vault({"op": "payout-of", "id": swap, "back": back})["to"]
                if chain in ACCOUNT_CHAINS:  # the network fee comes from the coins kept for the fees, if there are enough
                    fee = int(self.prepare({"chain": chain, "to": to, "amount": "all"})[0]["fee"])
                    amount = min(amount, self.balance_of(chain, self.own["accounts"][chain]) - fee)
                else:  # what is left of the claim, after its own fee and the fee of this payment
                    came = [c["value"] for c in self.coins(chain)["coins"] if c["txid"] == claim]
                    require(came, f"{chain}: not enough coins")
                    amount = min(amount, came[0]) - network_fee(chain, 1, 2)
                require(amount > 0, f"{chain}: amount too small for the network")
                one = self._pay(chain, to, *self.prepare({"chain": chain, "to": to, "amount": str(amount)}),
                                {"op": "forward", "id": swap, "back": back})
        return {"state": "failed" if one["state"] == "refused" else one["state"], "txid": one["txid"], "amount": one["amount"]}

    def _pay(self, chain: str, to: str, seen: dict, options: dict, order: dict) -> dict:
        """The payment is written down before it leaves."""
        if chain == "dogecoin":
            for c in options["coins"]:
                c["raw"] = self.hub.node({"op": "rpc", "chain": chain, "node": 0, "method": "getrawtransaction",
                                          "params": [c["txid"], 0]})
        if chain == "zcash":
            options["branch"] = self.hub.node({"op": "next-branch", "chain": chain, "node": 0})
        done = {"amount": seen["amount"], "points": [f"{c['txid']}:{c['vout']}" for c in options.get("coins", [])]} | self.vault(
            {**order, "chain": chain, "to": to, "amount": seen["amount"], **options})
        one = {"at": int(time.time()), "chain": chain, "to": to.strip(), "amount": done["amount"], "fee": done.get("fee", seen["fee"]),
               "txid": done["txid"], "state": "unknown", "points": done["points"]}
        if order["op"] == "send":
            one["order"] = order["order"]
        if order["op"] == "forward":
            one["swap"] = order["id"]
        self.sent.insert(0, one)
        self.spent |= set(one["points"])
        write_json(self.sent_path, self.sent)
        one["state"] = self._broadcast(chain, done["raw"], done["txid"])
        if one["state"] == "refused":
            self.spent -= set(one["points"])
            one["points"] = []
        write_json(self.sent_path, self.sent)
        return one

    def _broadcast(self, chain: str, raw: str, txid: str) -> str:
        """The same signed payment to both nodes: sending it twice cannot pay twice."""
        refused = 0
        for n in (0, 1):
            try:
                if chain in ACCOUNT_CHAINS:
                    account_node(chain, n, self).send(bytes.fromhex(raw))
                else:
                    self.hub.node({"op": "send", "chain": chain, "node": n, "raw": raw})
                return "sent"
            except Unreachable:
                continue
            except Fail as error:
                if "nonce too low" in str(error).lower():  # this payment, or another one of this account
                    try:
                        return "sent" if account_node(chain, n, self).rpc("eth_getTransactionByHash", txid) else "unknown"
                    except Fail:
                        return "unknown"
                if "already" in str(error).lower():
                    return "sent"
                refused += 1
        return "refused" if refused == 2 else "unknown"

    def balances(self) -> dict:
        out = {}
        locked = {}
        for s in self.swaps.values():
            if s.data["phase"] in ("prepare", "run") and not s.data.get("cancelled"):
                leg = s.legs()[0]
                spent = (s.live.get("legs") or {}).get(leg, {}).get("spend")
                if not spent:
                    locked[s.terms[leg]] = locked.get(s.terms[leg], 0) + s.terms[leg + "Amount"]
        for chain in self.hub.info()["chains"]:
            try:
                if chain in UTXO:
                    found = self.coins(chain)
                    free, pending = sum(c["value"] for c in found["coins"]), found["pending"]
                    raw = self.own["spk"][chain]
                else:
                    raw = self.own["accounts"][chain]
                    free, pending = self.balance_of(chain, raw), 0
                out[chain] = {"free": str(free), "pending": str(pending), "inSwaps": str(locked.get(chain, 0)),
                              "receive": destination.show(chain, raw), "ok": True}
                if REAL and chain in PROTECTED:
                    out[chain]["receiveScript"] = raw
            except Fail as error:
                out[chain] = {"ok": False, "problem": str(error)[:200], "inSwaps": str(locked.get(chain, 0))}
        return out

    def check_affordable(self, chain, amount, other, outside=False):
        """Before an offer is published or accepted: nothing is wrong, and the coins are there, fees included. outside: they
        are in another wallet, which this program cannot look into."""
        self.safety.require_open(chain, other)
        if REAL and chain in PROTECTED:
            require(not outside, "fund the local wallet before swapping")
            require_peers(self.hub)
        require(not outside or chain in FROM_OUTSIDE, f"{chain}: cannot be paid from another wallet yet")
        for c, need in ((chain, (0 if outside else amount + EXTRA.get(chain, 0)) + (GAS[chain] * 2 if chain in GAS else 0 if outside else network_fee(chain, 3, 2))),
                        (other, GAS[other] * 2 if other in GAS else 0)):
            if need:
                free = self.balance_of(c, self.own["accounts"][c]) if c in GAS else sum(
                    x["value"] for x in self.coins(c)["coins"])
                require(free >= need, f"{c}: not enough coins ({free} free, {need} needed with the network fees)")

    # --- swaps -------------------------------------------------------------------------------
    def identity(self, swap):
        return self.vault({"op": "swap-key", "id": swap})

    def locks(self, plan, long, short, heights):
        """Time-locks of a plan, wide enough for the order of the two refunds even with unlucky block times."""
        short_seconds = PLANS[plan] * 60 * SPEED
        short_blocks = math.ceil(short_seconds / CHAINS[short]["seconds"])
        long_seconds = (short_blocks * CHAINS[short]["seconds"] * SLOW_SHORT.get(short, SLOW) + 1800) / FAST * 1.1
        long_blocks = math.ceil(long_seconds / CHAINS[long]["seconds"]) + 3
        require(safe_order(long, long_blocks, short, short_blocks), "unsafe plan")
        require(short_blocks > claim_margin(short) + min_conf(short) + 4, "this plan is too short for this coin")
        return {"longStart": heights[long], "shortStart": heights[short], "longLock": heights[long] + long_blocks,
                "shortLock": heights[short] + short_blocks}

    def _expected(self, r, alice, bob):
        used = {r["long"], r["short"]} & set(ACCOUNT_CHAINS)
        terms = {"version": 1, "network": TERMS_NETWORK, "long": r["long"], "short": r["short"], "feeBps": 0,
                 "alice": alice["public"], "bob": bob["public"], "longAmount": int(r["longAmount"]) + EXTRA.get(r["long"], 0),
                 "shortAmount": int(r["shortAmount"]) + EXTRA.get(r["short"], 0)}
        if used:
            info = CONTRACTS or {c: {"network": i["network"], "address": i["contract"]}
                                 for c, i in self.hub.info()["chains"].items()}
            terms["accounts"] = {p: {c: k["accounts"][c] for c in sorted(used)} for p, k in (("alice", alice), ("bob", bob))}
            terms["contracts"] = {c: info[c] for c in sorted(used)}
        for leg in ("long", "short"):
            require(MINIMUM[r[leg]] <= int(r[leg + "Amount"]) <= MAXIMUM[r[leg]], f"{r[leg]}: amount outside the test limits")
        return terms

    def present(self, r, number: int) -> None:
        """Terms made from an old height have time-locks that are too short."""
        self.safety.require_open(r["long"], r["short"])
        for leg in ("long", "short"):
            reason = out_of_date(self, r[leg], number)
            require(reason is None, f"out of date: {reason}")

    def make_terms(self, r) -> dict:
        """The maker (Alice) writes the terms once the taker is known. Nothing is committed yet."""
        self.present(r, 0)
        terms = self._expected(r, self.identity(r["id"]), r["taker"])
        heights = {c: self.hub.node({"op": "height", "chain": c, "node": 0}) for c in (r["long"], r["short"])}
        terms |= self.locks(r["plan"], r["long"], r["short"], heights)
        terms["secretHash"] = hashlib.sha256(bytes.fromhex(self.vault({"op": "secret", "id": r["id"]}))).hexdigest()
        check_terms(terms)
        return terms

    def check_terms_of_maker(self, r) -> None:
        """The taker (Bob) recomputes everything he can: only the secret hash and the heights come from the maker."""
        terms = r["terms"]
        self.present(r, 1)
        maker = {"public": terms["alice"], "accounts": (terms.get("accounts") or {}).get("alice", {})}
        want = self._expected(r, maker, self.identity(r["id"]))
        for leg in ("long", "short"):
            now = self.hub.node({"op": "height", "chain": r[leg], "node": 1})
            slack = max(3, math.ceil(180 * SPEED / CHAINS[r[leg]]["seconds"]))  # three real minutes to answer
            require(now - slack <= terms[leg + "Start"] <= now + slack, f"{r[leg]}: the terms start at a wrong height")
        want |= self.locks(r["plan"], r["long"], r["short"], {r["long"]: terms["longStart"], r["short"]: terms["shortStart"]})
        want["secretHash"] = terms["secretHash"]
        require(terms == want, "the terms are not those of the offer")
        check_terms(terms)

    def start(self, r) -> dict:
        """The user agreed. role alice: the taker accepted the terms; role bob: the terms were just checked."""
        folder = self.root / "swaps" / r["id"]
        if r["id"] in self.swaps:
            require(self.swaps[r["id"]].terms == r["terms"], "another swap has this id")
            return self.swaps[r["id"]].view()
        if REAL and r["terms"]["long" if r["role"] == "alice" else "short"] in PROTECTED:
            require(not r.get("outside"), "fund the local wallet before swapping")
            require_peers(self.hub)
        self.vault({"op": "open", "id": r["id"], "role": r["role"], "terms": r["terms"]})
        outside = r.get("outside") is True and r["terms"]["long" if r["role"] == "alice" else "short"] in FROM_OUTSIDE
        folder.mkdir(mode=0o700, exist_ok=True)
        write_json(folder / "swap.json", {"role": r["role"], "terms": r["terms"], "phase": "prepare", "peer": r.get("peer"),
                                          "plan": r.get("plan"), "outside": outside, "payout": self.vault({"op": "payout-of", "id": r["id"]}),
                                          "back": self.vault({"op": "payout-of", "id": r["id"], "back": True}), "createdAt": int(time.time())})
        self.swaps[r["id"]] = Swap(self, folder)
        return self.swaps[r["id"]].view()

    def _loop(self, swap: Swap):
        """One thread per swap: a slow chain never holds the others back."""
        while swap.data["phase"] != "done":
            try:
                swap.step()
                swap.live.pop("error", None)
            except Fail as error:
                swap.live["error"] = str(error)[:300]
            except Exception as error:  # pylint: disable=broad-except
                swap.live["error"] = f"{type(error).__name__}: {error}"[:300]
                print(swap.id, swap.live["error"], flush=True)
            time.sleep(TICK)

    def run(self):
        threading.Thread(target=self._look, daemon=True).start()
        running = {}
        while True:
            for swap in list(self.swaps.values()):
                if swap.id not in running and swap.data["phase"] != "done":
                    running[swap.id] = threading.Thread(target=self._loop, args=(swap,), daemon=True)
                    running[swap.id].start()
            time.sleep(0.5)

    def fees(self, chain) -> dict:
        """What the network takes for one deposit and one claim or refund, first try. GPUbnb takes nothing."""
        first = CHAINS[chain]["fees"][0]
        if chain == "ethereum":
            return {"deposit": str(48_028 * first), "spend": str(48_028 * first)}
        if chain == "solana":
            return {"deposit": str(5_000 + 2_011_440), "spend": "5000"}
        return {"deposit": str(network_fee(chain, 1, 2)), "spend": str(first)} | ({"extra": str(EXTRA[chain])} if chain in EXTRA else {})

    def answer(self, r):
        op = r["op"]
        if op == "balances":
            return self.balances()
        if op == "info":
            return self.hub.info()
        if op == "quote":
            return self.quote(r)
        if op == "send":
            return self.send(r)
        if op == "order":
            return self.order(r["order"])
        if op == "check-address":
            return {"doubt": self.doubt(r["chain"], r["to"])}
        if op == "payout":  # given before the swap; without an address, the coins stay in this wallet
            return self.vault({"op": "payout", "password": r["password"], "id": r["id"], "chain": r["chain"], "to": r["to"], "back": bool(r.get("back"))}
                              if r.get("to") else {"op": "no-payout", "id": r["id"]})
        if op == "sent":
            return [{k: v for k, v in one.items() if k != "points"} for one in self.sent[:50]]
        if op == "limits":
            return {c: {"min": str(MINIMUM[c]), "max": str(MAXIMUM[c]), "decimals": DECIMALS.get(c, 8), "fees": self.fees(c)}
                    for c in MINIMUM}
        if op == "affordable":
            require(MINIMUM[r["give"]] <= int(r["amount"]) <= MAXIMUM[r["give"]], f"{r['give']}: amount outside the test limits")
            require(MINIMUM[r["get"]] <= int(r["getAmount"]) <= MAXIMUM[r["get"]], f"{r['get']}: amount outside the test limits")
            return self.check_affordable(r["give"], int(r["amount"]), r["get"], r.get("outside") is True)
        if op == "identity":
            return self.identity(r["id"])
        if op == "make-terms":
            return self.make_terms(r)
        if op == "check-terms":
            return self.check_terms_of_maker(r)
        if op == "start":
            return self.start(r)
        if op == "begin-payment":
            return self.swaps[r["id"]].begin_payment(r["expected"], r["payer"])
        if op == "refused-payment":
            return self.swaps[r["id"]].refused_payment(r["attempt"])
        if op == "swaps":
            return sorted((s.view() for s in self.swaps.values()), key=lambda s: -s["createdAt"])
        if op == "cancel":
            return self.swaps[r["id"]].cancel()
        if op == "safety":
            return self.safety.view(self.hub.info()["chains"])
        if op in ("pause", "resume"):
            key = safety.ALL if r.get("a") is None else r["a"] if r.get("b") is None else safety.pair(r["a"], r["b"])
            require(key == safety.ALL or set(key.split("+")) <= set(CHAINS), "unknown pair")
            if op == "resume":  # never by accident, nor by a page that was tricked: with the password
                self.vault({"op": "unlock", "password": r["password"]})
            getattr(self.safety, op)(key)
            return self.safety.view(self.hub.info()["chains"])
        if op == "faucet":
            require(TERMS_NETWORK == "regtest", "no faucet on public networks")
            to = self.own["spk"].get(r["chain"]) or self.own["accounts"][r["chain"]]
            return self.hub.node({"op": "faucet", "chain": r["chain"], "to": to})
        if op == "guard-state":
            return self.hub.guards[0].ask({"op": "guard-state", "id": f"{r['id']}-{self.swaps[r['id']].role}"})
        raise Fail("unknown operation")


def retry_signed_refunds(root: Path, hub, stop: threading.Event):
    """Read-only recovery while the vault is locked. No vault call and no payment API."""
    for folder in (root / "swaps").glob("*"):
        if stop.is_set():
            return
        if not re.fullmatch(r"[a-f0-9]{32}", folder.name) or folder.is_symlink():
            continue
        try:
            swap = Swap(None, folder)
            data = swap.data
            pending = data.get("refundDelivery")
            if (not pending or data["phase"] != "run" or pending["profile"] != PROFILE
                    or (data.get("outside") and not data.get("outsideQr"))):
                continue
            made = data["package"]
            own = swap.legs()[0]
            package = swap._package(made)
            if (not package or package["party"] != swap.role or package["terms"] != swap.terms
                    or swap.terms[own] not in ("dogecoin", "litecoin") or own not in package["points"]
                    or pending["hash"] != made["hash"] or pending["number"] != made["number"]):
                continue
            name = f"{swap.id}-{swap.role}"
            Keeper.admit(name, folder, {"package": package, "proof": pending["proof"], "number": made["number"]})
            for guard in hub.guards:
                if stop.is_set():
                    return
                if not guard.public or pending["targets"].get(guard.place) != guard.public:
                    continue
                try:
                    state, _ = guard.state(name, made["hash"])
                    if state == "unknown" and not stop.is_set():
                        guard.give(name, package, made["number"], pending["proof"])
                except Fail:
                    continue  # another guardian may still be reachable
        except (Fail, OSError, ValueError, TypeError, KeyError, AttributeError):
            continue  # one damaged swap must not stop recovery for the others


def recover_while_locked(root, hub, stop):
    while not stop.is_set():
        retry_signed_refunds(root, hub, stop)
        stop.wait(30)


def main():
    os.umask(0o077)
    root = Path(sys.argv[1])
    held = alone(root / "wallet.lock")  # noqa: F841
    leave_with_parent()
    hub = hublink.Hub(Path(sys.argv[2]))
    stop = threading.Event()
    recovery = threading.Thread(target=recover_while_locked, args=(root, hub, stop), daemon=True)
    recovery.start()
    while True:  # both programs start together
        try:
            ask(root / "vault" / "vault.sock", {"op": "wallet"})
            break
        except Fail:  # not started, or still locked
            time.sleep(0.3)
    stop.set()
    wallet = Wallet(root, hub)
    threading.Thread(target=wallet.run, daemon=True).start()
    print("ready", flush=True)
    serve(root / "wallet.sock", wallet.answer)


if __name__ == "__main__":
    main()
