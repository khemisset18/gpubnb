"""The route runner chains the coin of each swap into the next one and stops, without inventing a leg, otherwise."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import swap_engine
from lab_nodes import CHAINS, Fail

LAB_CHECK, LAB_FEES = swap_engine.check_terms, {c: v["fees"] for c, v in CHAINS.items()}
import route_runner  # noqa: E402

swap_engine.check_terms = LAB_CHECK
for _chain, _fees in LAB_FEES.items():
    CHAINS[_chain]["fees"] = _fees

HTLC, ADAPTOR = route_runner.HTLC, route_runner.ADAPTOR
NODES = {c: {"chain": c, "kind": "x"} for c in ("bitcoin", "pearl", "zcash")}
XMR = {"python": "py", "script": "xmr.py", "cwd": ".", "config": None}


def plan(*chains, protocols=None):
    legs = [{"from": a, "to": b, "protocol": (protocols or {}).get((a, b), HTLC), "status": "LAB_TESTED"}
            for a, b in zip(chains, chains[1:])]
    return {"from": chains[0], "to": chains[-1],
            "plan": {"kind": "DIRECT" if len(legs) == 1 else "TWO_LEGS", "atomicEndToEnd": len(legs) == 1,
                     "through": list(chains[1:-1]), "legs": legs}}


class RouteRunnerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "route"
        self.addCleanup(self.tmp.cleanup)

    def start(self, saved, config=None):
        path = Path(self.tmp.name) / "plan.json"
        path.write_text(json.dumps(saved))
        route_runner.start(self.root, config or {"nodes": NODES, "xmr": XMR}, str(path))
        return json.loads((self.root / "route.json").read_text())

    def test_prl_btc_xmr_is_offered(self):
        route = self.start(plan("pearl", "bitcoin", "monero", protocols={("bitcoin", "monero"): ADAPTOR}))
        self.assertEqual([l["dir"] for l in route["legs"]], ["leg1-pearl-bitcoin", "leg2-bitcoin-monero"])
        self.assertTrue(all(l["state"] == "pending" for l in route["legs"]))

    def test_unoffered_legs_are_refused(self):
        cases = [(plan("monero", "bitcoin", "pearl", protocols={("monero", "bitcoin"): ADAPTOR}), "BTC -> XMR only"),
                 (plan("bitcoin", "monero", protocols={("bitcoin", "monero"): ADAPTOR}), "direct BTC -> XMR"),
                 (plan("zcash", "bitcoin"), "not offered"),
                 ({"from": "a", "to": "b", "plan": {"kind": "NONE", "reason": "none", "legs": []}}, "no route")]
        for saved, message in cases:
            with self.subTest(message):
                with self.assertRaisesRegex(Fail, message):
                    self.start(saved)
                self.assertFalse((self.root / "route.json").exists())

    def test_an_xmr_leg_needs_its_settings(self):
        with self.assertRaisesRegex(Fail, "xmr settings"):
            self.start(plan("pearl", "bitcoin", "monero", protocols={("bitcoin", "monero"): ADAPTOR}), {"nodes": NODES})

    def test_each_leg_spends_the_coin_of_the_previous_one(self):
        self.start(plan("zcash", "pearl", "bitcoin"))
        calls = []

        def fake(args, **kwargs):
            calls.append(args)
            work = Path(args[4])
            if args[3] == "start":
                work.mkdir()
                (work / "mode").write_text("settle")
            else:
                leg_to = work.name.split("-")[-1]
                claim = {"pearl": "aa" * 32, "bitcoin": "bb" * 32}[leg_to]
                kwargs["stdout"].write(json.dumps({"mode": "settle", "result": {"alice": "settled", "bob": "settled"},
                                                   "short": {"chain": leg_to, "spends": [claim]}}) + "\n")
            return mock.Mock(returncode=0)
        with mock.patch("route_runner.subprocess.run", side_effect=fake):
            self.assertEqual(route_runner.run(self.root, {"nodes": NODES}), 0)
        starts = [c for c in calls if c[3] == "start"]
        self.assertEqual(len(starts[0]), 8, "the first leg uses Alice's own coins")
        self.assertEqual(starts[1][7:], ["pearl", "aa" * 32 + ":0"], "the second leg spends her PRL claim, led on PRL")
        route = json.loads((self.root / "route.json").read_text())
        self.assertEqual([l["state"] for l in route["legs"]], ["settled", "settled"])
        with mock.patch("route_runner.subprocess.run", side_effect=AssertionError("nothing left to run")):
            self.assertEqual(route_runner.run(self.root, {"nodes": NODES}), 0)

    def test_a_leg_that_does_not_settle_stops_the_route(self):
        self.start(plan("zcash", "pearl", "bitcoin"))

        def fake(args, **kwargs):
            work = Path(args[4])
            if args[3] == "start":
                work.mkdir()
                (work / "mode").write_text("settle")
            else:
                kwargs["stdout"].write(json.dumps({"mode": "settle", "result": {"alice": "refunded", "bob": "refunded"},
                                                   "short": {"chain": "pearl", "spends": []}}) + "\n")
            return mock.Mock(returncode=0)
        with mock.patch("route_runner.subprocess.run", side_effect=fake) as run:
            self.assertEqual(route_runner.run(self.root, {"nodes": NODES}), 1)
            self.assertEqual(run.call_count, 2, "the second leg never starts")
        route = json.loads((self.root / "route.json").read_text())
        self.assertEqual([l["state"] for l in route["legs"]], ["stopped", "pending"])
        with self.assertRaisesRegex(Fail, "route is over"):
            route_runner.run(self.root, {"nodes": NODES})


if __name__ == "__main__":
    unittest.main()
