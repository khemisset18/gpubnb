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
from swap_engine import Engine  # noqa: E402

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


if __name__ == "__main__":
    unittest.main()
