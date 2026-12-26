#!/usr/bin/env python3
"""The order "guardian first, deposit second", without any node. python3 test/test_wallet.py"""
import os
import sys
import unittest
from types import SimpleNamespace as Fake
from unittest import mock

os.environ.setdefault("LAB_SOLANA_SECONDS", "20")
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [APP, os.path.join(APP, "agent")]
import wallet as module  # noqa: E402
from common import Unreachable  # noqa: E402
from swap_engine import Engine, Side  # noqa: E402

LOCK = ("aa" * 32, 0)


class Hub:
    def __init__(self):
        self.packages, self.down = [], False

    def node(self, request):
        if self.down:
            raise Unreachable("off")
        self.packages.append(request["package"])
        return {"points": request["package"]["points"]}


def side(account, lock=None):
    return Fake(is_account=account, nodes=[None], lock=lambda: lock, safe_lock=lambda: lock)


class GuardianFirst(unittest.TestCase):
    def swap(self, role, long, short, lock=None):
        s = module.Swap.__new__(module.Swap)
        s.id, s.data, s.wallet = "ab" * 16, {"role": role, "terms": {"long": long, "short": short}}, Fake(hub=Hub())
        s.save = lambda **more: s.data.update(more)
        e = module.GuardedEngine.__new__(module.GuardedEngine)
        e.role, e.notes, e.signer, e.dest = role, [], None, {}
        e.journal = Fake(last=lambda _kind: None)
        accounts = module.ACCOUNT_CHAINS
        e.side = {"long": side(long in accounts, lock), "short": side(short in accounts)}
        return s, e

    def hand(self, s, e):
        with mock.patch.object(module, "prepare", lambda terms, party, signer, nodes, points, dest:
                               {"party": party, "points": {k: list(v) for k, v in points.items()}}):
            s._give_to_guardian(e)

    def may(self, e):
        own, other = ("long", "short") if e.role == "alice" else ("short", "long")
        with mock.patch.object(Engine, "_may_expose", lambda *_: True):
            return e._may_expose(e.side[own], e.side[other])

    def test_alice_on_ethereum_or_solana_deposits_only_after_the_guardian_has_her_package(self):
        for chain in ("ethereum", "solana"):
            s, e = self.swap("alice", chain, "litecoin")
            self.assertFalse(self.may(e))
            s.wallet.hub.down = True
            self.hand(s, e)
            self.assertFalse(self.may(e), "the guardian did not answer")
            s.wallet.hub.down = False
            self.hand(s, e)
            self.assertTrue(self.may(e))
            self.hand(s, e)
            self.assertEqual(len(s.wallet.hub.packages), 1, "the same package is not sent twice")

    def test_the_package_is_completed_once_the_deposit_is_seen(self):
        s, e = self.swap("alice", "ethereum", "litecoin")
        self.hand(s, e)
        e.side["long"] = side(True, LOCK)
        self.hand(s, e)
        self.assertEqual([p["points"] for p in s.wallet.hub.packages], [{}, {"long": list(LOCK)}])

    def test_bob_deposits_only_after_the_guardian_covers_the_lock_of_alice(self):
        s, e = self.swap("bob", "ethereum", "litecoin", LOCK)
        self.assertFalse(self.may(e))
        self.hand(s, e)
        self.assertTrue(self.may(e))
        e.side["long"] = side(True, ("bb" * 32, 0))
        self.assertFalse(self.may(e), "another lock than the one covered")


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
        with mock.patch.object(module, "out_of_date", lambda _w, chain, _n: "old" if chain == "ethereum" else None):
            for step in (w.make_terms, w.check_terms_of_maker):
                with self.assertRaisesRegex(module.Fail, "out of date"):
                    step(r)

if __name__ == "__main__":
    unittest.main()
