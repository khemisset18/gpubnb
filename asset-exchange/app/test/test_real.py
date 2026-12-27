#!/usr/bin/env python3
"""The profile of real coins, without any network and without any coin. python3 test/test_real.py"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.update(GPUBNB_NETWORKS="main-private", GPUBNB_REAL_FUNDS="I-accept-to-lose-them")
APP = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(APP), str(APP / "agent"), str(APP / "hub")]
import common  # noqa: E402
from common import CHAINS, Fail  # noqa: E402
import destination  # noqa: E402
import safety  # noqa: E402
import sources  # noqa: E402
import swap_engine  # noqa: E402
import vault  # noqa: E402
import wallet as wallets  # noqa: E402
from watch import Watch  # noqa: E402

COINS = ("bitcoin", "litecoin", "dogecoin", "bitcoin-cash")
# Published examples: BIP 173, BIP 350, the CashAddr specification, and well known addresses. None belongs to us.
GOOD = {"bitcoin": ["bc1qw508d6qejxtdg4y5r3zarvary0c5xw7kv8f3t4", "BC1QW508D6QEJXTDG4Y5R3ZARVARY0C5XW7KV8F3T4",
                    "bc1p0xlxvlhemja6c4dqv22uapctqupfhlxm9h8z3k2e72q4k9hcz7vqzk5jj0"],
        "bitcoin-cash": ["bitcoincash:qpm2qsznhks23z7629mms6s4cwef74vcwvy22gdx6a", "qpm2qsznhks23z7629mms6s4cwef74vcwvy22gdx6a",
                         "bitcoincash:ppm2qsznhks23z7629mms6s4cwef74vcwvn0h829pq"],
        "dogecoin": ["DH5yaieqoZN36fDVciNyRueRGvGLR3mr7L"], "litecoin": []}
TEST_ONES = {"bitcoin": "tb1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx", "litecoin": "rltc1qw508d6qejxtdg4y5r3zarvary0c5xw7kxpjzsx",
             "bitcoin-cash": "bchtest:qpm2qsznhks23z7629mms6s4cwef74vcwvqcw003ap", "dogecoin": "nXgWFW8ndGrdwPWgsCVkFdcQNwzZYuGUqR"}


class RealTest(unittest.TestCase):
    def terms(self, long="litecoin", short="dogecoin", plan="rapide", **changes):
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

    def test_the_user_must_have_accepted(self):
        for value in (None, "", "yes", "1", "i-accept-to-lose-them"):
            env = {k: v for k, v in os.environ.items() if k != "GPUBNB_REAL_FUNDS"} | ({} if value is None else {"GPUBNB_REAL_FUNDS": value})
            done = subprocess.run([sys.executable, "-B", "-c", "import common"], cwd=APP, capture_output=True, timeout=20, env=env)
            self.assertNotEqual(done.returncode, 0, value)

    def test_the_default_is_never_real(self):
        env = {k: v for k, v in os.environ.items() if k != "GPUBNB_NETWORKS"}  # even with the consent still set
        done = subprocess.run([sys.executable, "-B", "-c", "import common; print(common.PROFILE, common.REAL, common.MODE)"], cwd=APP,
                              capture_output=True, text=True, timeout=20, env=env)
        self.assertEqual(done.stdout.strip(), "lab False {'mode': 'TEST', 'realFunds': False}")

    def test_it_says_that_the_money_is_real(self):
        self.assertEqual(common.MODE, {"mode": "REAL", "realFunds": True})
        with tempfile.TemporaryDirectory() as directory:
            info = Watch(Path(directory)).answer({"op": "info"})
            self.assertEqual((info["profile"], info["mode"], info["realFunds"]), ("main-private", "REAL", True))

    def test_every_direction_and_plan_gives_safe_terms(self):
        for long in COINS:
            for short in COINS:
                for plan in common.PLANS if long != short else ():
                    t = self.terms(long, short, plan)
                    swap_engine.check_terms(t)
                    left = (t["shortLock"] - 2000) * CHAINS[short]["seconds"]
                    self.assertGreater((t["longLock"] - 1000) * CHAINS[long]["seconds"], left * 3)

    def test_the_amounts_are_capped_everywhere_even_in_the_vault(self):
        for change in ({"longAmount": common.MAXIMUM["litecoin"] + 1}, {"longAmount": common.MINIMUM["litecoin"] - 1},
                       {"shortAmount": common.MAXIMUM["dogecoin"] + 1}, {"shortAmount": 0}):
            with self.assertRaisesRegex(Fail, "outside the limits"):
                swap_engine.check_terms(self.terms(**change))
        self.assertIs(vault.check_terms, swap_engine.check_terms)
        self.assertIs(wallets.check_terms, swap_engine.check_terms)

    def test_terms_of_another_network_or_coin_are_refused(self):
        for change in ({"network": "regtest"}, {"network": "public-test"}, {"network": "mainnet"}, {"feeBps": 1}, {"long": "zcash"},
                       {"long": "monero"}, {"short": "ethereum"}):
            with self.assertRaises((Fail, KeyError), msg=str(change)):
                swap_engine.check_terms(self.terms() | change)

    def test_the_smallest_amount_survives_the_dearest_fee(self):
        for chain in COINS:
            self.assertGreater(common.MINIMUM[chain] - CHAINS[chain]["fees"][-1], vault.DUST[chain], chain)
            self.assertLessEqual(CHAINS[chain]["fees"][-1] * 3, common.MINIMUM[chain], chain)

    def test_two_different_companies_answer_for_each_coin(self):
        nodes = sources.open_nodes()
        self.assertEqual(set(nodes), set(COINS))
        for chain, (first, second) in nodes.items():
            owner = [".".join(n.host.split(".")[-2:]) for n in (first, second)]
            self.assertNotEqual(*owner, chain)
            self.assertTrue(all(n.spec["url"].startswith("ssl://") for n in (first, second)))

    def test_addresses_of_real_networks_only(self):
        for chain, addresses in GOOD.items():
            for text in addresses:
                spk = destination.parse(chain, text)
                self.assertEqual(destination.show(chain, spk.hex()).split(":")[-1].lower(), text.split(":")[-1].lower())
        for chain, text in TEST_ONES.items():
            with self.assertRaises(Fail, msg=chain):
                destination.parse(chain, text)
        for chain, addresses in GOOD.items():
            for other in COINS:
                for text in addresses if other != chain else ():
                    with self.assertRaises(Fail, msg=f"{text} as {other}"):
                        destination.parse(other, text)

    def test_the_wallet_shows_addresses_it_reads_back(self):
        start = {"bitcoin": "bc1q", "litecoin": "ltc1q", "dogecoin": "D", "bitcoin-cash": "bitcoincash:q"}
        for chain in COINS:
            spk = vault.own_spk(chain, vault.CoinKey(7).public)
            text = destination.show(chain, spk.hex())
            self.assertTrue(text.startswith(start[chain]), text)
            self.assertEqual(destination.parse(chain, text), spk)

    def test_a_typing_error_is_refused(self):
        for chain, addresses in GOOD.items():
            for text in addresses:
                for i in range(len(text) - 8, len(text)):
                    with self.assertRaises(Fail):
                        destination.parse(chain, text[:i] + ("q" if text[i].lower() != "q" else "p") + text[i + 1:])

    def test_nothing_new_when_the_fees_are_too_high(self):
        for chain in COINS:
            found = safety.Safety(Path(tempfile.mkdtemp()) / "s.json")
            now = {"fee": CHAINS[chain]["fees"][-1] // 2 + 1}
            ask = lambda r, now=now: {"height": 100, "hash-at": "aa", "fee-now": now["fee"]}[r["op"]]
            found.look_at_chain(chain, ask, lambda _n: None)
            self.assertIn("fees", found.live[chain], chain)

    def test_no_faucet_and_no_account_chain(self):
        self.assertEqual((common.FAUCET, common.GAS, common.CONTRACTS), ({}, {}, {}))


if __name__ == "__main__":
    os.umask(0o077)
    unittest.main()
