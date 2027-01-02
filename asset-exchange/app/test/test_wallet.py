#!/usr/bin/env python3
"""The order "guardian first, deposit second", without any node. python3 test/test_wallet.py"""
import hashlib
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Fake
from unittest import mock

os.environ.setdefault("LAB_SOLANA_SECONDS", "20")
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [APP, os.path.join(APP, "agent")]
import destination  # noqa: E402
import vault  # noqa: E402
import wallet as module  # noqa: E402
import watching  # noqa: E402
from common import Unreachable  # noqa: E402
from swap_engine import Engine, Side  # noqa: E402

LOCK = ("aa" * 32, 0)


ID = "ab" * 16


class Guardian:
    """The guardian's side of watching.py, on a real directory, without any chain. `time` moves its clock."""

    def __init__(self, root, name):
        self.root, self.place, self.down, self.packages, self.late = Path(root) / name, name, False, [], 0
        self.root.mkdir()
        self.start()

    def start(self):
        self.keeper = watching.Keeper(self.root)

    def look(self, problem=None):
        for folder in self.root.glob("*-*"):
            self.keeper.looked(folder.name, json.loads((folder / "package.json").read_text()), problem)

    def ask(self, r):
        if self.down:
            raise Unreachable("off")
        folder = self.root / r["id"]
        if r["op"] == "guard":
            self.keeper.admit(r["id"], folder, r)
            folder.mkdir(exist_ok=True)
            module.write_json(folder / "package.json", r["package"])
            self.keeper.admitted(folder, r["number"])
            self.packages.append(r["package"])
        with mock.patch.object(watching.time, "monotonic", lambda now=time.monotonic(): now + self.late):
            return {"receipt": self.keeper.receipt(r["id"], folder, r["nonce"])}


def side(account, lock=None):
    return Fake(chain="x", is_account=account, nodes=[None], lock=lambda: lock, safe_lock=lambda: lock)


class GuardianFirst(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.keys = {p: vault.CoinKey(n) for n, p in enumerate(("alice", "bob"), 5)}

    def swap(self, role, long, short, lock=None, guardians=1):
        s = module.Swap.__new__(module.Swap)
        self.places = [Guardian(self.root, f"g{n}") for n in range(guardians)]
        guards = [watching.Guard(g.ask, g.keeper.public, g.place) for g in self.places]

        def sign(r):
            self.assertEqual((r["op"], r["id"]), ("guard-proof", ID))
            return self.keys[role].sign(watching.proof_digest(f"{ID}-{role}", r["number"], r["package"]))[:-1].hex()
        s.id, s.wallet, s.dir, s.watched, s.asked = ID, Fake(hub=Fake(guards=guards), vault=sign), self.root / "swap", {}, 0
        s.lost, s.slow, s.asking = set(), {}, None
        s.dir.mkdir()
        s.data = {"role": role, "terms": {"long": long, "short": short, **{p: k.public.hex() for p, k in self.keys.items()}}}
        s.save = lambda **more: s.data.update(more)
        e = module.GuardedEngine.__new__(module.GuardedEngine)
        e.role, e.notes, e.signer, e.dest, e.terms, e.cover = role, [], None, {}, s.data["terms"], s.uncovered
        e.journal = Fake(last=lambda _kind: None)
        accounts = module.ACCOUNT_CHAINS
        e.side = {"long": side(long in accounts, lock), "short": side(short in accounts)}
        return s, e

    def hand(self, s, e, look=True):
        with mock.patch.object(module, "prepare", lambda terms, party, signer, nodes, points, dest:
                               {"party": party, "terms": terms, "points": {k: list(v) for k, v in points.items()}}):
            s._give_to_guardian(e)
        if look:
            for g in self.places:
                g.look()

    def may(self, e):
        e.notes = []
        own, other = ("long", "short") if e.role == "alice" else ("short", "long")
        e.wallet = Fake(safety=Fake(require_open=lambda *_: None))
        with mock.patch.object(Engine, "_may_expose", lambda *_: True):
            return e._may_expose(e.side[own], e.side[other])

    def test_alice_on_ethereum_or_solana_deposits_only_after_the_guardian_has_her_package(self):
        for chain in ("ethereum", "solana"):
            with self.subTest(chain), tempfile.TemporaryDirectory() as directory:
                self.root = Path(directory)
                s, e = self.swap("alice", chain, "litecoin")
                self.assertFalse(self.may(e))
                self.places[0].down = True
                self.hand(s, e)
                self.assertFalse(self.may(e), "the guardian did not answer")
                self.places[0].down = False
                self.hand(s, e, look=False)
                self.assertFalse(self.may(e), "received is not looked after")
                self.assertEqual(s.watched["g0"]["state"], "received")
                self.places[0].look()
                self.assertTrue(self.may(e))
                self.assertEqual(s.watched["g0"]["state"], "active")
                self.hand(s, e)
                self.assertEqual(len(self.places[0].packages), 1, "the same package is not sent twice")

    def test_the_package_is_completed_once_the_deposit_is_seen(self):
        s, e = self.swap("alice", "ethereum", "litecoin")
        self.hand(s, e)
        e.side["long"] = side(True, LOCK)
        self.hand(s, e, look=False)
        self.assertEqual(s.uncovered(), "g0: received", "it looked after the first package, not after this one yet")
        self.hand(s, e)
        self.assertEqual([p["points"] for p in self.places[0].packages], [{}, {"long": list(LOCK)}])

    def test_bob_deposits_only_after_the_guardian_covers_the_lock_of_alice(self):
        s, e = self.swap("bob", "ethereum", "litecoin", LOCK)
        self.assertFalse(self.may(e))
        self.hand(s, e)
        self.assertTrue(self.may(e))
        e.side["long"] = side(True, ("bb" * 32, 0))
        self.assertFalse(self.may(e), "another lock than the one covered")

    def test_a_guardian_that_stops_blocks_the_deposit_until_it_really_looks_again(self):
        s, e = self.swap("bob", "bitcoin", "litecoin", LOCK)
        self.hand(s, e)
        g = self.places[0]
        g.down = True
        self.assertFalse(self.may(e), "stopped after it took the package")
        self.assertEqual(s.watched["g0"]["state"], "unknown")
        g.down = False
        g.start()  # same directory, new process: it has the package, but has not looked yet
        self.assertFalse(self.may(e))
        self.assertEqual(s.watched["g0"]["state"], "received")
        g.look("bitcoin: no server answers")
        self.assertFalse(self.may(e))
        self.assertIn("no server answers", e.notes[0])
        g.look()
        self.assertTrue(self.may(e))
        g.look("bitcoin: no server answers")  # one failed look: the last good one is still recent
        self.assertTrue(self.may(e))
        g.late = watching.FRESH + 1
        said = g.ask({"op": "guard-state", "id": f"{ID}-bob", "nonce": "11" * 16})["receipt"]["body"]
        self.assertEqual((said["status"], said["age"] > watching.FRESH), ("received", True), "the guardian does not claim it either")
        self.assertFalse(self.may(e), "the last good look is too old")

    def test_first_external_payer_preflights_guardian_before_qr(self):
        s, e = self.swap("alice", "dogecoin", "litecoin")
        s.data.update(outside=True, phase="run")
        s.live = {}
        self.hand(s, e, look=False)
        self.assertEqual(s.data["package"]["points"], {})
        self.assertIsNotNone(s.uncovered())
        self.places[0].look()
        self.assertIsNone(s.uncovered())
        self.assertIsNone(s._refund_monitor("long", []))

    def test_doge_ltc_refuses_active_receipt_with_problem_from_older_guardian(self):
        s, e = self.swap("bob", "dogecoin", "litecoin", LOCK)
        self.hand(s, e)
        self.assertIsNone(s.uncovered())
        guard = s.wallet.hub.guards[0]
        with mock.patch.object(guard, "observation",
                               return_value=("active", "observer unavailable", time.monotonic() + 30)):
            reason = s.uncovered()
            self.assertIsNotNone(reason)
            self.assertIn("observer unavailable", reason)

    def test_external_payment_handoff_requires_fresh_receipt_for_exact_output(self):
        s, e = self.swap("bob", "dogecoin", "litecoin", LOCK)
        s.data.update(phase="run", outsideAttempt="reserved", createdAt=1)
        s.terms.update(longAmount=100000000, shortAmount=200000000)
        s.live = {"legs": {}, "at": time.time()}
        self.hand(s, e)
        self.assertIsNone(s.uncovered())
        self.assertEqual(s.view()["refundMonitor"], "awaiting")
        # Browser closed after payment. The wallet sees the deposit. The old
        # active receipt only covers the other party's lock.
        own = ("cc" * 32, 1)
        s.live["legs"]["short"] = {"deposit": {"txid": own[0], "vout": 1}}
        self.assertEqual(s.view()["refundMonitor"], "pending")
        e.side["short"] = side(False, own)
        self.hand(s, e, look=False)
        self.assertEqual(s.view()["guardians"][0]["state"], "unknown")
        self.assertIsNotNone(s.uncovered())
        self.places[0].look()
        self.assertIsNone(s.uncovered())
        self.assertEqual(s.view()["refundMonitor"], "observed")
        with mock.patch.object(module.time, "monotonic", return_value=time.monotonic() + watching.FRESH + 1):
            self.assertEqual(s.view()["refundMonitor"], "pending")
        s.live["legs"]["short"]["deposit"]["vout"] = 2
        self.assertEqual(s.view()["refundMonitor"], "pending")
        s.live["legs"].clear()
        self.assertEqual(s.view()["refundMonitor"], "missing")
        self.places[0].start()
        self.assertIsNotNone(s.uncovered())
        self.assertEqual(s.view()["guardians"][0]["state"], "received")

    def test_a_guardian_that_hangs_does_not_delay_the_swap(self):
        s, e = self.swap("bob", "bitcoin", "litecoin", LOCK)
        self.hand(s, e)
        free, guard = threading.Event(), s.wallet.hub.guards[0]
        self.addCleanup(free.set)
        asked = threading.Event()
        guard.ask = lambda _r: asked.set() or free.wait(60)
        began = time.monotonic()
        for _ in range(3):
            s._ask_guardians()
        self.assertLess(time.monotonic() - began, 15, "it waited for the answer")
        self.assertTrue(asked.wait(30))
        self.assertTrue(s.asking.is_alive())
        e.side["long"] = side(False, ("bb" * 32, 0))  # something new to give, to a guardian that never answers
        clock = [1.0]

        def hangs(_r):
            clock[0] += 10
            raise Unreachable("timed out")
        guard.ask = hangs
        with mock.patch.object(module.time, "monotonic", lambda: clock[0]):
            for _ in range(5):
                self.hand(s, e, look=False)
        self.assertEqual(clock[0], 11, "asked once a minute, not at every look")

    def test_a_guardian_that_lost_the_package_is_given_it_again(self):
        s, e = self.swap("bob", "bitcoin", "litecoin", LOCK)
        self.hand(s, e)
        shutil.rmtree(self.places[0].root / f"{ID}-bob")
        self.assertFalse(self.may(e))
        self.assertEqual(s.watched["g0"]["state"], "unknown")
        self.hand(s, e)
        self.assertTrue(self.may(e))

    def test_an_old_false_or_foreign_receipt_proves_nothing(self):
        s, e = self.swap("bob", "bitcoin", "litecoin", LOCK)
        self.hand(s, e)
        guard, honest = s.wallet.hub.guards[0], self.places[0].ask
        self.assertTrue(self.may(e))
        old = honest({"op": "guard-state", "id": f"{ID}-bob", "nonce": "11" * 16})
        other = Guardian(self.root, "stranger")
        # The very same package under the name of another swap, looked after too.
        shutil.copytree(self.places[0].root / f"{ID}-bob", self.places[0].root / f"{'cd' * 16}-bob")
        self.places[0].look()

        def change(**more):
            def ask(r):
                out = honest(r)
                out["receipt"]["body"].update(more)
                return out
            return ask

        def stranger(r):
            shutil.copytree(self.places[0].root / f"{ID}-bob", other.root / f"{ID}-bob", dirs_exist_ok=True)
            other.look()
            return other.ask(r)
        for name, ask in {"replayed": lambda _r: old, "another swap": lambda r: honest(r | {"id": f"{'cd' * 16}-bob"}),
                          "age": change(age=0), "status": change(status="active"), "stranger": stranger,
                          "empty": lambda _r: {"receipt": None}, "earlier version": lambda _r: {"points": {}}, "nonsense": lambda _r: True,
                          "plain": lambda _r: {"receipt": {"body": {"status": "active"}, "sig": ""}}}.items():
            if name in ("age", "status"):
                self.places[0].late = 1
                self.places[0].start()
            guard.ask = ask
            self.assertFalse(self.may(e), name)
        self.places[0].late = 0
        self.places[0].look()
        guard.ask = honest
        self.assertTrue(self.may(e))
        guard.public = None  # a link code of an earlier version
        self.assertFalse(self.may(e))
        self.assertIn("new link code", e.notes[0])

    def test_every_guardian_must_look_and_one_that_returns_is_enough_to_go_on(self):
        s, e = self.swap("bob", "bitcoin", "litecoin", LOCK, guardians=2)
        self.places[1].down = True
        self.hand(s, e)
        self.assertFalse(self.may(e), "one of two")
        self.places[1].down = False
        self.hand(s, e)
        self.assertEqual([len(g.packages) for g in self.places], [1, 1])
        self.assertTrue(self.may(e))
        self.places[0].down = True
        self.assertFalse(self.may(e))
        self.assertEqual([s.watched[g]["state"] for g in ("g0", "g1")], ["unknown", "active"])

    def test_nobody_else_can_replace_the_package(self):
        """The other party knows the number and the terms of the swap, and the way to the guardian."""
        s, e = self.swap("bob", "bitcoin", "litecoin", LOCK)
        self.hand(s, e)
        g, good = self.places[0], self.places[0].packages[0]
        empty, name = good | {"points": {}}, f"{ID}-bob"

        def give(package, number, key, name=name):
            proof = self.keys[key].sign(watching.proof_digest(name, number, watching.digest(package)))[:-1].hex()
            return g.ask({"op": "guard", "id": name, "package": package, "number": number, "proof": proof, "nonce": "11" * 16})
        for bad in (lambda: give(empty, 9, "alice"), lambda: give(good, 0, "bob"), lambda: give(empty, 1, "bob", f"{ID}-alice"),
                    lambda: g.ask({"op": "guard", "id": name, "package": empty, "number": 9, "nonce": "11" * 16}),
                    lambda: g.ask({"op": "guard", "id": name, "package": empty, "number": 9, "proof": "00", "nonce": "11" * 16})):
            with self.assertRaises(module.Fail):
                bad()
        e.side["long"] = side(False, ("bb" * 32, 0))
        self.hand(s, e)
        with self.assertRaisesRegex(module.Fail, "older"):  # its own first package, sent again by somebody who saw it
            give(good, 1, "bob")
        self.assertTrue(self.may(e))

    def test_refunds_and_claims_never_ask_the_guardian(self):
        """The whole engine with real terms: the guardian is gone, the time-lock has passed."""
        for role, own, branch in (("bob", "short", "refund"), ("alice", "long", "refund"), ("bob", "long", "claim")):
            sides = {"long": real_side(), "short": real_side()}
            if branch == "claim":
                sides["short"].views[0]["spends"][LOCK] = {"txid": "cc" * 32, "height": 95, "pushes": [b"s" * 32]}
            e = module.GuardedEngine.__new__(module.GuardedEngine)
            e.role, e.own, e.other = role, *(("long", "short") if role == "alice" else ("short", "long"))
            e.secret, e.side, e.wallet, e.notes, e.sent = b"s" * 32, sides, None, [], []
            e.terms = {"longLock": 90 if role == "alice" else 500, "shortLock": 80, "secretHash": hashlib.sha256(b"s" * 32).hexdigest()}
            e.journal = Fake(last=lambda kind: {"raw": ""} if kind == "FUND" else None)
            e.cover = lambda: self.fail("the guardian was asked")
            e._look = lambda: None
            e._spend = lambda leg, _point, how, *_, sent=e.sent: sent.append((leg, how))
            e.state = lambda: None
            e.tick()
            self.assertIn((own, branch), e.sent, role)


class Net:
    """Two nodes of one network. `drop`: the payment arrives, the answer does not."""

    def __init__(self, chain="litecoin"):
        self.chain, self.pool, self.off, self.drop, self.refuse, self.sent = chain, set(), set(), False, False, []
        self.nonce, self.valid, self.coins = 0, True, [{"txid": f"{n:064x}", "vout": 0, "value": 5 * 10**8} for n in (1, 2, 3)]
        self.guards = []

    def node(self, r):
        op, n = r["op"], r.get("node", 0)
        if n in self.off and op != "coins":
            raise Unreachable("off")
        raw = r.get("raw") or (r["params"][0] if r.get("method") in ("eth_sendRawTransaction", "sendTransaction") else None)
        if raw is not None:
            self.sent.append(raw)
            if self.refuse:
                raise module.Fail("bad-txns")
            self.pool.add(self.name(raw))
            if self.drop:
                raise Unreachable("cut")
            return self.name(raw)
        if op == "coins":
            return {"coins": [dict(c) for c in self.coins], "pending": 0, "height": 9}
        if op == "known":
            return r["txid"] in self.pool
        if op == "balance":
            return 10**19
        return {"eth_getTransactionCount": lambda: hex(self.nonce), "eth_getCode": lambda: "0x",
                "eth_getTransactionByHash": lambda: {} if r["params"][0] in self.pool else None,
                "getLatestBlockhash": lambda: {"value": {"blockhash": "1" * 31 + "2"}},
                "isBlockhashValid": lambda: {"value": self.valid},
                "getSignatureStatuses": lambda: {"value": [{} if r["params"][0][0] in self.pool else None]}}[r["method"]]()

    def name(self, raw):
        if self.chain == "ethereum":
            import eth_leg
            return "0x" + eth_leg.keccak(bytes.fromhex(raw[2:])).hex()
        if self.chain == "solana":
            import base64
            import sol_leg
            return sol_leg.b58(base64.b64decode(raw)[1:65])
        return self.txid


class PaidFromOutside(unittest.TestCase):
    """The user pays the contract from another wallet: this program only shows the address, watches, and gives back."""
    ONE, TWO = ("aa" * 32, 0), ("bb" * 32, 1)

    def engine(self, outputs=(), tip=50, lock=100, spends=(), agreed=True):
        e = module.GuardedEngine.__new__(module.GuardedEngine)
        e.role, e.own, e.other, e.notes, e.outside, e.payable, e.signer = "alice", "long", "short", [], True, False, None
        view = {"tip": tip, "outputs": {p: {"value": v, "height": 9} for p, v in outputs}, "spends": dict(spends)}
        e.sent, records = [], []
        e.journal = Fake(append=lambda kind, **_: records.append(kind), last=lambda kind: {} if kind in records else None, records=records)

        def spend(script, point, value, dest, signer, *, branch, fee, locktime):
            e.sent.append((point, value, dest, branch, locktime))
            return b"raw"
        own = Side.__new__(Side)
        own.__dict__ |= {"chain": "litecoin", "cfg": module.CHAINS["litecoin"], "amount": 10**8, "script": b"s", "agreed": agreed, "tip": tip, "best": view,
                         "views": [view, view], "live": [Fake(spend=spend)], "is_account": False, "send": lambda raw: "ok"}
        e.side, e.terms, e.dest = {"long": own}, {"longLock": lock}, {"long": b"home"}
        return e

    def test_nothing_is_signed_and_the_address_disappears_once_anything_arrived(self):
        e = self.engine()
        e._fund()
        self.assertTrue(e.payable)
        self.assertEqual(e.journal.records, ["SHOWN"], "no deposit is invented")
        for value in (10**8, 1):
            e = self.engine([(self.ONE, value)])
            e._fund()
            self.assertFalse(e.payable)

    def test_what_is_left_on_the_contract_comes_back_after_the_time_lock_only(self):
        paid = [(self.ONE, 10**8), (self.TWO, 3 * 10**8)]  # too late, and another amount
        early = self.engine(paid, tip=99)
        self.assertFalse(early.give_back())
        self.assertEqual(early.sent, [])
        e = self.engine(paid, tip=100)
        self.assertFalse(e.give_back())
        self.assertEqual(e.sent, [(self.ONE, 10**8, b"home", "refund", 100), (self.TWO, 3 * 10**8, b"home", "refund", 100)])
        doubt = self.engine(paid, tip=100, agreed=False)
        self.assertFalse(doubt.give_back())
        self.assertEqual(doubt.sent, [], "a server alone is not believed about the value of a coin")
        gone = self.engine(paid, tip=100, spends=[(p, {"txid": "x", "height": 100, "pushes": []}) for p in (self.ONE, self.TWO)])
        self.assertTrue(gone.give_back())
        self.assertTrue(self.engine([], tip=100).give_back())

    def test_once_the_address_was_shown_the_swap_is_neither_forgotten_nor_called_free_of_deposit(self):
        e = self.engine(tip=50)
        e.recovered, e.side["short"], e.terms["shortLock"] = False, Fake(tip=60), 80
        with mock.patch.object(Engine, "state", lambda _: {"state": "unexposed"}):
            self.assertEqual(e.state()["state"], "unexposed")
            e.journal.append("SHOWN")
            self.assertEqual(e.state()["state"], "running")
            e.side["long"].tip, e.side["short"].tip = 100, 80
            self.assertEqual(e.state()["state"], "unexposed")

    def test_after_the_end_it_is_still_looked_at_for_days(self):
        s = module.Swap.__new__(module.Swap)
        s.lock, s.id, looks, clear = threading.RLock(), ID, [], [False, True, True]
        s.data = {"role": "bob", "phase": "done", "shown": True, "endedAt": time.time(), "terms": {"long": "litecoin", "short": "dogecoin"}}
        s.save = lambda **more: s.data.update(more)
        s._engine = lambda: Fake(_look=lambda: None, give_back=lambda: clear.pop(0), close=lambda: looks.append(1))
        asked = []
        s.wallet = Fake(hub=Fake(node=asked.append))
        s.step()
        self.assertEqual((s.data["phase"], s.data["onContract"], len(looks)), ("late", True, 1))
        s.step()
        self.assertEqual(len(looks), 1, "not at every look")
        s.data["lookedLate"] = 0
        s.step()
        self.assertEqual((s.data["phase"], s.data["onContract"]), ("late", False))
        s.data |= {"lookedLate": 0, "endedAt": time.time() - (module.LATE_DAYS + 1) * 86_400}
        s.step()
        self.assertEqual((s.data["phase"], s.data["shown"]), ("done", False))
        s.step()
        self.assertEqual(s.data["phase"], "done")
        self.assertEqual([r["chain"] for r in asked], ["dogecoin"], "only while something is left on the contract")

    def test_only_coins_with_an_ordinary_address_can_be_paid_from_outside(self):
        w = module.Wallet.__new__(module.Wallet)
        w.safety, w.coins = Fake(require_open=lambda *_: None), lambda _: {"coins": []}
        w.own, w.balance_of = {"accounts": {"ethereum": "22" * 20, "solana": "33" * 32}}, lambda *_: 2 * module.GAS["ethereum"]
        w.check_affordable("litecoin", 10**8, "dogecoin", True)
        w.check_affordable("ethereum", 10**18, "dogecoin", True)  # only the fees must be here
        for chain, outside in (("litecoin", False), ("ethereum", False), ("solana", False)):
            with self.subTest(chain), self.assertRaises(module.Fail):
                w.check_affordable(chain, 10**18, "dogecoin", outside)

    def test_only_the_private_lab_is_asked_to_keep_making_blocks(self):
        swap, asked = module.Swap.__new__(module.Swap), []
        swap.wallet = Fake(hub=Fake(node=asked.append))
        with mock.patch.object(module, "PROFILE", "public-test"):
            swap._blocks_wanted(["litecoin"])
        self.assertEqual(asked, [])
        with mock.patch.object(module, "PROFILE", "lab"):
            swap._blocks_wanted(["litecoin", "dogecoin"])
        self.assertEqual([(r["op"], r["chain"]) for r in asked], [("waiting", "litecoin"), ("waiting", "dogecoin")])

    def test_the_solana_deposit_is_paid_by_another_wallet_and_signed_only_for_this_swap(self):
        import sol_leg
        import signer_service
        with tempfile.TemporaryDirectory() as directory:
            ours, payer = (signer_service.SolanaKey(Path(directory) / n, create=True) for n in "ab")
            lock = {"chain": "solana", "network": "n", "contract": "04" * 32, "hash": "01" * 32, "claimer": "02" * 32, "refunder": ours.public.hex(), "lock": 77, "amount": 5}
            rule = {"network": "n", "contract": "04" * 32, "maxLock": 5, "maxFee": 9}
            ask = {"chain": "solana", "lock": "", "action": "lock-from", "price": 7, "preimage": "", "blockhash": "06" * 32, "payer": payer.public.hex()}
            with mock.patch.object(signer_service, "parse", lambda _: lock), mock.patch.object(sol_leg, "parse", lambda _: lock):
                sign = lambda **more: signer_service.sign_account(ask | more, vault.CoinKey(5), ours, rule)  # noqa: E731
                self.assertEqual(len(bytes.fromhex(sign()["sig"])), 64)
                self.assertIn("refused", sign(price=10))
                for bad in (ours.public.hex(), "00" * 32, "04" * 32, "aa" * 31):
                    with self.assertRaises(ValueError, msg=bad):
                        sign(payer=bad)
                lock["amount"] = 6
                self.assertIn("refused", sign())
                lock["amount"], lock["refunder"] = 5, payer.public.hex()
                self.assertIn("refused", sign())

    def test_the_ethereum_call_refunds_the_account_of_the_swap_and_not_the_payer(self):
        import eth_leg
        lock = {"hash": "01" * 32, "claimer": "02" * 20, "refunder": "03" * 20, "lock": 77, "amount": 5, "contract": "04" * 20}
        with mock.patch.object(eth_leg, "parse", lambda _: lock):
            data = eth_leg.deposit_data(b"")
        self.assertEqual(data.hex(), "799f212b" + "01" * 32 + "00" * 12 + "02" * 20 + "00" * 12 + "03" * 20 + f"{77:064x}")


class Return(unittest.TestCase):
    def test_only_a_refund_uses_the_return_address(self):
        for state, back, payout, expected in (("refunded", 1, 1, ("payout", "home")), ("refunded", 0, 1, ("done", "away")), ("settled", 1, 1, ("payout", "away")),
                                              ("settled", 1, 0, ("done", None)), ("unexposed", 1, 1, ("done", "away"))):
            with self.subTest(state=state, back=back, payout=payout):
                s = module.Swap.__new__(module.Swap)
                s.lock, s.id, s._swept = threading.RLock(), ID, lambda: True
                s.data = {"role": "alice", "phase": "sweep", "state": state, "payout": {"to": "away"} if payout else None, "back": {"to": "home"} if back else None,
                          "terms": {"long": "litecoin", "short": "dogecoin", "longAmount": 7, "shortAmount": 9}, "legs": {"long": {"spend": {"txid": "L"}}, "short": {"spend": {"txid": "S"}}}}
                s.save = lambda s=s, **more: s.data.update(more)
                s.step()
                self.assertEqual((s.data["phase"], (s.data["payout"] or {}).get("to")), expected)
                if expected[0] == "payout":
                    asked = []
                    s.wallet = Fake(forward=lambda *a: asked.append(a) or {"state": "sent", "txid": "T", "amount": "1"})
                    s.step()
                    self.assertEqual(asked, [(ID, "litecoin", 7, "L", True) if state == "refunded" else (ID, "dogecoin", 9, "S", False)])
                    self.assertEqual(s.data["phase"], "done")


class OneOrderOnePayment(unittest.TestCase):
    PASSWORD = "essai-sans-valeur-7"
    TO = {"litecoin": "0014" + "77" * 20, "ethereum": "77" * 20, "solana": "58" + "66" * 31}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "vault").mkdir(mode=0o700)
        self.box = vault.Locked(self.root / "vault")
        self.box.answer({"op": "create", "password": self.PASSWORD})
        self.signed = []

    def wallet(self, net):
        def ask(_self, request):
            out = self.box.answer(json.loads(json.dumps(request)))
            if request["op"] in ("send", "forward"):
                self.signed.append(out["txid"])
                net.txid = out["txid"]
            return out
        with mock.patch.object(module.Wallet, "vault", ask):
            w = module.Wallet(self.root, net)
        w.vault = lambda r: ask(w, r)
        return w

    def order(self, w, chain, number="01" * 16, **more):
        to = destination.show(chain, self.TO[chain])
        seen = w.quote({"chain": chain, "to": to, "amount": "100000000"})
        return {"chain": chain, "to": to, "amount": seen["amount"], "fee": seen["fee"], "network": seen["network"], "order": number,
                "password": self.PASSWORD} | more

    def payments(self):
        return len({json.loads(p.read_text())["txid"] for p in (self.root / "vault" / "orders").iterdir()})

    def test_a_lost_answer_a_double_click_and_a_restart_give_the_same_payment(self):
        for chain in ("litecoin", "ethereum", "solana"):
            with self.subTest(chain):
                self.setUp()
                net = Net(chain)
                w = self.wallet(net)
                order, net.drop = self.order(w, chain), True
                first = w.send(order)
                self.assertEqual(first["state"], "unknown", "both nodes were cut after they took it")
                net.drop = False
                out = []
                threads = [threading.Thread(target=lambda: out.append(w.send(order))) for _ in range(4)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join()
                again = self.wallet(net)
                out += [w.order(order["order"]), again.send(order), again.order(order["order"])]
                self.assertEqual({(x["txid"], x["state"]) for x in out}, {(first["txid"], "sent")})
                self.assertEqual((self.payments(), len(set(net.sent)), len(again.sent)), (1, 1, 1))
                with self.assertRaisesRegex(module.Fail, "another payment"):
                    w.send(order | {"amount": "1000000"})

    def test_a_power_cut_between_the_signature_and_the_network(self):
        net = Net()
        w = self.wallet(net)
        order = self.order(w, "litecoin")
        with mock.patch.object(w, "_broadcast", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            w.send(order)
        self.assertEqual(net.sent, [])
        (self.root / "sent.json").unlink()  # worse: the power went off even before the wallet wrote it down
        w = self.wallet(net)
        self.assertEqual([(s["order"], s["state"]) for s in w.sent], [(order["order"], "unknown")])
        self.assertEqual(len(w.coins("litecoin")["coins"]), 2, "its coin is not used for something else")
        done = w.order(order["order"])
        self.assertEqual((done["state"], self.payments(), len(net.sent)), ("sent", 1, 1), "the signed payment leaves, no other one")

    def test_when_nobody_can_tell_nothing_is_signed_and_nothing_is_sent(self):
        net = Net("ethereum")
        w = self.wallet(net)
        order, net.off = self.order(w, "ethereum"), {0, 1}
        with self.assertRaises(module.Fail):
            w.send(order)  # nothing could even be prepared
        self.assertEqual(w.order(order["order"]), {"state": "none"})
        net.off = set()
        net.drop = True
        w.send(order)
        net.drop, net.pool, net.off = False, set(), {1}
        self.assertEqual((w.order(order["order"])["state"], len(net.sent)), ("unknown", 2), "one silent node is a doubt: not sent again")
        net.off = set()
        self.assertEqual((w.order(order["order"])["state"], self.payments()), ("sent", 1))

    def test_what_is_left_after_a_swap_comes_back_to_the_last_unit(self):
        for now, price in ((10**9, 2 * 10**9), (44, 2 * 10**9), (10**12, module.GAS_PRICE)):
            net, left = Net("ethereum"), 10**17
            net.node = lambda r, n=now: n if r["op"] == "fee-now" else left
            w = self.wallet(net)
            w.sweep = mock.Mock()
            s = module.Swap.__new__(module.Swap)
            s.id, s.wallet, s.data = "ab" * 16, w, {"role": "alice", "terms": {"long": "ethereum", "short": "litecoin", "accounts": {"alice": {"ethereum": "00" * 20}}}}
            s.save = lambda **_: None
            self.assertFalse(s._swept())
            _, _, _, value, paid = w.sweep.call_args.args
            self.assertEqual((paid, value + 21_000 * paid), (price, left))

    def test_an_expired_payment_is_said_to_be_so_and_never_replaced(self):
        for chain in ("ethereum", "solana"):
            with self.subTest(chain):
                self.setUp()
                net = Net(chain)
                w = self.wallet(net)
                order, net.drop = self.order(w, chain), True
                w.send(order)
                net.drop, net.pool, net.nonce, net.valid = False, set(), 1, False
                sent = len(net.sent)
                if chain == "solana":  # too early to say: a server that is late does not know the block hash yet
                    self.assertEqual(w.send(order)["state"], "unknown")
                    self.later(w, order, 400)
                for _ in range(2):
                    self.assertEqual(w.send(order)["state"], "expired")
                self.assertEqual((self.payments(), len(net.sent)), (1, sent))

    def later(self, w, order, seconds):
        path = self.root / "vault" / "orders" / f"{order['order']}.json"
        module.write_json(path, json.loads(path.read_text()) | {"at": time.time() - seconds})

    def test_a_doubt_is_never_called_expired(self):
        for chain, change in (("ethereum", {"off": {1}}), ("ethereum", {"old": 100_000}), ("solana", {"off": {1}, "old": 400}),
                              ("solana", {"old": 100_000}), ("ethereum", {"one": True})):
            with self.subTest(chain, **change):
                self.setUp()
                net = Net(chain)
                w = self.wallet(net)
                order, net.drop = self.order(w, chain), True
                w.send(order)
                net.drop, net.pool, net.nonce, net.valid, net.off = False, set(), 1, False, change.get("off", set())
                self.later(w, order, change.get("old", 0))
                if change.get("one"):  # one node is ahead of the other
                    node = net.node
                    net.node = lambda r: "0x0" if r.get("method") == "eth_getTransactionCount" and r["node"] else node(r)
                sent = len(net.sent)
                self.assertEqual((w.order(order["order"])["state"], len(net.sent)), ("unknown", sent))

    def test_a_nonce_already_used_is_not_a_payment_that_left(self):
        net = Net("ethereum")
        w = self.wallet(net)
        order, node = self.order(w, "ethereum"), net.node

        def used(r):
            if r.get("method") == "eth_sendRawTransaction":
                raise module.Fail("already done: nonce too low")
            return node(r)
        net.node = used
        self.assertEqual(w.send(order)["state"], "unknown")

    def test_a_payment_that_was_seen_stays_sent(self):
        net = Net("ethereum")
        w = self.wallet(net)
        order = self.order(w, "ethereum")
        self.assertEqual(w.send(order)["state"], "sent")
        net.pool, net.nonce = set(), 1
        self.assertEqual(w.order(order["order"])["state"], "sent")

    def test_a_payment_that_went_through_is_not_called_expired(self):
        net = Net("ethereum")
        w = self.wallet(net)
        order, net.drop = self.order(w, "ethereum"), True
        w.send(order)
        net.nonce = 1  # in a block: its own nonce is used
        self.assertEqual(w.order(order["order"])["state"], "sent")

    def test_a_second_payment_that_the_user_wants(self):
        net = Net()
        w = self.wallet(net)
        one = w.send(self.order(w, "litecoin"))
        r = {"chain": "litecoin", "to": destination.show("litecoin", self.TO["litecoin"]), "amount": "100000000"}
        self.assertEqual(w.quote(r)["similar"]["state"], "sent", "the user is told")
        two = w.send(self.order(w, "litecoin", "02" * 16))
        self.assertNotEqual(one["txid"], two["txid"])
        self.assertEqual((one["state"], two["state"], self.payments()), ("sent", "sent", 2))

    def test_a_refused_payment_frees_its_coins_and_is_not_sent_later(self):
        net = Net()
        w = self.wallet(net)
        order, net.refuse = self.order(w, "litecoin"), True
        with self.assertRaisesRegex(module.Fail, "refused this payment"):
            w.send(order)
        net.refuse, sent = False, len(net.sent)
        self.assertEqual(w.order(order["order"])["state"], "refused")
        self.assertEqual((len(net.sent), len(w.coins("litecoin")["coins"])), (sent, 3))

    def test_the_quote_says_the_whole_fee(self):
        net = Net()
        fee = vault.network_fee("litecoin", 1, 2)
        net.coins = [{"txid": "01" * 32, "vout": 0, "value": 10**8 + fee + 1_500}]
        w = self.wallet(net)
        order = self.order(w, "litecoin")
        self.assertEqual(order["fee"], str(fee + 1_500))
        self.assertEqual(w.send(order)["fee"], order["fee"])


def real_side(tip=100, height=90):
    s = Side.__new__(Side)
    view = {"tip": tip, "outputs": {LOCK: {"value": 5, "height": height}}, "spends": {}}
    s.views, s.best, s.tip, s.amount, s.agreed, s.margin, s.is_account = [view, view], view, tip, 5, True, 3, False
    s.nodes, s.live, s.chain = [None, None], [None, None], "bitcoin"
    return s


class Present(unittest.TestCase):
    """Two servers that stopped at the same old block agree with each other. They must not be believed."""
    NOW = 1_800_000_000

    def clock(self, profile="public-test"):
        return mock.patch.multiple(module, PROFILE=profile, time=Fake(time=lambda: self.NOW))

    def why(self, chain, age, profile="public-test"):
        with self.clock(profile):
            return module.out_of_date(Fake(hub=Fake(node=lambda _request: self.NOW - age)), chain, 0)

    def test_an_old_block_or_a_wrong_clock_is_seen(self):
        for chain, limit in (("bitcoin", 3600), ("ethereum", 600), ("solana", 600)):
            self.assertIsNone(self.why(chain, limit - 1), chain)
            self.assertIn("minutes old", self.why(chain, limit + 1), chain)
        self.assertIsNone(self.why("bitcoin", -7000), "Bitcoin allows it")
        self.assertIn("clock", self.why("bitcoin", -7300))
        self.assertIn("clock", self.why("solana", -700))
        self.assertIsNone(self.why("bitcoin", 10**6, "lab"), "a private network makes a block only when needed")

    def look(self, ages, sides=None):
        def node(request):
            value = ages[request["chain"]][request["node"]]
            if isinstance(value, Exception):
                raise value
            return self.NOW - value
        e = module.GuardedEngine.__new__(module.GuardedEngine)
        e.notes, e.wallet = [], Fake(hub=Fake(node=node))
        e.side = sides or {leg: Fake(chain=c, nodes=[None, None], agreed=True)
                           for leg, c in (("long", "bitcoin"), ("short", "ethereum"))}
        with mock.patch.object(Engine, "_look", lambda _self: None), self.clock():
            e._look()
        return e

    def test_one_old_or_silent_server_is_enough_to_risk_nothing_new(self):
        fresh = {"bitcoin": [60, 60], "ethereum": [12, 12]}
        for change, want in (({}, (True, True)), ({"ethereum": [4000, 4000]}, (True, False)),
                             ({"ethereum": [12, 4000]}, (True, False)), ({"bitcoin": [60, Unreachable("off")]}, (False, True))):
            e = self.look(fresh | change)
            self.assertEqual((e.side["long"].agreed, e.side["short"].agreed), want, change)
            self.assertEqual(bool(e.notes), want != (True, True))

    def test_alice_keeps_her_secret_when_the_view_is_old(self):
        for age, claims in ((60, 1), (4000, 0)):
            sides = {"long": real_side(), "short": real_side()}
            e = module.GuardedEngine.__new__(module.GuardedEngine)
            e.role, e.own, e.other, e.secret, e.side, e.wallet = "alice", "long", "short", b"s" * 32, sides, None
            e.terms = {"longLock": 500, "shortLock": 200}
            e.journal, e.sent = Fake(last=lambda kind: {"raw": ""} if kind == "FUND" else None), []
            e._look = lambda: self.look({"bitcoin": [age, age]}, sides)
            e._spend = lambda leg, _point, branch, *_: e.sent.append((leg, branch))
            e.state = lambda: None
            e.tick()
            self.assertEqual(e.sent, [("short", "claim")] * claims, f"last block {age} s ago")

    def test_no_terms_are_made_or_accepted_from_an_old_height(self):
        w, r = module.Wallet.__new__(module.Wallet), {"long": "bitcoin", "short": "ethereum", "terms": {}}
        w.safety = Fake(require_open=lambda *_: None)
        with mock.patch.object(module, "out_of_date", lambda _w, chain, _n: "old" if chain == "ethereum" else None):
            for step in (w.make_terms, w.check_terms_of_maker):
                with self.assertRaisesRegex(module.Fail, "out of date"):
                    step(r)


class LateDeposit(unittest.TestCase):
    """The browser and wallet disappear after delivering the signed refund package."""

    def test_signed_late_deposit_restarts_an_empty_watch_only(self):
        from hub.watch import Watch
        from guardian import prepare, final_conf
        from lab_nodes import DirectSigner, Node, CHAINS
        from swap_engine import make_terms
        from electrum_node import read_transaction

        class Observer(Node):
            def __init__(self, chain):
                self.chain, self.cfg = chain, CHAINS[chain]
                self.view = {"tip": 800, "tipHash": "agreed", "outputs": {}, "spends": {}}
                self.sent = []

            def scan(self, *_):
                return self.view

            def send(self, raw):
                self.sent.append(raw)
                return "accepted"

        for short, long in (("dogecoin", "litecoin"), ("litecoin", "dogecoin")):
            with self.subTest(short=short), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                key = vault.CoinKey(7)
                terms = make_terms(long=long, short=short, secret_hash=b"b" * 32,
                                   alice=vault.CoinKey(6).public, bob=key.public,
                                   long_height=100, short_height=100, long_blocks=400, short_blocks=40)
                nodes = {chain: [Observer(chain), Observer(chain)] for chain in (long, short)}
                legs = {leg: nodes[terms[leg]][0] for leg in ("long", "short")}
                destinations = {leg: (b"\x76\xa9\x14" + b"\x42"*20 + b"\x88\xac" if n.chain == "dogecoin"
                                      else b"\x00\x14" + b"\x43"*20) for leg, n in legs.items()}
                name = ID + "-bob"
                point = ("bb"*32, 1)

                def request(number, points, incomplete=False):
                    package = prepare(terms, "bob", DirectSigner(key), legs, points, destinations)
                    if incomplete:
                        package["signed"] = initial["package"]["signed"]
                    proof = key.sign(watching.proof_digest(name, number, watching.digest(package)))[:-1].hex()
                    return {"op": "guard", "id": name, "number": number, "proof": proof, "nonce": "12"*16,
                            "package": package}

                initial = request(1, {"long": LOCK})
                watch = Watch(root, nodes)
                watch.answer(initial)
                # The browser has closed. Simulate failure before the first
                # guardian accepts the signed update made by the local engine.
                folder = root / "swaps" / ID
                folder.mkdir(parents=True)
                module.write_json(folder / "swap.json", {
                    "role": "bob", "phase": "run", "terms": terms, "outsideQr": True,
                    "outside": True, "outsideAttempt": "reserved", "package": {
                        "points": initial["package"]["points"], "number": 1,
                        "hash": watching.digest(initial["package"])}})
                guard = watching.Guard(mock.Mock(side_effect=Unreachable("offline")), watch.keeper.public, "first")
                hub = Fake(guards=[guard])
                def sign(r):
                    return key.sign(watching.proof_digest(name, r["number"], r["package"]))[:-1].hex()
                swap = module.Swap(Fake(hub=hub, vault=sign), folder)
                engine = Fake(side={"long": side(False, LOCK), "short": side(False, point)},
                              signer=DirectSigner(key), dest=destinations, journal=Fake(last=lambda _: None), notes=[])
                for leg in legs:
                    engine.side[leg].nodes = [legs[leg]]
                swap._give_to_guardian(engine)
                self.assertTrue(engine.notes)
                saved = json.loads((folder / "swap.json").read_text())
                late = {"op": "guard", "id": name, "number": 2, "nonce": "12"*16,
                        "proof": saved["refundDelivery"]["proof"],
                        "package": json.loads((folder / "package.json").read_text())}
                del swap, engine, sign
                damaged = request(2, {"long": LOCK, "short": point})
                # Valid envelope signed by the owner, but refund signatures for a different transaction.
                damaged["package"]["signed"] = dict.fromkeys(damaged["package"]["signed"], key.sign(b"x"*32).hex())
                damaged["proof"] = key.sign(watching.proof_digest(name, 2, watching.digest(damaged["package"])))[:-1].hex()
                partial = request(2, {"long": LOCK, "short": point}, incomplete=True)
                conflict = request(1, {"long": LOCK, "short": point})
                replacement = request(3, {"long": LOCK, "short": ("cc"*32, 0)})
                del key
                watch.round()
                over = root / "guards" / name / "over"
                self.assertEqual(over.read_text(), "nothing")
                with self.assertRaises(module.Fail):
                    watch.answer(late | {"proof": "00"})
                with self.assertRaises(module.Fail):
                    watch.answer(partial)
                with self.assertRaisesRegex(module.Fail, "invalid refund signature"):
                    watch.answer(damaged)
                self.assertEqual(over.read_text(), "nothing")
                for node in nodes[short]:
                    node.view["outputs"][point] = {"height": 790, "value": terms["shortAmount"]}
                with self.assertRaises(module.Fail):
                    watch.answer(conflict)
                guard.ask = mock.Mock(side_effect=watch.answer)
                stop = threading.Event()
                for change in ({"hash": "00"}, {"proof": "00"}, {"targets": {}}, {"profile": "unrelated"}):
                    module.write_json(folder / "swap.json", saved | {"refundDelivery": saved["refundDelivery"] | change})
                    module.retry_signed_refunds(root, hub, stop)
                guard.ask.assert_not_called()
                module.write_json(folder / "swap.json", saved)
                if short == "litecoin":
                    # Simulate termination after the signed package is durable,
                    # before clearing the previous no-deposit result.
                    with mock.patch.object(watch, "_resume", side_effect=InterruptedError):
                        module.retry_signed_refunds(root, hub, stop)
                    self.assertTrue(over.exists())
                    watch = Watch(root, nodes)
                    self.assertIn(name, watch.guards)
                    guard.ask.side_effect = watch.answer
                module.retry_signed_refunds(root, hub, stop)
                module.retry_signed_refunds(root, hub, stop)
                self.assertFalse(over.exists())
                self.assertEqual(sum(call.args[0]["op"] == "guard" for call in guard.ask.call_args_list), 1)
                self.assertEqual(watch.answer(late)["receipt"]["body"]["status"], "received")
                with self.assertRaises(module.Fail):
                    watch.answer(conflict)
                with self.assertRaises(module.Fail):
                    watch.answer(initial)
                self.assertFalse(over.exists())
                watch = Watch(root, nodes)
                watch.round()
                self.assertFalse(nodes[short][0].sent)
                for node in nodes[short]:
                    node.view["tip"] += 50
                Watch(root, nodes).round()
                left, right = nodes[short]
                self.assertEqual(len(left.sent), 1)
                self.assertEqual(left.sent, right.sent)
                tx = read_transaction(left.sent[0])
                self.assertEqual([(i["txid"], i["vout"]) for i in tx["vin"]], [point])
                self.assertEqual([o["spk"] for o in tx["vout"]], [destinations["short"].hex()])
                self.assertIn(terms["shortAmount"] - tx["vout"][0]["value"], CHAINS[short]["fees"])
                for node in nodes[short]:
                    node.view["spends"][point] = {"height": 851, "txid": tx["txid"], "pushes": []}
                    node.view["tip"] = 851 + final_conf(short)
                Watch(root, nodes).round()
                self.assertEqual(over.read_text(), "refunded")
                again = Watch(root, nodes)
                self.assertEqual(again.answer(late)["receipt"]["body"]["status"], "over")
                with self.assertRaises(module.Fail):
                    again.answer(replacement)
                self.assertNotIn(name, again.guards)
                self.assertEqual(len(left.sent), 1)


class PeerRescue(unittest.TestCase):
    @mock.patch.object(module, "REAL", True)
    def test_refund_precedes_send_and_second_peer_survives_primary_outage(self):
        from hub.watch import Watch
        from lab_nodes import DirectSigner, Node, CHAINS
        from swap_engine import make_terms, scripts
        from electrum_node import read_transaction

        class PeerNode(Node):
            def __init__(self, chain):
                self.chain, self.cfg, self.sent = chain, CHAINS[chain], []
                self.view = {"tip": 101, "tipHash": "tip", "outputs": {}, "spends": {}}

            def scan(self, *_):
                return self.view

            def send(self, raw):
                self.sent.append(raw)
                return "accepted"

        for chain, other, party in (("dogecoin", "litecoin", "alice"), ("litecoin", "dogecoin", "alice"),
                                    ("dogecoin", "litecoin", "bob"), ("litecoin", "dogecoin", "bob")):
            leg, opposite = ("long", "short") if party == "alice" else ("short", "long")
            with self.subTest(chain=chain, party=party), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                key = vault.CoinKey(7)
                chains = {leg: chain, opposite: other}
                keys = {party: key.public, "bob" if party == "alice" else "alice": vault.CoinKey(6).public}
                terms = make_terms(**chains, **keys, secret_hash=b"b" * 32,
                                   long_height=100, short_height=100, long_blocks=2000, short_blocks=60)
                nodes = {c: [PeerNode(c), PeerNode(c)] for c in (chain, other)}
                (root / "primary").mkdir()
                (root / "backup").mkdir()
                primary, backup = [Watch(root / n, nodes) for n in ("primary", "backup")]
                guards = [watching.Guard(w.answer, w.keeper.public, place)
                          for w, place in ((primary, "primary"), (backup, "backup"))]
                hub = Fake(guards=guards, needed=2)
                with self.assertRaises(module.Fail):
                    module.require_peers(Fake(guards=[guards[0], guards[0]], needed=2))
                with self.assertRaises(module.Fail):
                    module.require_peers(Fake(guards=[Fake(place="localhost:1", public=guards[0].public),
                                                    Fake(place="127.0.0.1:2", public=guards[1].public)], needed=2))
                folder = root / ID
                folder.mkdir()
                module.write_json(folder / "swap.json", {"phase":"run", "role":party, "terms":terms, "outside":False})
                def sign(r):
                    return key.sign(watching.proof_digest(ID+"-"+party, r["number"], r["package"]))[:-1].hex()
                swap = module.Swap(Fake(hub=hub, vault=sign, safety=Fake(require_open=mock.Mock())), folder)
                e = module.GuardedEngine.__new__(module.GuardedEngine)
                e.own, e.other, e.role, e.terms = leg, opposite, party, terms
                e.notes, e.signer, e.wallet, e.may_fund = [], DirectSigner(key), swap.wallet, True
                e.side = {leg: Side(nodes[terms[leg]], script, terms[leg+"Amount"], 100)
                          for leg, script in scripts(terms).items()}
                e.dest = {leg: vault.own_spk(terms[leg], key.public) for leg in e.side}
                e.cover = swap.uncovered
                e.before_broadcast, e.refund_current = swap._before_broadcast, swap._refund_current
                e._look = lambda: [s.look() for s in e.side.values()]
                if party == "bob":
                    for n in nodes[other]:
                        n.view["outputs"][LOCK] = {"height": 80, "value": terms["longAmount"]}
                e._look()
                own = e.side[leg]
                # Synthetic funding bytes. No network or real funds.
                raw = (bytes.fromhex("0200000001"+"ab"*32+"0000000000ffffffff01") +
                       own.amount.to_bytes(8, "little") + bytes([len(own.spk)]) + own.spk + bytes(4))
                txid = read_transaction(raw)["txid"]
                record = {"txid":txid, "raw":raw.hex()}
                e.journal = Fake(last=lambda kind: record if kind == "FUND" else None)
                record["txid"] = "ee"*32
                with self.assertRaises(module.Fail):
                    e._resend_funding()
                record["txid"] = txid
                e._resend_funding()
                primary.round()
                e._resend_funding()
                self.assertFalse(nodes[chain][0].sent)
                backup.round()
                guards[0].ask = mock.Mock(side_effect=Unreachable("primary offline"))
                e._resend_funding()
                self.assertFalse(nodes[chain][0].sent)
                guards[0].ask = primary.answer
                nodes[chain][1].view["tipHash"] = "different"
                e._resend_funding()
                self.assertFalse(nodes[chain][0].sent)
                nodes[chain][1].view["tipHash"] = "tip"
                e._resend_funding()
                self.assertEqual(nodes[chain][0].sent, [raw], e.notes)
                del e, swap, guards, primary, backup, key, sign, hub
                for n in nodes[chain]:
                    n.view["outputs"][(txid, 0)] = {"height":102, "value":own.amount}
                    n.view["tip"] = terms[leg+"Lock"] + 50
                Watch(root / "backup", nodes).round()
                for n in nodes[chain]:
                    n.view["tip"] += 50
                Watch(root / "backup", nodes).round()
                left, right = nodes[chain]
                self.assertEqual(left.sent, right.sent)
                self.assertEqual(len(left.sent), 2)
                refund = read_transaction(left.sent[-1])
                self.assertEqual([(i["txid"], i["vout"]) for i in refund["vin"]], [(txid, 0)])
                self.assertEqual(refund["vout"][0]["spk"], vault.own_spk(chain, vault.CoinKey(7).public).hex())


def guardian_process(root, chains, channel):
    """Isolate a real Watch in an OS process, with deterministic chain views.
    No wallet, RPC connection or real coins exist in this worker.
    """
    from hub.watch import Watch
    from lab_nodes import Node, CHAINS

    class Observer(Node):
        def __init__(self, chain):
            self.chain, self.cfg, self.sent = chain, CHAINS[chain], []
            self.view = {"tip": 101, "tipHash": "tip", "outputs": {}, "spends": {}}

        def scan(self, *_):
            if self.view is None:
                raise Unreachable("synthetic observer offline")
            return self.view

        def send(self, raw):
            self.sent.append(raw)
            return "accepted"

    nodes = {chain: [Observer(chain), Observer(chain)] for chain in chains}
    watch = Watch(Path(root), nodes)
    channel.send(watch.keeper.public)
    try:
        while True:
            op, payload = channel.recv()
            if op == "answer":
                result = watch.answer(payload)
            elif op == "view":
                chain, index, view = payload
                nodes[chain][index].view = view
                result = None
            elif op == "round":
                watch.round()
                result = {c: [list(n.sent) for n in group] for c, group in nodes.items()}
            elif op == "stop":
                return
            else:
                raise AssertionError(op)
            channel.send(result)
    except EOFError:
        pass
    finally:
        channel.close()


class GuardianProcesses(unittest.TestCase):
    def test_two_processes_lose_coverage_then_refund_after_forced_exit(self):
        import multiprocessing
        from guardian import prepare, final_conf
        from lab_nodes import DirectSigner, Node, CHAINS
        from swap_engine import make_terms
        from electrum_node import read_transaction

        context = multiprocessing.get_context("spawn")

        def start(root, chains):
            root.mkdir(exist_ok=True)
            parent, child = context.Pipe()
            process = context.Process(target=guardian_process, args=(root, chains, child))
            process.start()
            child.close()

            def cleanup():
                if process.is_alive():
                    process.kill()
                process.join(10)
                parent.close()

            self.addCleanup(cleanup)
            self.assertTrue(parent.poll(15), "guardian failed to start")
            identity = parent.recv()

            def call(op, payload=None):
                parent.send((op, payload))
                self.assertTrue(parent.poll(15), f"guardian did not answer {op}")
                return parent.recv()

            return process, identity, call

        for own, other in (("dogecoin", "litecoin"), ("litecoin", "dogecoin")):
            with self.subTest(chain=own), tempfile.TemporaryDirectory() as directory:
                root = Path(directory)
                key = vault.CoinKey(7)
                terms = make_terms(long=other, short=own, secret_hash=b"b" * 32,
                                   alice=vault.CoinKey(6).public, bob=key.public,
                                   long_height=100, short_height=100, long_blocks=2000, short_blocks=60)
                point = ("bb" * 32, 0)
                class SigningNode(Node):
                    def __init__(self, chain):
                        self.chain, self.cfg = chain, CHAINS[chain]
                dest = vault.own_spk(own, key.public)
                package = prepare(terms, "bob", DirectSigner(key),
                                  {"short": SigningNode(own), "long": None},
                                  {"short": point}, {"short": dest})
                name = ID + "-bob"
                digest = watching.digest(package)
                proof = key.sign(watching.proof_digest(name, 1, digest))[:-1].hex()
                primary, first, call1 = start(root / "primary", (own, other))
                backup, second, call2 = start(root / "backup", (own, other))
                self.assertNotEqual(first, second)
                self.assertNotEqual(primary.pid, backup.pid)
                guards = [watching.Guard(lambda r, c=c: c("answer", r), identity, place)
                          for c, identity, place in ((call1, first, "primary"), (call2, second, "backup"))]
                for guard, call in zip(guards, (call1, call2)):
                    guard.give(name, package, 1, proof)
                    self.assertEqual(guard.state(name, digest)[0], "received")
                    call("round")
                    self.assertEqual(guard.state(name, digest), ("active", None))

                normal = {"tip": 101, "tipHash": "tip", "outputs": {}, "spends": {}}
                # Each of these failures revokes new-funding coverage immediately,
                # even though the last healthy round is still inside FRESH.
                for view in (None, normal | {"tipHash": "fork"},
                             normal | {"outputs": {point: {"height": None, "value": terms["shortAmount"]}}}):
                    call2("view", (own, 1, view))
                    call2("round")
                    state, reason = guards[1].state(name, digest)
                    self.assertEqual(state, "received")
                    self.assertIn("observer", reason)
                    call2("view", (own, 1, normal))
                    call2("round")
                    self.assertEqual(guards[1].state(name, digest), ("active", None))

                # No wallet survives. Kill both processes, leaving only the
                # durable package on the backup's own storage, then restart it.
                primary.kill()
                primary.join(10)
                self.assertIsNotNone(primary.exitcode)
                backup.kill()
                backup.join(10)
                self.assertIsNotNone(backup.exitcode)
                del key, proof, package, guards, call1, call2
                restarted, identity, call = start(root / "backup", (own, other))
                self.assertEqual(identity, second)
                guard = watching.Guard(lambda r: call("answer", r), identity, "backup")
                self.assertEqual(guard.state(name, digest)[0], "received")
                locked = {"tip": terms["shortLock"] + 50, "tipHash": "agreed",
                          "outputs": {point: {"height": 102, "value": terms["shortAmount"]}}, "spends": {}}
                for index in (0, 1):
                    call("view", (own, index, locked))
                call("round")
                later = locked | {"tip": locked["tip"] + 50}
                for index in (0, 1):
                    call("view", (own, index, later))
                sent = call("round")[own]
                self.assertEqual(sent[0], sent[1])
                self.assertEqual(len(sent[0]), 1)
                tx = read_transaction(sent[0][0])
                self.assertEqual([(i["txid"], i["vout"]) for i in tx["vin"]], [point])
                self.assertEqual([o["spk"] for o in tx["vout"]], [dest.hex()])
                self.assertIn(terms["shortAmount"] - tx["vout"][0]["value"], CHAINS[own]["fees"])
                confirmed = later | {"tip": later["tip"] + final_conf(own) + 1,
                                     "spends": {point: {"height": later["tip"] + 1,
                                                        "txid": tx["txid"], "pushes": []}}}
                # A single confirmation source is insufficient.
                call("view", (own, 0, confirmed))
                call("round")
                self.assertFalse((root / "backup" / "guards" / name / "over").exists())
                call("view", (own, 1, confirmed))
                call("round")
                self.assertEqual((root / "backup" / "guards" / name / "over").read_text(), "refunded")
                self.assertEqual(guard.state(name, digest)[0], "over")
                restarted.kill()
                restarted.join(10)

class ExternalPrompt(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name) / ID
        self.root.mkdir()
        module.write_json(self.root / "swap.json", {"phase": "run", "outside": True, "role": "alice",
                                                  "terms": {"long": "ethereum", "short": "litecoin"},
                                                  "package": {"hash": "test"}})
        self.pay = {"chain": "ethereum", "to": "test-contract", "data": "test-call", "amount": "10",
                    "before": int(time.time()) + 600}

    def opened(self):
        s = module.Swap(Fake(safety=Fake(require_open=mock.Mock())), self.root)
        s.uncovered = mock.Mock(return_value=None)
        s.engine = Fake()
        s.live = {"state": "running", "pay": self.pay.copy(), "at": time.time()}
        return s

    def test_only_one_prompt_across_threads_and_restart(self):
        s = self.opened()
        barrier = threading.Barrier(2)
        results = []

        def begin():
            barrier.wait()
            try:
                results.append(s.begin_payment(self.pay, "payer")["attempt"])
            except module.Fail:
                results.append(None)

        threads = [threading.Thread(target=begin) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(results), 2)
        self.assertEqual(results.count(None), 1)
        first = next(x for x in results if x)
        s = self.opened()
        with self.assertRaises(module.Fail):
            s.begin_payment(self.pay, "payer")
        with self.assertRaises(module.Fail):
            s.refused_payment("invalid")
        s.refused_payment(first)
        second = s.begin_payment(self.pay, "payer")["attempt"]
        self.assertNotEqual(first, second)
        with self.assertRaises(module.Fail):
            s.refused_payment(first)
        with self.assertRaises(module.Fail):
            self.opened().begin_payment(self.pay, "payer")

    def test_stale_changed_and_cancelled_requests(self):
        s = self.opened()
        for change in ({"amount": "9"}, {"chain": "solana"}, {"data": "other"}, {"to": "other"}, {"before": 1}):
            with self.assertRaises(module.Fail):
                s.begin_payment(self.pay | change, "payer")
        s.live["at"] = 0
        with self.assertRaises(module.Fail):
            s.begin_payment(self.pay, "payer")
        s = self.opened()
        s.data["cancelled"] = True
        with self.assertRaises(module.Fail):
            s.begin_payment(self.pay, "payer")

    def test_guardian_loss_package_change_and_paused_pair(self):
        s = self.opened()
        s.uncovered.return_value = "lost"
        with self.assertRaises(module.Fail):
            s.begin_payment(self.pay, "payer")
        s.uncovered.side_effect = lambda: s.data.update(package={"hash": "another"})
        with self.assertRaises(module.Fail):
            s.begin_payment(self.pay, "payer")
        s.uncovered = mock.Mock(return_value=None)
        s.wallet.safety.require_open.side_effect = module.Fail("closed")
        with self.assertRaises(module.Fail):
            s.begin_payment(self.pay, "payer")
        self.assertNotIn("outsideAttempt", s.data)

    def test_no_direct_contract_qr_and_legacy_reservation_survives_restart(self):
        for chain, script in (("dogecoin", "a914" + "42" * 20 + "87"), ("litecoin", "0020" + "42" * 32)):
            with self.subTest(chain=chain), mock.patch.object(module, "REAL", True):
                s = self.opened()
                s.save(terms={"long": "litecoin" if chain == "dogecoin" else "dogecoin", "short": chain},
                       role="bob", outsideAttempt=None)
                s.engine.side = {"short": Fake(spk=bytes.fromhex(script), amount=123)}
                pay = {"chain": chain, "to": destination.show(chain, script), "outputScript": script,
                       "amount": "123", "before": int(time.time()) + 600}
                s.live["pay"] = pay
                with self.assertRaisesRegex(module.Fail, "local wallet"):
                    s.begin_payment(pay, "trust-qr")
                s.save(outsideQr=True, outsideAttempt="reserved")
                reopened = self.opened()
                with self.assertRaises(module.Fail):
                    reopened.cancel()
                with self.assertRaises(module.Fail):
                    reopened.refused_payment("reserved")
                with self.assertRaises(module.Fail):
                    reopened.begin_payment(pay, "trust-qr")

    def test_disk_failure_never_returns_a_prompt(self):
        s = self.opened()
        with mock.patch.object(module, "write_json", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                s.begin_payment(self.pay, "payer")


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main()
