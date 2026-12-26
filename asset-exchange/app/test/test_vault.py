#!/usr/bin/env python3
"""The vault against hostile requests, without any node. python3 test/test_vault.py"""
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

APP = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(APP), str(APP / "agent")]
from common import GAS, Fail, ask as module_ask, network_id  # noqa: E402,F401
import destination  # noqa: E402
import legs  # noqa: E402
import lockbox  # noqa: E402
import vault as module  # noqa: E402
from vault import Locked, Vault, forget_keys, legacy_output, memory_directory, own_spk  # noqa: E402
from doge_leg import serialize_legacy_tx  # noqa: E402
from segwit_v0 import dsha  # noqa: E402
from swap_engine import scripts  # noqa: E402

SWAP = "ab" * 16
PASSWORD = "essai-sans-valeur-7"


def terms_for(alice, bob, long="litecoin", short="dogecoin", **changes):
    terms = {"version": 1, "network": "regtest", "long": long, "short": short, "feeBps": 0, "alice": alice, "bob": bob,
             "longAmount": 10**8, "shortAmount": 500 * 10**8, "longStart": 100, "shortStart": 100, "longLock": 700,
             "shortLock": 400, "secretHash": hashlib.sha256(b"x" * 32).hexdigest()}
    return terms | changes


class VaultTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name) / "a"
        self.root.mkdir(mode=0o700)
        self.vault = Vault(self.root, os.urandom(32))
        self.me = self.vault.key("swap-" + SWAP).public.hex()
        self.peer = self.vault.key("swap-" + "cd" * 16).public.hex()

    def tearDown(self):
        forget_keys(self.root)
        self.temporary.cleanup()

    def coin(self, value, n=1):
        return {"txid": f"{n:064x}", "vout": 0, "value": value}

    def test_nothing_is_signed_for_a_swap_that_was_not_opened(self):
        for request in ({"op": "deposit", "id": SWAP, "coins": [self.coin(10**9)]},
                        {"op": "gas", "id": SWAP, "chain": "ethereum", "nonce": 0}):
            with self.assertRaises(Fail):
                self.vault.answer(request)

    def test_terms_for_someone_else_or_with_a_commission_are_refused(self):
        # longLock=210: Alice could take her coins back before Bob's refund opens
        for terms in (terms_for(self.peer, self.me), terms_for(self.me, self.peer, feeBps=1),
                      terms_for(self.me, self.peer, network="mainnet"), terms_for(self.me, self.peer, longLock=210)):
            with self.subTest(terms), self.assertRaises(Fail):
                self.vault.open(SWAP, "alice", terms)

    def test_sending_needs_the_password_and_pays_the_typed_address_only(self):
        lock = self.locked("s")
        to, own, show = "0014" + "77" * 20, lock.vault.spk("litecoin").hex(), destination.show
        order = {"op": "send", "chain": "litecoin", "to": show("litecoin", to), "amount": str(10**8), "coins": [self.coin(5 * 10**8)]}
        for bad in ({}, {"password": "wrong-password-9"}):
            with self.assertRaises((Fail, KeyError)):
                lock.answer(order | bad)
        with self.assertRaises(Fail):
            lock.vault.answer(order | {"password": PASSWORD})
        raw = lock.answer(order | {"password": PASSWORD})["raw"]
        fee = module.network_fee("litecoin", 1, 2)
        self.assertIn("02" + (10**8).to_bytes(8, "little").hex() + "16" + to + (4 * 10**8 - fee).to_bytes(8, "little").hex() + "16" + own, raw)
        for bad in ({"to": show("litecoin", own)}, {"to": to}, {"to": show("bitcoin", to)}, {"to": order["to"][:-1]}, {"amount": "0"}, {"amount": "-5"},
                    {"amount": "1"}, {"amount": str(5 * 10**8)}, {"coins": []}):
            with self.assertRaises(Fail, msg=str(bad)):
                lock.answer(order | {"password": PASSWORD} | bad)

    def test_what_a_swap_brings_goes_once_to_the_address_given_before(self):
        lock = self.locked("p")
        v, to = lock.vault, destination.show("dogecoin", "76a914" + "77" * 20 + "88ac")  # another coin
        me = v.key("swap-" + SWAP).public.hex()
        order = {"op": "payout", "id": SWAP, "chain": "litecoin", "to": destination.show("litecoin", "0014" + "77" * 20)}
        for bad in ({}, {"password": "wrong-password-9"}, {"password": PASSWORD, "to": to},
                    {"password": PASSWORD, "to": destination.show("litecoin", v.spk("litecoin").hex())}):
            with self.assertRaises((Fail, KeyError), msg=str(bad)):
                lock.answer(order | bad)
        with self.assertRaises(Fail):  # not through the door without a password
            v.answer(order | {"password": PASSWORD})
        lock.answer(order | {"password": PASSWORD})
        lock.answer({"op": "no-payout", "id": SWAP})  # changed their mind, then again
        self.assertIsNone(lock.answer({"op": "payout-of", "id": SWAP}))
        lock.answer(order | {"password": PASSWORD})
        got = 10**8
        with self.assertRaises(Fail):  # not before the swap is agreed
            lock.answer({"op": "forward", "id": SWAP, "amount": "50000", "coins": [self.coin(got)]})
        v.open(SWAP, "bob", terms_for(self.peer, me))
        for late in (order | {"password": PASSWORD}, {"op": "no-payout", "id": SWAP}):
            with self.assertRaises(Fail):
                lock.answer(late)
        forward = {"op": "forward", "id": SWAP, "amount": str(got - 10_000), "coins": [self.coin(got)]}
        for bad in ({"amount": str(got + 1), "coins": [self.coin(5 * got)]}, {"amount": "0"}, {"id": "ab" * 15 + "cd"}):
            with self.assertRaises(Fail, msg=str(bad)):
                lock.answer(forward | bad)
        one = lock.answer(forward)
        self.assertIn("0014" + "77" * 20, one["raw"])
        self.assertEqual(lock.answer(forward | {"amount": "5000", "coins": [self.coin(2 * got)], "to": "x"}), one)

    def test_every_coin_shows_an_address_that_it_reads_back(self):
        key, script = "76a914" + "77" * 20 + "88ac", "a914" + "78" * 20 + "87"
        point = "58" + "66" * 31
        for chain, raw, start in (("bitcoin", "0014" + "77" * 20, "bcrt1q"), ("bitcoin", "0020" + "77" * 32, "bcrt1q"),
                                  ("litecoin", "0014" + "77" * 20, "rltc1q"), ("litecoin", "5120" + "77" * 32, "rltc1p"),
                                  ("pearl", "5120" + "77" * 32, "rprl1p"), ("dogecoin", key, "m"), ("dogecoin", script, "2"),
                                  ("zcash", key, "tm"), ("zcash", script, "t2"), ("bitcoin-cash", key, "bchreg:q"),
                                  ("bitcoin-cash", script, "bchreg:p"), ("ethereum", "77" * 20, "0x"), ("solana", point, "6")):
            with self.subTest(chain=chain, raw=raw):
                text = destination.show(chain, raw)
                self.assertTrue(text.startswith(start), text)
                self.assertEqual(destination.parse(chain, text).hex(), raw)
                for i in range(len(text)):  # any single wrong letter; Solana has no checksum
                    wrong = text[:i] + ("2" if text[i] != "2" else "3") + text[i + 1:]
                    if chain not in ("ethereum", "solana"):
                        with self.assertRaises(Fail, msg=wrong):
                            destination.parse(chain, wrong)
                for bad in (raw, "", "é" + text) + (() if chain == "solana" else (text[:-1], text + "q")):
                    with self.assertRaises(Fail, msg=bad):
                        destination.parse(chain, bad)
                for other in ("bitcoin", "litecoin", "pearl", "dogecoin", "zcash", "bitcoin-cash", "ethereum", "solana"):
                    if other != chain:
                        with self.assertRaises(Fail, msg=other):
                            destination.parse(other, text)

    def test_published_addresses(self):
        # CashAddr specification: the same key and script on the real network, and its test network
        output = "76a91476a04053bda0a88bda5177b86a15c3b29f55987388ac"
        self.assertEqual(destination.cash_address(bytes.fromhex(output), "bitcoincash"), "bitcoincash:qpm2qsznhks23z7629mms6s4cwef74vcwvy22gdx6a")
        self.assertEqual(destination.cash("BITCOINCASH:QPM2QSZNHKS23Z7629MMS6S4CWEF74VCWVY22GDX6A", "bitcoincash").hex(), output)
        self.assertEqual(destination.cash("qpm2qsznhks23z7629mms6s4cwef74vcwvy22gdx6a", "bitcoincash").hex(), output)
        # Base58Check of the first Bitcoin block, and BIP 173 / BIP 350
        self.assertEqual(destination.base58("1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa", (b"\0", b"\5")).hex(), "76a91462e907b15cbf27d5425399ebf6f0fb50ebb88f1888ac")
        self.assertEqual(destination.segwit("bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0", "bc").hex(),
                         "512079be667ef9dcbbac55a06295ce870b07029bfcdb2dce28d959f2815b16f81798")
        for chain, real in (("bitcoin", "bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4"), ("bitcoin", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa"),
                            ("bitcoin-cash", "bitcoincash:qpm2qsznhks23z7629mms6s4cwef74vcwvy22gdx6a"), ("bitcoin-cash", "1A1zP1eP5QGefi2DMPTfTL5SLmv7DivfNa")):
            with self.assertRaises(Fail, msg=real):  # an address of a real network
                destination.parse(chain, real)

    def test_the_first_payment_to_a_new_ethereum_account_has_enough_gas(self):
        account = self.vault.accounts("swap-" + SWAP)["ethereum"]
        contract = {"ethereum": {"network": "1337", "address": "11" * 20}}
        self.vault.opened = lambda _swap: {"role": "alice", "terms": terms_for(self.me, self.peer, long="ethereum",
                                                                               contracts=contract)}
        paid = self.vault.answer({"op": "gas", "id": SWAP, "chain": "ethereum", "nonce": 0})
        self.assertIn("830493e094" + account, paid["raw"])  # 300,000: Sepolia asks for 207,391
        back = self.vault.answer({"op": "sweep", "id": SWAP, "chain": "ethereum", "nonce": 0, "value": "5"})
        self.assertIn("82520894" + self.vault.accounts("wallet-main")["ethereum"], back["raw"])  # exactly 21,000

    def test_an_open_swap_cannot_change(self):
        self.vault.open(SWAP, "alice", terms_for(self.me, self.peer))
        with self.assertRaises(Fail):
            self.vault.open(SWAP, "alice", terms_for(self.me, self.peer, longAmount=2 * 10**8))

    def test_deposit_pays_the_lock_and_the_user_only(self):
        terms = terms_for(self.me, self.peer)
        self.vault.open(SWAP, "alice", terms)
        done = self.vault.answer({"op": "deposit", "id": SWAP, "coins": [self.coin(5 * 10**8)]})
        raw, lock = bytes.fromhex(done["raw"]), b"\0\x20" + hashlib.sha256(scripts(terms)["long"]).digest()
        self.assertIn((10**8).to_bytes(8, "little") + bytes([len(lock)]) + lock, raw)
        own = self.vault.spk("litecoin")
        self.assertEqual(raw.count(own), 1, "change comes back to the user")
        fee = module.network_fee("litecoin", 1, 2)
        self.assertIn((4 * 10**8 - fee).to_bytes(8, "little") + bytes([len(own)]) + own, raw)

    def test_not_enough_or_too_many_coins(self):
        self.vault.open(SWAP, "alice", terms_for(self.me, self.peer))
        for coins in ([], [self.coin(10**8)], [self.coin(10**8, n) for n in range(1, 63)]):
            with self.assertRaises(Fail):
                self.vault.deposit(SWAP, coins)

    def test_a_node_cannot_lie_about_a_dogecoin_amount(self):
        self.vault.open(SWAP, "bob", terms_for(self.peer, self.me))
        outputs = [(7, b"\x51"), (900 * 10**8, self.vault.spk("dogecoin"))]
        raw = serialize_legacy_tx(1, [{"txid": "11" * 32, "vout": 0, "sequence": 0}], [b"\x01\x02"], outputs, 0)
        self.assertEqual([legacy_output(raw, n) for n in (0, 1)], [7, 900 * 10**8])
        coin = {"txid": dsha(raw)[::-1].hex(), "vout": 1, "value": 900 * 10**8, "raw": raw.hex()}
        self.vault.deposit(SWAP, [coin])
        for lie in ({"value": 600 * 10**8}, {"txid": "22" * 32}, {"vout": 0}, {"raw": raw.hex()[:-2] + "01"}):
            with self.assertRaises(Fail):
                self.vault.deposit(SWAP, [coin | lie])

    def test_child_pays_the_user_with_a_bounded_fee(self):
        good = self.vault.child("litecoin", self.coin(10**8), 5_000)
        self.assertIn(self.vault.spk("litecoin"), bytes.fromhex(good["raw"]))
        for fee, value in ((10**7, 10**8), (0, 10**8), (-5, 10**8), (5_000, 6_000)):
            with self.assertRaises(Fail):
                self.vault.child("litecoin", self.coin(value), fee)

    def test_unknown_operations_are_refused(self):
        for op in ("send", "key", "sign", "seed", "export"):
            with self.assertRaises(Fail):
                self.vault.answer({"op": op})
        for bad in ("../x", "", "AB" * 16, "ab"):
            with self.assertRaises(Fail):
                self.vault.answer({"op": "secret", "id": bad})

    def locked(self, name, password=PASSWORD, code=None):
        root = Path(self.temporary.name) / name
        root.mkdir(mode=0o700)
        box = Locked(root)
        self.addCleanup(forget_keys, root)
        box.answer({"op": "create", "password": password, "code": code})
        return box

    def test_backup_gives_back_the_same_wallet(self):
        first = self.locked("b")
        words = first.answer({"op": "backup", "password": PASSWORD})
        with self.assertRaises(Fail):
            self.locked("c", code=words[:-1] + ("0" if words[-1] != "0" else "1"))
        again = self.locked("d", password="another password", code=words)
        for op in ({"op": "wallet"}, {"op": "secret", "id": SWAP}, {"op": "swap-key", "id": SWAP}):
            self.assertEqual(again.answer(op), first.answer(op))
        with self.assertRaises(Fail):
            again.answer({"op": "create", "password": PASSWORD, "code": words})

    def test_a_locked_vault_answers_nothing_and_leaves_no_key_on_the_disk(self):
        box = self.locked("b")
        seed, wallet = box.vault.seed, box.answer({"op": "wallet"})
        for path in box.root.rglob("*"):
            if path.is_file():
                self.assertNotIn(seed.hex().encode(), path.read_bytes())
                self.assertNotIn(b"PRIVATE", path.read_bytes())
        self.assertTrue(list(memory_directory(box.root).iterdir()))
        again = Locked(box.root)  # after a power cut, with the keys still in memory
        self.assertFalse(memory_directory(box.root).exists())
        self.assertEqual(again.answer({"op": "status"}), {"state": "locked"})
        for op in ("wallet", "swap-key", "open", "deposit", "gas", "sweep", "secret", "child"):
            with self.assertRaisesRegex(Fail, "vault is locked"):
                again.answer({"op": op, "id": SWAP})
        for op in ("unlock", "backup"):
            for wrong in ("", PASSWORD + " ", None, PASSWORD.upper()):
                with self.assertRaisesRegex(Fail, "wrong password"):
                    again.answer({"op": op, "password": wrong})
        with self.assertRaises(Fail):
            again.answer({"op": "create", "password": PASSWORD})
        again.answer({"op": "unlock", "password": PASSWORD})
        self.assertEqual(again.answer({"op": "wallet"}), wallet)

    def test_a_changed_file_or_a_weak_password_is_refused(self):
        for weak in ("", "short", "aaaaaaaaaaaaaaa", None, 1234567890):
            with self.assertRaises(Fail):
                lockbox.close(b"s" * 32, weak)
        box = lockbox.close(b"s" * 32, PASSWORD)
        self.assertEqual(lockbox.open_box(box, PASSWORD), b"s" * 32)
        for change in ({"salt": "00" * 16}, {"nonce": "00" * 12}, {"box": "00" * 48}, {"version": 2},
                       {"scrypt": {"n": 2, "r": 8, "p": 1}}):
            with self.assertRaises(Fail):
                lockbox.open_box(box | change, PASSWORD)

    def test_the_password_can_change_and_the_old_one_stops_working(self):
        box = self.locked("b")
        with self.assertRaises(Fail):
            box.answer({"op": "password", "password": "not this one", "new": "a brand new one"})
        box.answer({"op": "password", "password": PASSWORD, "new": "a brand new one"})
        with self.assertRaises(Fail):
            Locked(box.root).answer({"op": "unlock", "password": PASSWORD})
        Locked(box.root).answer({"op": "unlock", "password": "a brand new one"})

    def test_a_wallet_of_the_first_version_keeps_its_coins_and_loses_its_clear_files(self):
        root = Path(self.temporary.name) / "old"
        (root / "keys").mkdir(mode=0o700, parents=True)
        (root / "keys" / "wallet-litecoin.pem").write_text("clear")
        module.write_json(root / "seed", "17" * 32)
        box = Locked(root)
        self.addCleanup(forget_keys, root)
        self.assertEqual(box.state(), "unprotected")
        with self.assertRaises(Fail):
            box.answer({"op": "wallet"})
        box.answer({"op": "create", "password": PASSWORD})
        self.assertEqual(box.vault.seed, b"\x17" * 32)
        self.assertFalse((root / "keys").exists())
        self.assertNotIn("17" * 32, (root / "seed").read_text())

    def test_stopping_the_program_forgets_the_keys(self):
        for n in range(12):  # an order to stop that arrives at a bad moment must not be lost
            self.stop_once(f"b{n}")

    def stop_once(self, name):
        root = self.locked(name).root
        program = subprocess.Popen([sys.executable, str(APP / "agent" / "vault.py"), str(root)], stdout=subprocess.PIPE)
        self.addCleanup(program.kill)
        program.stdout.readline()
        for _ in range(100):  # "ready" is written just before the socket opens
            try:
                module_ask(root / "vault.sock", {"op": "status"})
                break
            except Fail:
                time.sleep(0.02)
        module_ask(root / "vault.sock", {"op": "unlock", "password": PASSWORD})
        module_ask(root / "vault.sock", {"op": "wallet"})
        self.assertTrue(memory_directory(root).exists())
        program.terminate()
        program.wait(10)
        program.stdout.close()
        self.assertFalse(memory_directory(root).exists())

    def test_a_second_start_leaves_the_open_vault_alone(self):
        root, command = self.locked("twice").root, [sys.executable, str(APP / "agent" / "vault.py")]

        def wait(op, want):
            for _ in range(200):
                try:
                    if module_ask(root / "vault.sock", {"op": "status"})["state"] == want:
                        return module_ask(root / "vault.sock", op) if op else None
                except Fail:
                    pass
                time.sleep(0.02)
            raise AssertionError(f"the vault never became {want}")
        # The first one belongs to a program that will be killed without any warning.
        parent = subprocess.Popen([sys.executable, "-c", "import os,subprocess,sys;"
                                   "subprocess.run(sys.argv[1:], env=os.environ | {'GPUBNB_PARENT': str(os.getpid())})",
                                   *command, str(root)], stdout=subprocess.DEVNULL)
        self.addCleanup(parent.kill)
        wait({"op": "unlock", "password": PASSWORD}, "locked")
        wait({"op": "wallet"}, "ready")
        second = subprocess.Popen([*command, str(root)], stdout=subprocess.PIPE)
        self.addCleanup(second.kill)
        time.sleep(1)
        self.assertTrue(memory_directory(root).exists(), "the second one removed the keys of the first one")
        wait({"op": "wallet"}, "ready")
        parent.kill()
        parent.wait()
        self.assertEqual(second.stdout.readline(), b"ready\n", "the second one takes over once the first one is gone")
        self.assertFalse(memory_directory(root).exists())
        wait(None, "locked")
        second.terminate()
        second.wait(10)
        second.stdout.close()

    def test_files_are_private(self):
        self.vault.open(SWAP, "alice", terms_for(self.me, self.peer))
        for path in self.root.rglob("*"):
            self.assertEqual(path.stat().st_mode & 0o077, 0, path)

    def test_refuses_a_directory_open_to_others(self):
        os.chmod(self.root, 0o755)
        done = subprocess.run([sys.executable, str(APP / "agent" / "vault.py"), str(self.root)], capture_output=True, timeout=20)
        self.assertNotEqual(done.returncode, 0)


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main()
