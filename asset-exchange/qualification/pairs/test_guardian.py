import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from lab_nodes import CHAINS, EphemeralKey, Fail, DirectSigner, Node  # first: it sets the path of the others
import guardian
from swap_engine import make_terms


class FakeNode(Node):
    def __init__(self, chain, upgrades=None):  # pylint: disable=super-init-not-called
        self.chain, self.cfg, self.upgrades = chain, CHAINS[chain], upgrades or {}

    def rpc(self, method, *_):
        assert method == "getblockchaininfo"
        return {"consensus": {"nextblock": "4dec4df0"}, "upgrades": self.upgrades}


class GuardianTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.alice, self.bob = (EphemeralKey(self.root, n) for n in ("alice", "bob"))
        self.terms = make_terms(long="bitcoin", short="zcash", secret_hash=b"\1" * 32, alice=self.alice.public,
                                bob=self.bob.public, long_height=100, short_height=100, long_blocks=40, short_blocks=100)
        self.nodes = {"long": FakeNode("bitcoin"), "short": FakeNode("zcash")}
        self.points = {"long": ("aa" * 32, 0), "short": ("bb" * 32, 1)}
        self.dest = {"long": b"\0\x14" + b"\2" * 20, "short": b"\0\x14" + b"\3" * 20}

    def package(self, **changes):
        return guardian.prepare(**{"terms": self.terms, "party": "bob", "signer": DirectSigner(self.bob),
                                   "nodes": self.nodes, "points": self.points, "destinations": self.dest} | changes)

    def test_only_the_signed_spend_can_be_built(self):
        package = self.package()
        signer, node = guardian.Presigned(package["signed"]), self.nodes["long"]
        code = guardian.scripts(self.terms)["long"]
        good = {"branch": "claim", "preimage": b"\7" * 32, "fee": CHAINS["bitcoin"]["fees"][0]}
        value, point = self.terms["longAmount"], self.points["long"]
        self.assertIn((b"\7" * 32).hex(), node.spend(code, point, value, self.dest["long"], signer, **good).hex())
        for bad in ({"fee": 299}, {"branch": "refund", "locktime": self.terms["longLock"]}, {"locktime": 5}):
            with self.assertRaisesRegex(Fail, "never signed"):
                node.spend(code, point, value, self.dest["long"], signer, **good | bad)
        with self.assertRaisesRegex(Fail, "never signed"):  # to the guardian's own address
            node.spend(code, point, value, b"\0\x14" + b"\x66" * 20, signer, **good)
        with self.assertRaisesRegex(Fail, "never signed"):  # another deposit
            node.spend(code, ("cc" * 32, 0), value, self.dest["long"], signer, **good)

    def test_the_package_holds_no_secret(self):
        text = json.dumps(self.package(party="alice", signer=DirectSigner(self.alice)))
        self.assertNotIn("PRIVATE", text)
        self.assertEqual(set(json.loads(text)), {"version", "party", "terms", "points", "destinations", "branches", "signed"})

    def test_an_announced_zcash_upgrade_stops_everything(self):
        self.nodes["short"].upgrades = {"77190ad8": {"status": "pending", "activationheight": 220}}
        with self.assertRaisesRegex(Fail, "upgrade"):
            self.package()
        self.nodes["short"].upgrades["77190ad8"]["activationheight"] = 10_000
        self.package()

    def test_a_package_can_be_completed_but_not_swapped(self):
        folder, first = self.root / "guard", self.package(points={"long": self.points["long"]})
        guardian.Guardian.install(folder, first)
        guardian.Guardian.install(folder, self.package())
        other = copy.deepcopy(first)
        other["party"] = "alice"
        with self.assertRaisesRegex(Fail, "another swap"):
            guardian.Guardian.install(folder, other)
        for change in ({"terms": self.terms | {"feeBps": 1}}, {"extra": 1}, {"version": 2}):
            with self.assertRaises(Fail):
                guardian.check_package(first | change)

    def test_offline_refund_after_restart_and_observer_disagreement(self):
        folder = self.root / "restart"
        guardian.Guardian.install(folder, self.package())
        sent = []
        nodes = {leg: [FakeNode(n.chain), FakeNode(n.chain)] for leg, n in self.nodes.items()}
        height = self.terms["shortLock"]
        point = self.points["short"]
        views = []
        for leg, group in nodes.items():
            for node in group:
                view = {"tip": height, "tipHash": "block", "outputs": {}, "spends": {}}
                if leg == "short":
                    view["outputs"][point] = {"value": self.terms["shortAmount"], "height": 101}
                    views.append(view)
                node.scan = lambda *_args, current=view: current
                node.send = lambda raw: sent.append(raw) or "accepted"

        def restart():
            return guardian.Guardian(folder, None, nodes=nodes, patience=1)

        views[0]["outputs"].clear()
        self.assertEqual(restart().tick()["state"], "watching")
        views[0]["outputs"] = views[1]["outputs"].copy()
        self.assertEqual(restart().tick()["state"], "watching")
        self.assertEqual(sent, [])
        for view in views:
            view["tip"] += 1
        self.assertEqual(restart().tick()["state"], "watching")
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0], sent[1])
        for view in views:
            view["tip"] += guardian.final_conf("zcash")
        paid = {"txid": "test-refund", "height": height + 1, "pushes": []}
        views[0]["spends"][point] = paid
        self.assertEqual(restart().tick()["state"], "watching")
        views[1]["spends"][point] = paid | {"txid": "different"}
        self.assertEqual(restart().tick()["state"], "watching")
        views[1]["spends"][point] = paid
        self.assertEqual(restart().tick()["state"], "refunded")
        self.assertEqual(len(sent), 2)

    def test_offline_claim_after_restart_and_mixed_outcomes(self):
        # The short deposit is claimed while Bob is offline. His guardian must
        # remember it after restart, and distinguish a claim from a refund.
        secret = b"trial-fixture".ljust(32, b".")
        self.terms["secretHash"] = hashlib.sha256(secret).hexdigest()
        folder = self.root / "offline-claim"
        guardian.Guardian.install(folder, self.package())
        nodes, views, sent = {}, {}, []
        for leg, base in self.nodes.items():
            nodes[leg], views[leg] = [], []
            for _ in range(2):
                node = FakeNode(base.chain)
                view = {"tip": 110, "tipHash": "test-block",
                        "outputs": {self.points[leg]: {"value": self.terms[leg + "Amount"], "height": 101}},
                        "spends": {}}
                node.scan = lambda *_args, current=view: current
                node.send = lambda raw, chain=base.chain: sent.append((chain, raw)) or "accepted"
                nodes[leg].append(node)
                views[leg].append(view)

        def tick():
            return guardian.Guardian(folder, None, nodes=nodes, patience=1).tick()

        own, other = self.points["short"], self.points["long"]
        short_claim = {"txid": "short-claim", "height": 104, "pushes": [secret]}
        for v in views["short"]:
            v["spends"][own] = short_claim
        self.assertTrue(tick()["secretSeen"])
        # The observer temporarily loses the transaction after the restart.
        for v in views["short"]:
            v["spends"].clear()
        for v in views["long"]:
            v["tip"] += 1
        self.assertEqual(tick()["state"], "watching")
        self.assertTrue(sent)
        self.assertTrue(all(chain == "bitcoin" for chain, _ in sent))

        for v in views["short"]:
            v["tip"] = 160
            v["spends"][own] = short_claim
        for v in views["long"]:
            v["tip"] = 160
            v["spends"][other] = {"txid": "long-refund", "height": 141, "pushes": []}
        self.assertEqual(tick()["state"], "LOST")
        self.assertNotIn("LOST", guardian.FINAL)
        views["long"][0]["spends"][other] = {"txid": "long-claim", "height": 112, "pushes": [secret]}
        self.assertEqual(tick()["state"], "watching")
        views["long"][1]["spends"][other] = {"txid": "long-claim", "height": 112, "pushes": []}
        self.assertEqual(tick()["state"], "watching")
        views["long"][1]["spends"][other]["pushes"] = [secret]
        self.assertEqual(tick()["state"], "settled")

    def test_doge_ltc_refunds_without_wallet_in_both_directions(self):
        from electrum_node import read_transaction
        for long, short in (("dogecoin", "litecoin"), ("litecoin", "dogecoin")):
            for party in ("alice", "bob"):
                with self.subTest(long=long, party=party):
                    self.check_offline_return(long, short, party, read_transaction)

    def check_offline_return(self, long, short, party, decode):
        terms = make_terms(long=long, short=short, secret_hash=b"\1" * 32,
                           alice=self.alice.public, bob=self.bob.public, long_height=100,
                           short_height=100, long_blocks=400, short_blocks=40)
        leg, _ = guardian.legs_of(party)
        chain = terms[leg]
        point = self.points[leg]
        lock = terms[leg + "Lock"]
        bases = {"long": FakeNode(long), "short": FakeNode(short)}
        dest = {k: (b"\x76\xa9\x14" + b"\x42" * 20 + b"\x88\xac" if n.chain == "dogecoin"
                    else b"\x00\x14" + b"\x43" * 20) for k, n in bases.items()}
        folder = self.root / (long + party)
        package = guardian.prepare(terms, party, DirectSigner(getattr(self, party)), bases, self.points, dest)
        guardian.Guardian.install(folder, package)
        nodes, views, sent = {}, [], []
        for k, base in bases.items():
            nodes[k] = []
            for _ in range(2):
                node = FakeNode(base.chain)
                view = {"tip": lock - 1, "tipHash": "same", "outputs": {}, "spends": {}}
                if k == leg:
                    view["outputs"][point] = {"height": 101, "value": terms[k + "Amount"]}
                    views.append(view)
                node.scan = lambda *args, v=view: v
                node.send = lambda raw, c=base.chain: sent.append((c, raw)) or "accepted"
                nodes[k].append(node)

        def restart():
            return guardian.Guardian(folder, None, nodes=nodes, patience=1).tick()["state"]

        self.assertEqual(restart(), "watching")
        for v in views:
            v["tip"] = lock
        self.assertEqual(restart(), "watching")
        self.assertFalse(sent)
        for v in views:
            v["tip"] += 1
        self.assertEqual(restart(), "watching")
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0], sent[1])
        self.assertEqual(sent[0][0], chain)
        tx = decode(sent[0][1])
        self.assertEqual(int.from_bytes(sent[0][1][-4:], "little"), lock)
        self.assertEqual([(i["txid"], i["vout"]) for i in tx["vin"]], [point])
        self.assertEqual([o["spk"] for o in tx["vout"]], [dest[leg].hex()])
        self.assertIn(terms[leg + "Amount"] - tx["vout"][0]["value"], CHAINS[chain]["fees"])
        paid = {"txid": tx["txid"], "height": lock + 2, "pushes": []}
        for v in views:
            v["tip"] = lock + 3 + guardian.final_conf(chain)
            v["spends"][point] = paid
        views[1]["tipHash"] = "fork"
        self.assertEqual(restart(), "watching")
        views[1]["tipHash"] = "same"
        views[1]["spends"][point] = paid | {"height": lock + 3}
        self.assertEqual(restart(), "watching")
        views[1]["spends"][point] = paid
        views[1]["outputs"][point]["height"] = 102
        self.assertEqual(restart(), "watching")
        views[1]["outputs"][point]["height"] = 101
        duplicate = ("dd" * 32, 2)
        views[1]["outputs"][duplicate] = dict(views[1]["outputs"][point])
        self.assertEqual(restart(), "watching")
        del views[1]["outputs"][duplicate]
        saved = [v["outputs"].pop(point) for v in views]
        for group in nodes.values():
            for node in group:
                node.scan()["tip"] = max(terms["longLock"], terms["shortLock"]) + 100
        self.assertEqual(restart(), "watching")
        for view, output in zip(views, saved):
            view["outputs"][point] = output
        self.assertEqual(restart(), "refunded")
        self.assertEqual(len(sent), 2)

    def test_a_courier_never_deposits(self):
        with self.assertRaisesRegex(Fail, "never deposits"):
            guardian.Courier(self.root / "courier").build(None, b"", "lock", 1, b"")


if __name__ == "__main__":
    unittest.main()
