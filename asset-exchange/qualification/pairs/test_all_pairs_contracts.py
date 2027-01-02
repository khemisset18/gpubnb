"""Offline cross-asset contract/observer qualification: 28 pairs, both directions.

Uses the actual term builder, HTLC scripts, contract identifiers, engine and guardian
finality decisions. Observers are fixtures; no consensus, broadcast or real wallet.
"""
import copy
import hashlib
import itertools
import math
import unittest
from unittest import mock

from lab_nodes import CHAINS, Fail, Node, Unreachable  # sets the shared module paths
import account_terms
import eth_leg
import guardian
import sol_leg
import swap_engine as se
from candidate_htlc import inspect_synthetic_htlc_script
from account_nodes import AccountNode

G = bytes.fromhex("0279be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798")
KEYS = {"alice": G, "bob": bytes([3]) + G[1:]}
SECRET = hashlib.sha256(b"GPUbnb synthetic all-pairs fixture only").digest()
HASH = hashlib.sha256(SECRET).digest()
DIRECTIONS = list(itertools.permutations(CHAINS, 2))
POINT = ("ab" * 32, 0)


def terms(long, short):
    chains = {long, short} & set(account_terms.ACCOUNT_CHAINS)
    accounts = {p: {} for p in KEYS}
    contracts = {}
    for c in chains:
        size = account_terms.SIZES[c]
        contracts[c] = {"address": "c1" * size, "network": "1337"}
        for p, k in KEYS.items():
            accounts[p][c] = eth_leg.address(k) if c == "ethereum" else ("a1" if p == "alice" else "b1") * size
    short_blocks = max(100, se.claim_margin(short) + se.min_conf(short) + 10)
    long_blocks = math.ceil((short_blocks * CHAINS[short]["seconds"] * se.SLOW + se.SAFETY_SECONDS)
                            / (CHAINS[long]["seconds"] * se.FAST)) + 1
    return se.make_terms(long=long, short=short, secret_hash=HASH, **KEYS, long_height=1000, short_height=1000,
                         long_blocks=long_blocks, short_blocks=short_blocks, accounts=accounts, contracts=contracts)


class Observer:
    def __init__(self, chain, view):
        self.chain, self.cfg, self.view = chain, CHAINS[chain], view
        self.online = True

    def lock_spk(self, script):
        cls = AccountNode if self.chain in account_terms.ACCOUNT_CHAINS else Node
        return cls.lock_spk(self, script)

    def scan(self, *_):
        if not self.online:
            raise Unreachable("synthetic outage")
        return copy.deepcopy(self.view)

    def verify_contract(self, _):
        pass  # no native node here; deployment identity is a separate qualification


def sides(t, funded=True):
    out = {}
    for leg, script in se.scripts(t).items():
        view = {"tip": 1100, "tipHash": "fixture-tip", "outputs": {}, "spends": {}}
        if t[leg] == "ethereum":
            view["final"] = 1090
        if funded:
            view["outputs"][POINT] = {"height": 1001, "value": t[leg + "Amount"]}
        out[leg] = se.Side([Observer(t[leg], copy.deepcopy(view)) for _ in range(2)],
                           script, t[leg + "Amount"], t[leg + "Start"])
    return out


def refresh(s):
    s.look()
    return s


class AllPairs(unittest.TestCase):
    def test_matrix_has_exactly_28_pairs_and_56_directions(self):
        self.assertEqual(len(DIRECTIONS), 56)
        self.assertEqual(len({frozenset(p) for p in DIRECTIONS}), 28)
        self.assertNotIn("monero", CHAINS)

    def test_terms_scripts_roles_and_contract_binding_all_directions(self):
        for long, short in DIRECTIONS:
            with self.subTest(long=long, short=short):
                t = terms(long, short)
                self.assertEqual(t["feeBps"], 0)
                self.assertTrue(se.safe_order(long, t["longLock"] - t["longStart"], short, t["shortLock"] - t["shortStart"]))
                for leg, script in se.scripts(t).items():
                    chain = t[leg]
                    claimer, refunder = ("bob", "alice") if leg == "long" else ("alice", "bob")
                    if chain in account_terms.ACCOUNT_CHAINS:
                        lock = account_terms.parse(script)
                        self.assertEqual((lock["hash"], lock["claimer"], lock["refunder"], lock["amount"], lock["lock"]),
                                         (HASH.hex(), t["accounts"][claimer][chain], t["accounts"][refunder][chain],
                                          t[leg + "Amount"], t[leg + "Lock"]))
                        identity = eth_leg.swap_id if chain == "ethereum" else sol_leg.swap_account
                        for change in ({"amount": lock["amount"] + 1}, {"lock": lock["lock"] + 1}, {"hash": "ff" * 32},
                                       {"claimer": lock["refunder"], "refunder": lock["claimer"]}):
                            self.assertNotEqual(identity(lock), identity(lock | change))
                    else:
                        lock = inspect_synthetic_htlc_script(script)
                        self.assertEqual((lock["secretHashHex"], lock["redeemPubkeyHex"], lock["refundPubkeyHex"], lock["refundHeight"]),
                                         (HASH.hex(), t[claimer], t[refunder], t[leg + "Lock"]))
                        with self.assertRaises(ValueError):
                            inspect_synthetic_htlc_script(script + b"\x51")
                for change in ({"feeBps": 1}, {"longLock": t["longStart"] + 1}, {"bob": t["alice"]}):
                    with self.assertRaises(Fail):
                        se.check_terms(t | change)

    def test_new_exposure_is_fail_closed_in_both_roles_all_directions(self):
        for long, short in DIRECTIONS:
            t = terms(long, short)
            for leg in ("long", "short"):
                with self.subTest(long=long, short=short, leg=leg):
                    side = sides(t)[leg]
                    self.assertEqual(refresh(side).safe_lock(), POINT)
                    observer = side.nodes[1]
                    for problem in ("wrong amount", "wrong height", "wrong tip", "empty tip", "no output", "spent", "duplicate", "unconfirmed", "offline", "missing final"):
                        with self.subTest(problem=problem):
                            observer.view = copy.deepcopy(side.nodes[0].view)
                            observer.online = True
                            if problem == "wrong amount": observer.view["outputs"][POINT]["value"] += 1
                            elif problem == "wrong height": observer.view["outputs"][POINT]["height"] += 1
                            elif problem == "wrong tip": observer.view["tipHash"] = "other"
                            elif problem == "empty tip": observer.view["tipHash"] = ""
                            elif problem == "no output": observer.view["outputs"].clear()
                            elif problem == "spent": observer.view["spends"][POINT] = {"txid": "x", "height": None, "pushes": []}
                            elif problem == "duplicate": observer.view["outputs"][("cd" * 32, 0)] = observer.view["outputs"][POINT].copy()
                            elif problem == "unconfirmed": observer.view["outputs"][POINT]["height"] = None
                            elif problem == "offline": observer.online = False
                            elif problem == "missing final":
                                if side.chain != "ethereum": continue
                                observer.view.pop("final")
                            self.assertIsNone(refresh(side).safe_lock())
                            # Recovery still sees the known exact deposit on the surviving observer.
                            self.assertEqual(side.lock(), POINT)

    def test_actual_engine_gates_first_claim_and_deposit_all_directions(self):
        for long, short in DIRECTIONS:
            with self.subTest(long=long, short=short):
                t = terms(long, short)
                t["shortLock"] += 1000
                t["longLock"] += 100000  # ample time on every fixture chain
                se.check_terms(t)
                e = object.__new__(se.Engine)
                e.terms, e.side, e.notes, e.may_fund = t, sides(t), [], True
                e.role, e.own, e.other, e.secret = "alice", "long", "short", SECRET
                e.journal, e._spend, e._fund = mock.Mock(), mock.Mock(), mock.Mock()
                e.journal.last.return_value = None
                e.tick()
                e._spend.assert_called_once_with("short", POINT, "claim", SECRET)
                e._spend.reset_mock()
                e.side["long"].nodes[1].view["outputs"][POINT]["value"] += 1
                e.tick()
                e._spend.assert_not_called()  # Alice must not disclose a fresh secret
                e.journal.last.side_effect = lambda kind: {"level": 0} if kind == "CLAIM_SHORT" else None
                e.tick()
                e._spend.assert_called_once_with("short", POINT, "claim", SECRET)  # already public: recovery goes on
                e.role, e.own, e.other, e.secret = "bob", "short", "long", None
                e.journal.last.side_effect = None
                e.journal.last.return_value = None
                e.side = sides(t)
                for node in e.side["short"].nodes:
                    node.view["outputs"].clear()
                e._look()
                self.assertTrue(e._may_expose(e.side["short"], e.side["long"]))
                e.side["short"].nodes[1].view["outputs"][POINT] = {"value": t["shortAmount"] + 1, "height": 1001}
                e._look()
                self.assertFalse(e._may_expose(e.side["short"], e.side["long"]))

    def test_engine_and_guardian_do_not_finish_on_one_observer_all_directions(self):
        for long, short in DIRECTIONS:
            t = terms(long, short)
            for role in ("alice", "bob"):
                with self.subTest(long=long, short=short, role=role):
                    pair = sides(t)
                    own, other = guardian.legs_of(role)
                    engine = object.__new__(se.Engine)
                    engine.side, engine.own, engine.other, engine.role, engine.terms = pair, own, other, role, t
                    engine.notes, engine.may_fund, engine.journal = [], True, mock.Mock()
                    engine.journal.last.return_value = None
                    watch = object.__new__(guardian.Guardian)
                    watch.own, watch.other, watch.terms = own, other, t
                    watch.package = {"points": {leg: list(POINT) for leg in pair}}
                    paid = {"txid": "fixture-refund", "height": 1002, "pushes": []}
                    first, second = pair[own].nodes
                    first.view["spends"][POINT] = paid
                    self.assertEqual(engine.state()["state"], "running")
                    self.assertEqual(watch._state(pair[own], pair[other]), "watching")
                    second.view["spends"][POINT] = paid | {"height": 1003}
                    self.assertEqual(engine.state()["state"], "running")
                    self.assertEqual(watch._state(pair[own], pair[other]), "watching")
                    second.view["spends"][POINT] = paid.copy()
                    self.assertEqual(engine.state()["state"], "refunded")
                    self.assertEqual(watch._state(pair[own], pair[other]), "refunded")
                    # Confirmed claims on both chains are required for settlement.
                    for side in pair.values():
                        for n in side.nodes:
                            n.view["spends"][POINT] = paid | {"pushes": [SECRET]}
                    self.assertEqual(engine.state()["state"], "settled")
                    self.assertEqual(watch._state(pair[own], pair[other]), "settled")
                    pair[other].nodes[1].online = False
                    self.assertEqual(engine.state()["state"], "running")
                    self.assertEqual(watch._state(pair[own], pair[other]), "watching")


if __name__ == "__main__":
    unittest.main()
