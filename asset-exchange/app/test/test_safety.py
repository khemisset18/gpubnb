#!/usr/bin/env python3
"""The automatic stop, and what happens when a file is damaged or a computer lost. No node. python3 test/test_safety.py"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace as Fake
from unittest import mock

os.environ.setdefault("LAB_SOLANA_SECONDS", "20")
APP = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [APP, os.path.join(APP, "agent")]
import safety  # noqa: E402
import vault  # noqa: E402
import wallet as module  # noqa: E402
from common import CHAINS, Fail, Unreachable  # noqa: E402
from swap_engine import Engine, Journal, claim_margin, final_conf, min_conf  # noqa: E402

SWAP = "cd" * 16
PASSWORD = "essai-sans-valeur-7"


class Servers:
    """Two servers of every chain, both honest until told otherwise."""

    def __init__(self):
        self.heights, self.other, self.off, self.fee = [500, 500], {}, set(), 1

    def __call__(self, r):
        n = r.get("node", 0)
        if (r["chain"], n) in self.off:
            raise Unreachable("off")
        if r["op"] == "height":
            return self.heights[n]
        if r["op"] == "fee-now":
            return self.fee
        assert r["op"] == "hash-at"
        return self.other.get((n, r["height"]), f"block {r['height']}")


class Stop(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path, self.now, self.servers = Path(folder.name) / "safety.json", [0.0], Servers()
        self.s = self.start()

    def start(self):
        return safety.Safety(self.path, clock=lambda: self.now[0])

    def look(self, *chains, old=lambda _n: None):
        for c in chains or ("bitcoin", "litecoin", "dogecoin"):
            self.s.look_at_chain(c, self.servers, old)

    def codes(self, a="bitcoin", b="litecoin"):
        return {r["code"] for r in self.s.reasons(a, b)}

    def test_silence_never_opens_anything(self):
        self.assertEqual(self.codes(), {"unseen"}, "never looked at")
        self.look()
        self.assertEqual(self.codes(), set())
        self.now[0] += safety.STALE + 1
        self.assertEqual(self.codes(), {"unseen"}, "the watch has stopped")
        with self.assertRaisesRegex(Fail, "suspended for safety"):
            self.s.require_open("bitcoin", "litecoin")

    def test_each_cause_closes_its_own_pairs_only_and_goes_away_with_the_cause(self):
        def off():
            self.servers.off = {("bitcoin", 1)}

        def apart():
            self.servers.heights = [500, 520]

        def fork():
            self.servers.other = {(1, 500 - min_conf("bitcoin")): "another block"}

        def dear():
            self.servers.fee = CHAINS["bitcoin"]["fees"][-1]
        for cause, code in ((off, "servers"), (apart, "servers"), (fork, "servers"), (dear, "fees")):
            with self.subTest(cause.__name__):
                self.servers = Servers()
                self.look()
                self.assertEqual(self.codes(), set())
                cause()
                self.look("bitcoin")
                self.assertEqual(self.codes(), {code})
                self.assertEqual(self.codes("litecoin", "dogecoin"), set(), "the other pairs go on")
                self.servers = Servers()
                self.look("bitcoin")
                self.assertEqual(self.codes(), set())
        self.look("bitcoin", old=lambda n: "old" if n else None)
        self.assertEqual(self.codes(), {"old"})

    def test_one_missed_question_closes_nothing(self):
        real, missed = self.servers, []

        def flaky(r):
            if not missed:
                missed.append(r)
                raise Unreachable("busy")
            return real(r)
        self.look()
        self.s.look_at_chain("bitcoin", flaky, lambda _n: None)
        self.assertEqual((len(missed), self.codes()), (1, set()))

    def test_a_block_replaced_too_deep_stays_closed_until_the_user_decides(self):
        self.look()
        deep = 500 - min_conf("bitcoin")
        self.servers.heights = [505, 505]
        for n in (0, 1):
            self.servers.other[n, deep] = "replaced"
        self.look()
        self.assertEqual(self.codes(), {"reorganised"})
        self.servers.other = {}
        self.look()
        self.s = self.start()  # and a restart changes nothing
        self.look()
        self.assertEqual(self.codes(), {"reorganised"})
        self.assertEqual(self.codes("litecoin", "dogecoin"), set())
        self.s.resume("bitcoin")
        self.look()
        self.assertEqual(self.codes(), set())

    def test_an_ordinary_new_block_is_no_anomaly(self):
        for height in range(500, 520):
            self.servers.heights = [height, height]
            self.servers.other = {(n, height): f"young {height}" for n in (0, 1)}  # the newest one changes: allowed
            self.look()
            self.assertEqual(self.codes(), set())

    def test_one_pair_can_be_stopped_alone(self):
        self.look()
        self.s.pause(safety.pair("litecoin", "bitcoin"))
        self.s = self.start()
        self.look()
        self.assertEqual(self.codes(), {"paused"})
        self.assertEqual(self.codes("bitcoin", "dogecoin"), set())
        self.s.resume(safety.pair("bitcoin", "litecoin"))
        self.assertEqual(self.codes(), set())

    def test_an_unreadable_file_closes_everything(self):
        self.path.write_text('{"latched": ')
        self.s = self.start()
        self.look()
        self.assertEqual(self.codes(), {"file"})
        self.s = self.start()
        self.look()
        self.assertEqual(self.codes(), {"file"}, "still closed after a restart")
        self.assertEqual(len(list(self.path.parent.glob("safety.json.unreadable-*"))), 1)

    def test_guardians(self):
        self.look()

        def guard(place, answer, public="aa"):
            def ask(_r):
                if isinstance(answer, Exception):
                    raise answer
                return answer
            return Fake(ask=ask, public=public, place=place)
        good = guard("one", {"guardian": "aa"})
        for guards, needed, codes, others in (
                ([good], 1, set(), set()), ([good], 2, {"guardian"}, {"guardian"}), ([], 1, {"guardian"}, {"guardian"}),
                ([good, guard("two", Unreachable("off"))], 1, {"guardian"}, {"guardian"}),
                ([good, guard("two", {"guardian": "bb"})], 1, {"guardian"}, {"guardian"}),
                ([good, guard("two", "nonsense")], 1, {"guardian"}, {"guardian"}),
                ([guard("one", {"guardian": "aa", "trouble": {"bitcoin": "no coins"}})], 1, {"guardian"}, set())):
            self.s.look_at_guardians(guards, needed, CHAINS)
            self.assertEqual((self.codes(), self.codes("litecoin", "dogecoin")), (codes, others))

    def test_where_the_guardian_wants_its_fees(self):
        self.look()

        def told(fees):
            info = {"guardian": "aa", "fees": fees}
            self.s.look_at_guardians([Fake(ask=lambda _r: info, public="aa", place="one")], 1, CHAINS)
            return self.s.view(["bitcoin", "litecoin"])["fees"]
        self.assertEqual(told({"ethereum": {"address": "0xab", "enough": False}}),
                         [{"guardian": "aa", "chain": "ethereum", "address": "0xab", "enough": False}])
        self.assertEqual(told({}), [])
        for bad in ({"bitcoin": {"address": "x", "enough": True}}, {"solana": {"address": "x" * 64, "enough": True}}, {"solana": {}}):
            self.assertEqual(told(bad), [])
            self.assertEqual(self.codes(), {"guardian"})

    def test_a_full_disk(self):
        self.look()
        with mock.patch.object(safety.shutil, "disk_usage", lambda _p: Fake(free=safety.ROOM - 1)):
            self.s.look_at_disk()
        self.assertEqual(self.codes(), {"disk"})
        self.s.look_at_disk()
        self.assertEqual(self.codes(), set())


class Policy(unittest.TestCase):
    def test_the_secret_is_never_shown_with_less_than_ten_minutes_left(self):
        for chain, c in CHAINS.items():
            seconds = 1 if chain == "solana" else c["seconds"]
            pace = 20 if chain == "solana" else 1  # the laboratory's Solana clock
            self.assertGreaterEqual(claim_margin(chain) * seconds * pace, 600, chain)
            self.assertGreaterEqual(final_conf(chain), min_conf(chain) + 1, chain)
            self.assertGreaterEqual(min_conf(chain), 2, chain)

    def test_every_plan_leaves_room_for_the_confirmations(self):
        w = module.Wallet.__new__(module.Wallet)
        for a in CHAINS:
            for b in CHAINS:
                if a != b:
                    for plan in module.PLANS:
                        w.locks(plan, a, b, {a: 1000, b: 1000})


class Recovery(unittest.TestCase):
    """The vault is real; the chains are not needed to know that nothing new can be deposited."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.box = self.vault(self.root)
        self.box.answer({"op": "create", "password": PASSWORD})
        self.code = self.box.answer({"op": "backup", "password": PASSWORD})
        w = self.wallet(self.root, self.box)
        other = vault.CoinKey(7).public
        mine = w.identity(SWAP)["public"]
        self.terms = {"version": 1, "network": "regtest", "long": "litecoin", "short": "dogecoin", "feeBps": 0, "secretHash": "ee" * 32,
                      "alice": other.hex(), "bob": mine, "longAmount": 10**8, "shortAmount": 10**11, "longStart": 100, "shortStart": 100,
                      "longLock": 400, "shortLock": 300}
        w.start({"id": SWAP, "role": "bob", "terms": self.terms})
        self.folder = self.root / "swaps" / SWAP
        w.swaps[SWAP].save(phase="run")
        w.swaps[SWAP]._open_engine_files()
        Engine(self.folder, nodes=self.nodes()).close()
        Journal(self.folder / "journal.jsonl").append("FUND", txid="t", raw="00")

    @staticmethod
    def vault(root):
        (root / "vault").mkdir(mode=0o700, exist_ok=True)
        return vault.Locked(root / "vault")

    @staticmethod
    def nodes():
        def node(chain):
            return Fake(chain=chain, cfg=CHAINS[chain], send=lambda _raw: "t", lock_spk=lambda script: script[:4],
                        scan=lambda _spk, _since: {"tip": 150, "tipHash": "x", "outputs": {}, "spends": {}})
        return {"long": [node("litecoin")] * 2, "short": [node("dogecoin")] * 2}

    @staticmethod
    def wallet(root, box):
        def ask(_self, request):
            return box.answer(json.loads(json.dumps(request)))
        with mock.patch.object(module.Wallet, "vault", ask):
            w = module.Wallet(root, Fake(guards=[], needed=1))
        w.vault = lambda r: ask(w, r)
        return w

    def go_on(self, w):
        s = w.swaps[SWAP]
        s.nodes = self.nodes
        s._give_to_guardian = lambda _engine: None
        s.step()
        return s

    def check_it_only_recovers(self, w):
        s = self.go_on(w)
        self.assertEqual((s.live["state"], s.view()["recovered"]), ("running", True), "a deposit may exist: it is looked for")
        self.assertFalse(s.engine.may_fund)
        with self.assertRaisesRegex(Fail, "too late to cancel"):
            s.cancel()

    def test_a_damaged_journal_never_deposits_again_and_goes_on_looking(self):
        path = self.folder / "journal.jsonl"
        path.write_bytes(path.read_bytes().replace(b'"t"', b'"u"'))
        w = self.wallet(self.root, self.box)
        self.check_it_only_recovers(w)
        self.assertEqual(len(list(self.folder.glob("journal.jsonl.damaged-*"))), 1, "kept for whoever looks into it")
        self.assertIn("journal", {r["code"] for r in w.safety.reasons("bitcoin", "zcash")}, "nothing new, on any pair")

    def test_a_cancelled_swap_whose_journal_is_lost_is_not_forgotten(self):
        w = self.wallet(self.root, self.box)
        w.swaps[SWAP].save(cancelled=True)
        (self.folder / "journal.jsonl").write_text("nonsense\n")
        s = self.go_on(self.wallet(self.root, self.box))
        self.assertEqual((s.data["phase"], s.live["state"]), ("run", "running"), "a deposit may exist all the same")

    def test_it_is_over_without_deposit_only_after_both_time_locks(self):
        (self.folder / "journal.jsonl").write_text("nonsense\n")
        w = self.wallet(self.root, self.box)
        s = self.go_on(w)
        for side in s.engine.side.values():
            for node in side.nodes:
                node.scan = lambda _spk, _since: {"tip": 401, "tipHash": "x", "outputs": {}, "spends": {}}
        s.step()
        self.assertEqual(s.data["state"], "unexposed")

    def test_damaged_files_of_the_wallet_do_not_stop_it(self):
        for name in ("sent.json", "reserved.json"):
            (self.root / name).write_text("{")
        (self.folder / "swap.json").write_text("{")
        w = self.wallet(self.root, self.box)
        self.assertEqual((w.sent, w.reserved), ([], {}))
        s = self.go_on(w)
        self.assertEqual(s.engine.journal.last("FUND")["txid"], "t", "the good journal is still used")
        self.assertIn("swap-file", {r["code"] for r in w.safety.reasons("bitcoin", "zcash")})

    def test_one_bad_file_does_not_close_the_vault(self):
        (self.root / "vault" / "orders" / f"{'11' * 16}.json").write_text("{")
        again = self.vault(self.root)
        again.answer({"op": "unlock", "password": PASSWORD})
        self.assertEqual([x["id"] for x in again.answer({"op": "opened"})], [SWAP])
        w = self.wallet(self.root, again)
        self.assertIn("vault", {r["code"] for r in w.safety.reasons("bitcoin", "zcash")})
        third = self.vault(self.root)
        third.answer({"op": "unlock", "password": PASSWORD})
        self.assertEqual(len(third.answer({"op": "damaged"})), 1, "still said after a restart")

    def test_a_lost_computer(self):
        file = self.box.answer({"op": "backup-file"})["text"]
        for secret in (self.terms["bob"], SWAP, "litecoin"):
            self.assertNotIn(secret, file, "the file says nothing by itself")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            box = self.vault(root)
            stranger = vault.write_code(b"\7" * 32)
            for code, text, why in ((stranger, file, "another wallet"), (self.code, file[:-9] + '00000000}', "backup file"),
                                    (None, file, "needed"), (self.code, "[]", "unreadable")):
                with self.assertRaisesRegex(Fail, why):
                    box.answer({"op": "create", "password": "autre-mot-de-passe-3", "code": code, "file": text})
                self.assertEqual(box.state(), "new", "a wrong file changes nothing")
            box.answer({"op": "create", "password": "autre-mot-de-passe-3", "code": self.code, "file": file})
            w = self.wallet(root, box)
            self.assertEqual(w.swaps[SWAP].terms, self.terms)
            self.check_it_only_recovers(w)

    def test_the_copy_elsewhere(self):
        with tempfile.TemporaryDirectory() as stick, mock.patch.dict(os.environ, {"GPUBNB_BACKUP_DIR": stick}):
            again = self.vault(self.root)
            again.answer({"op": "unlock", "password": PASSWORD})
            copy, = Path(stick).iterdir()
            self.assertEqual(copy.read_text(), again.answer({"op": "backup-file"})["text"])
        with mock.patch.dict(os.environ, {"GPUBNB_BACKUP_DIR": stick}):  # the stick is gone
            again.answer({"op": "payout", "password": PASSWORD, "id": "ab" * 16, "chain": "litecoin",
                          "to": module.destination.show("litecoin", "0014" + "77" * 20)})

    def test_wrong_passwords_cost_more_and_more_time(self):
        now = [100.0]
        with mock.patch.object(vault.time, "monotonic", lambda: now[0]), \
                mock.patch.object(vault.lockbox, "open_box", mock.Mock(side_effect=Fail("wrong password"))) as tried:
            for _ in range(5):
                with self.assertRaisesRegex(Fail, "wrong password"):
                    self.box.answer({"op": "backup", "password": "x"})
            with self.assertRaisesRegex(Fail, "too many"):
                self.box.answer({"op": "backup", "password": "x"})
            self.assertEqual(tried.call_count, 5)
            now[0] += 2
            with self.assertRaisesRegex(Fail, "wrong password"):
                self.box.answer({"op": "backup", "password": "x"})
            now[0] += 3
            with self.assertRaisesRegex(Fail, "too many"):
                self.box.answer({"op": "backup", "password": "x"})
        self.box.until = 0
        self.assertEqual(self.box.answer({"op": "backup", "password": PASSWORD}), self.code)


class NeverInTheWay(unittest.TestCase):
    def test_a_stop_blocks_the_deposit_and_neither_claim_nor_refund(self):
        with tempfile.TemporaryDirectory() as folder:
            stop = safety.Safety(Path(folder) / "safety.json")
            stop.latch(safety.ALL, "lost", "test")
            side = {leg: Fake(chain=c, is_account=False, nodes=[], safe_lock=lambda: None) for leg, c in (("long", "litecoin"), ("short", "dogecoin"))}
            e = module.GuardedEngine.__new__(module.GuardedEngine)
            e.role, e.notes, e.wallet, e.side, e.cover = "alice", [], Fake(safety=stop), side, lambda: None
            with mock.patch.object(Engine, "_may_expose", lambda *_: True):
                self.assertFalse(e._may_expose(side["long"], side["short"]))
                stop.resume(safety.ALL)
                for c in ("litecoin", "dogecoin"):
                    stop.look_at_chain(c, Servers(), lambda _n: None)
                self.assertTrue(e._may_expose(side["long"], side["short"]))
        for name in ("_spend", "tick"):  # claims and refunds still use the base engine
            self.assertIs(getattr(module.GuardedEngine, name), getattr(Engine, name))

    @mock.patch.object(module, "REAL", True)
    def test_stop_blocks_rebroadcast_but_allows_claim_and_refund(self):
        for chain in ("dogecoin", "litecoin"):
            with self.subTest(chain=chain), tempfile.TemporaryDirectory() as folder:
                stop = safety.Safety(Path(folder) / "safety.json")
                stop.latch(safety.ALL, "lost", "test")
                node = Fake(spend=mock.Mock(return_value=b"recovery"))
                side = Fake(chain=chain, spk=b"script", amount=1000000, is_account=False,
                            send=mock.Mock(return_value={"ok": True}), views=[{"outputs": {}}],
                            script=b"contract", spend_of=lambda _: None, live=[node], tip=120, cfg=CHAINS[chain])
                e = module.GuardedEngine.__new__(module.GuardedEngine)
                e.own, e.other, e.role = "long", "short", "alice"
                e.side = {"long": side, "short": Fake(chain="bitcoin")}
                e.wallet, e.notes = Fake(safety=stop), []
                e.terms, e.dest, e.signer = {"longLock": 110}, {"long": b"home"}, object()
                e.journal = Fake(last=lambda kind: {"raw": "00", "txid": SWAP} if kind == "FUND" else None,
                                 append=mock.Mock())
                e._look = mock.Mock()
                e.before_broadcast = mock.Mock(return_value=True)
                e.refund_current = mock.Mock(return_value=True)
                decoded = {"txid": SWAP, "vout": [{"n": 0, "spk": side.spk.hex(), "value": side.amount}]}
                with mock.patch.object(module, "read_transaction", return_value=decoded), \
                        mock.patch.object(Engine, "_may_expose", return_value=True):
                    e._resend_funding()
                e.before_broadcast.assert_called_once()
                side.send.assert_not_called()
                for branch in ("claim", "refund"):
                    e._spend("long", (SWAP, 0), branch)
                    side.send.assert_called_once_with(b"recovery")
                    side.send.reset_mock()
                e.before_broadcast.assert_called_once()


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main()
