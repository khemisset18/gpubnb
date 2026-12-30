#!/usr/bin/env python3
"""The public test profile, without any network. python3 test/test_public.py"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

os.environ["GPUBNB_NETWORKS"] = "public-test"
APP = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(APP), str(APP / "agent"), str(APP / "hub")]
import common  # noqa: E402
from common import CHAINS, CONTRACTS, Fail, Unreachable  # noqa: E402
import destination  # noqa: E402
import eth_leg  # noqa: E402
from destination import show as address  # noqa: E402
import sources  # noqa: E402
import swap_engine  # noqa: E402
import vault  # noqa: E402
import wallet as wallets  # noqa: E402
import watching  # noqa: E402
from watch import Watch  # noqa: E402


class Node:
    def __init__(self, chain, fail=False):
        self.chain, self.fail, self.calls, self.spec = chain, fail, 0, {"url": "https://x.example/api"}

    def _ask(self, value):
        self.calls += 1
        if self.fail:
            raise Unreachable("off")
        return value

    def scan(self, _spk, _since):
        return self._ask({"tip": 9, "tipHash": "a", "outputs": {("t", 0): {"value": 5, "height": 9}},
                          "spends": {("t", 0): {"txid": "u", "height": None, "pushes": [b"\1"]}}})

    def coins(self, _spk):
        return self._ask({"coins": [{"txid": "t", "vout": 0, "value": 5}], "pending": 0, "height": 9})

    def send(self, _raw):
        return self._ask("t")

    def height(self):
        return self._ask(9)


class PublicTest(unittest.TestCase):
    def test_loss_invalidates_a_fresh_receipt_without_stopping_the_watch(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            key = "af" * 16 + "-bob"
            package = {"version": 1}
            common.write_json(root / "package.json", package)
            keeper = watching.Keeper(root)
            keeper.looked(key, package, None)

            def status():
                return keeper.receipt(key, root, "bc" * 16)["body"]

            self.assertEqual(status()["status"], "active")
            guard = SimpleNamespace(package=package, dir=root, tick=lambda: {"state": "LOST", "notes": []})
            watcher = Watch.__new__(Watch)
            watcher.keeper, watcher.guards = keeper, {key: guard}
            watcher.lock, watcher.look_around = threading.Lock(), lambda: None
            watcher.round()
            self.assertIn("LOST", status()["problem"])
            self.assertNotEqual(status()["status"], "active")
            self.assertFalse((root / "over").exists())
            self.assertIn(key, watcher.guards)


    def terms(self, long="bitcoin", short="ethereum", plan="rapide", **changes):
        with tempfile.TemporaryDirectory() as directory:
            keys = {}
            for p in ("alice", "bob"):
                root = Path(directory) / p
                root.mkdir(mode=0o700)
                v = vault.Vault(root, os.urandom(32))
                keys[p] = v.answer({"op": "swap-key", "id": "ab" * 16})
                vault.forget_keys(root)
        w = wallets.Wallet.__new__(wallets.Wallet)
        r = {"long": long, "short": short, "longAmount": common.MINIMUM[long], "shortAmount": common.MINIMUM[short]}
        t = w._expected(r, keys["alice"], keys["bob"]) | w.locks(plan, long, short, {long: 1000, short: 2000})
        return t | {"secretHash": "17" * 32} | changes

    def test_every_direction_and_plan_gives_safe_terms(self):
        for long in CONTRACTS | {"bitcoin": 0}:
            for short in CONTRACTS | {"bitcoin": 0}:
                for plan in common.PLANS if long != short else ():
                    t = self.terms(long, short, plan)
                    swap_engine.check_terms(t)
                    left = (t["shortLock"] - 2000) * CHAINS[short]["seconds"]
                    self.assertGreater((t["longLock"] - 1000) * CHAINS[long]["seconds"], left * 1.9)

    def test_another_network_or_contract_is_refused(self):
        good = self.terms()
        other = {"ethereum": {"network": "1", "address": CONTRACTS["ethereum"]["address"]}}
        fake = {"ethereum": {"network": CONTRACTS["ethereum"]["network"], "address": "11" * 20}}
        for change in ({"network": "regtest"}, {"network": "mainnet"}, {"contracts": other}, {"contracts": fake},
                       {"feeBps": 1}, {"long": "litecoin"}):
            with self.assertRaises((Fail, KeyError), msg=str(change)):
                swap_engine.check_terms(good | change)

    def test_no_main_network_profile_exists(self):
        for value in ("mainnet", "main", "", "public", "main-private"):  # the last one also needs the consent of the user
            done = subprocess.run([sys.executable, "-B", "-c", "import common"], cwd=APP, capture_output=True, timeout=20,
                                  env=os.environ | {"GPUBNB_NETWORKS": value})
            self.assertNotEqual(done.returncode, 0, value)

    def test_a_server_of_another_network_is_never_used(self):
        class Main:
            chain, sent = "ethereum", []

            def rpc(self, method, *_params):
                self.sent.append(method)
                return "0x1"
        node = Main()
        checked = sources.Checked(node, CONTRACTS["ethereum"]["network"])
        for method in ("eth_getBalance", "eth_sendRawTransaction", "eth_chainId"):
            with self.assertRaisesRegex(Fail, "not the network of public-test"):
                checked(method, "x")
        self.assertEqual(set(node.sent), {"eth_chainId"})

    def test_only_the_second_server_has_a_spare_and_it_is_checked_too(self):
        first, second = sources.open_nodes()["solana"]
        self.assertIsNone(first.rpc.spare)
        self.assertNotIn(sources.SPARE["solana"], sources.SERVERS["solana"])

        def off(*_a, **_o):
            raise Unreachable("getBalance: server busy (429)")
        second.rpc.rpc, second.rpc.good = off, CONTRACTS["solana"]["network"]
        second.rpc.spare.rpc = lambda method, *_a: CONTRACTS["solana"]["network"] if method == "getGenesisHash" else 7
        self.assertEqual(second.rpc("getBalance", "x"), 7)
        second.rpc.spare.good, second.rpc.spare.rpc = None, lambda *_a: "another network"
        with self.assertRaisesRegex(Fail, "not the network of public-test"):
            second.rpc("getBalance", "x")
        second.rpc.spare.rpc = off
        with self.assertRaises(Unreachable):
            second.rpc("getBalance", "x")

    def test_two_ethereum_servers_one_block_apart_are_read_at_the_same_block(self):
        def server(tip, silent=False, fork=False):
            def rpc(method, *params):
                if silent:
                    raise Unreachable("off")
                if method == "eth_blockNumber":
                    return hex(tip[0])
                n = tip[0] if params[0] == "latest" else int(params[0], 16)
                return {"number": hex(n), "hash": f"{'x' if fork else ''}{n}"} if n <= tip[0] else None
            return rpc

        def read(*servers):
            head = sources.SameHead()
            head.servers = list(servers)
            return [head.block(n)["hash"] for n in range(len(servers))]
        self.assertEqual(read(server([101]), server([100])), ["100", "100"])
        self.assertEqual(read(server([100]), server([102])), ["100", "100"])
        self.assertEqual(read(server([103]), server([100])), ["103", "100"])  # too late: they do not agree
        self.assertEqual(read(server([101]), server([100], fork=True)), ["100", "x100"])  # another chain is still seen
        head = sources.SameHead()
        tip = [100]
        head.servers = [server(tip), server([99])]
        first = head.block(0)
        tip[0] += 1  # a block between the two questions
        self.assertEqual((first["hash"], head.block(1)["hash"]), ("99", "99"))
        head.servers[1], head.at = server([0], silent=True), float("-inf")
        self.assertEqual(head.block(0)["hash"], "101")
        with self.assertRaises(Unreachable):
            head.block(1)

    def test_views_are_shared_for_a_moment_and_forgotten_after_a_payment(self):
        nodes = {"bitcoin": [Node("bitcoin"), Node("bitcoin")]}
        s = sources.Sources(nodes)
        scan = {"op": "scan", "chain": "bitcoin", "node": 0, "spk": "00", "since": 1}
        threads = [threading.Thread(target=s.answer, args=(scan,)) for _ in range(5)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(nodes["bitcoin"][0].calls, 1)
        self.assertEqual(s.answer(scan)["spends"], [["t", 0, {"txid": "u", "height": None, "pushes": ["01"]}]])
        s.answer({"op": "send", "chain": "bitcoin", "raw": "00"})
        s.answer(scan)
        self.assertEqual(nodes["bitcoin"][0].calls, 3)

    def test_balances_use_the_other_server_but_views_do_not_pretend(self):
        s = sources.Sources({"bitcoin": [Node("bitcoin", fail=True), Node("bitcoin")]})
        self.assertEqual(s.answer({"op": "coins", "chain": "bitcoin", "spk": "00"})["coins"][0]["value"], 5)
        with self.assertRaises(Unreachable):
            s.answer({"op": "scan", "chain": "bitcoin", "node": 0, "spk": "00", "since": 1})
        for op in ("faucet", "guard", "mine"):
            with self.assertRaises(Fail):
                s.answer({"op": op, "chain": "bitcoin"})
        with self.assertRaises(Fail):
            s.answer({"op": "rpc", "chain": "bitcoin", "method": "dumpprivkey", "params": []})

    def test_addresses(self):
        self.assertEqual(address("bitcoin", "0014751e76e8199196d454941c45d1b3a323f1433bd6"),  # BIP 173
                         "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx")
        self.assertEqual(address("ethereum", "5aaeb6053f3e94c9b9a09f33669435e7ef1beaed"), "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed")
        with self.assertRaises(Fail):  # neither a key nor a script known here
            address("bitcoin", "5220" + "11" * 32)

    def test_only_a_sure_address_of_this_network_is_accepted(self):
        parse = destination.parse
        self.assertEqual(parse("bitcoin", " tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx ").hex(), "0014751e76e8199196d454941c45d1b3a323f1433bd6")
        self.assertEqual(parse("bitcoin", "tb1pqqqqp399et2xygdj5xreqhjjvcmzhxw4aywxecjdzew6hylgvsesf3hn0c").hex(),  # BIP 350
                         "5120000000c4a5cad46221b2a187905e5266362b99d5e91c6ce24d165dab93e86433")
        self.assertEqual(parse("ethereum", "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAed").hex(), "5aaeb6053f3e94c9b9a09f33669435e7ef1beaed")  # EIP-55
        point = "58" + "66" * 31  # base point of Ed25519
        self.assertEqual(parse("solana", address("solana", point)).hex(), point)
        for chain, bad in (("bitcoin", "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"), ("bitcoin", "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsy"),
                           ("bitcoin", "tb1Qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx"), ("bitcoin", ""), ("bitcoin", "0014" + "11" * 20),
                           ("bitcoin", "mipcBbFg9gMiCh81Kj8tqqdgoZub1ZJRfn"),
                           ("ethereum", "0x5aAeb6053F3E94C9b9A09f33669435E7Ef1BeAeD"), ("ethereum", "0x" + "0" * 40), ("ethereum", "ab" * 20),
                           ("solana", "1" * 32), ("solana", address("solana", CONTRACTS["solana"]["address"])[:-1] + "0"),
                           ("solana", "z" * 44), ("litecoin", "0014" + "11" * 20)):
            with self.assertRaises(Fail, msg=bad):
                parse(chain, bad)

    def test_the_guardian_server_only_keeps_packages(self):
        with tempfile.TemporaryDirectory() as directory:
            w = Watch(Path(directory))  # opening the servers sends nothing yet
            self.assertEqual(w.answer({"op": "info"})["profile"], "public-test")
            for bad in ({"op": "guard", "id": "../x-alice"}, {"op": "send", "id": "ab" * 16 + "-bob", "raw": "00"}, {"op": "rpc"}):
                with self.assertRaises((Fail, KeyError)):
                    w.answer(bad)
            key = vault.CoinKey(7)
            terms = self.terms("ethereum", "bitcoin") | {"alice": key.public.hex()}
            terms["accounts"]["alice"]["ethereum"] = eth_leg.address(key.public)
            package = {"version": 1, "party": "alice", "terms": terms, "points": {},
                       "destinations": {"short": "00"}, "branches": {}, "signed": {}}
            name, ask = "ab" * 16 + "-alice", {"op": "guard", "package": package, "number": 1, "nonce": "11" * 16}
            proof = key.sign(watching.proof_digest(name, 1, watching.digest(package)))[:-1].hex()
            for bad in ({"id": "ab" * 16 + "-bob", "proof": proof}, {"id": name}, {"id": name, "proof": "00"}, {"id": name, "proof": proof, "number": 2}):
                with self.assertRaises(Fail):
                    w.answer(ask | bad)
            self.assertEqual(len(w.guards), 0)
            got = w.answer(ask | {"id": name, "proof": proof})
            self.assertEqual((got["points"], got["receipt"]["body"]["status"], len(w.guards)), ({}, "received", 1))
            # One unreadable package must not leave the others without a guardian after a restart.
            (Path(directory) / "guards" / ("cd" * 16 + "-bob")).mkdir()
            (Path(directory) / "guards" / ("cd" * 16 + "-bob") / "package.json").write_text("{")
            again = Watch(Path(directory))
            self.assertEqual((list(again.guards), list(again.broken), again.keeper.public), ([name], ["cd" * 16 + "-bob"], w.keeper.public))

    def test_the_guardian_says_when_it_cannot_do_its_work(self):
        side = lambda chain, views=True: type("S", (), {"chain": chain, "views": [1] if views else []})()
        now, state = time.time(), {"age": 30, "money": 10**18}

        class Net:
            def __init__(self, chain):
                self.chain = chain

            def tip_time(self):
                return now - state["age"]

            def rpc(self, method, *_):
                return hex(state["money"]) if method == "eth_getBalance" else {"value": state["money"]}
        with tempfile.TemporaryDirectory() as directory:
            w = Watch(Path(directory), {c: [Net(c), Net(c)] for c in ("bitcoin", "ethereum", "solana")})

            def why(*sides, **change):
                w.known.clear()
                state.update({"age": 30, "money": 10**18} | change)
                return w.problem(type("G", (), {"side": dict(enumerate(sides))})())
            self.assertIsNone(why(side("bitcoin"), side("ethereum"), side("solana")))
            self.assertIn("no server", why(side("bitcoin"), side("solana", False)))
            self.assertIn("no recent block", why(side("bitcoin"), age=3700))
            self.assertIn("no coins", why(side("ethereum"), money=0))
            self.assertIn("no coins", why(side("solana"), money=0))
            asked = []
            w.trouble, read = (lambda: asked.append(1) or {"solana": "no coins"}), lambda: w.answer({"op": "info"})["trouble"]
            self.assertEqual(set(read()), {"bitcoin", "ethereum", "solana"}, "never looked: nothing is promised")
            w.look_around()
            self.assertEqual([read() for _ in range(20)], [{"solana": "no coins"}] * 20)
            self.assertEqual(len(asked), 1, "a question never starts a reading of its own")
            w.troubles = (time.monotonic() - 301, {})
            self.assertEqual(len(read()), 3, "the loop has stopped")


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main()
