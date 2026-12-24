#!/usr/bin/env python3
"""Run a whole route on PUBLIC TEST networks: each swap starts with exactly the coin the previous one paid Alice.

    route_runner.py start <directory> <config.json> <plan.json>    check the plan against what this runner offers
    route_runner.py run   <directory> <config.json>                run the legs in turn; run again to resume
    route_runner.py retry <directory> <config.json>                a stopped leg again, if the coin it brings is unspent

plan.json comes from `node asset-exchange/tools/plan-route.mjs <from> <to> <chains at hand>`: the runner never
chooses a route itself. config.json: {"nodes": {chain: node spec as in nodes.json}, "xmr": {"python", "script",
"cwd", "env", "config"}}; "xmr" is needed only for a BTC -> XMR leg (adaptor signatures, through BasicSwap).

Alice is the user and leads every swap with the coin she holds; Bob is the counterparty of each leg. Legs offered:
an HTLC swap of public_swap.py in a direction it offers, and BTC -> XMR after another leg. A route is not atomic:
if a leg does not settle, the route stops there and Alice holds her own coin back (refund) or the coin of the last
settled leg, in her own wallet or test key; nobody else holds it. Coins without any value only.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import public_swap  # noqa: E402
from lab_nodes import Fail, Node, atomic, require  # noqa: E402

HTLC = "HTLC_SECRET_HASH_V1"
ADAPTOR = "ADAPTOR_SIG_XMR_V1"
XMR_MARGIN = 10_000  # sats kept for the fees of the BTC -> XMR leg (moving the coin, then the lock)


def offered(leg: dict) -> str | None:
    """None if this runner can run the leg, else why not."""
    if leg["protocol"] == HTLC:
        try:
            public_swap.blocks("settle", leg["from"], leg["to"])  # Alice locks first, on the coin she holds
        except Fail as error:
            return str(error)
        return None
    if leg["protocol"] == ADAPTOR:
        return None if (leg["from"], leg["to"]) == ("bitcoin", "monero") else "adaptor legs: BTC -> XMR only"
    return f"unknown protocol {leg['protocol']}"


def start(root: Path, config: dict, plan_path: str) -> None:
    saved = json.loads(Path(plan_path).read_text())
    plan = saved["plan"]
    require(plan["kind"] != "NONE", f"no route: {plan.get('reason')}")
    require(not (root / "route.json").exists(), "this directory already holds a route")
    legs = plan["legs"]
    require(len(legs) == 1 or plan.get("policy") == "INDIRECT_HISTORICAL",
            "DIRECT_ONLY: a route through another coin is refused")
    for i, leg in enumerate(legs):
        if i > 0:
            require(leg["from"] == legs[i - 1]["to"], "legs are not chained")
        why = offered(leg)
        require(why is None, f"leg {leg['from']} -> {leg['to']} not offered: {why}")
        require(leg["protocol"] != ADAPTOR or i > 0, "a direct BTC -> XMR swap: use gpubnb_public_xmr_swap.py")
        chains = [leg["from"], leg["to"]]
        require(leg["protocol"] == ADAPTOR or all(c in config["nodes"] for c in chains), f"no node for {chains}")
    require(any(l["protocol"] == ADAPTOR for l in legs) <= ("xmr" in config), "an XMR leg needs the xmr settings")
    root.mkdir(mode=0o700, exist_ok=True)
    route = {"from": saved["from"], "to": saved["to"], "plan": plan,
             "legs": [{**leg, "dir": f"leg{i + 1}-{leg['from']}-{leg['to']}", "state": "pending"}
                      for i, leg in enumerate(legs)]}
    save(root, route)
    print(json.dumps({"route": [saved["from"], *plan["through"], saved["to"]], "atomicEndToEnd": plan["atomicEndToEnd"],
                      "userExposure": plan.get("userExposure")}))


def save(root: Path, route: dict) -> None:
    tmp = root / "route.json.tmp"
    tmp.write_text(json.dumps(route, indent=1))
    os.replace(tmp, root / "route.json")


def last_result(out: Path) -> dict | None:
    lines = [l for l in out.read_text().splitlines() if l.startswith('{"mode"')] if out.exists() else []
    return json.loads(lines[-1]) if lines else None


def htlc_leg(root: Path, config: dict, leg: dict, coin: str | None) -> str | None:
    """Alice's claim on the `to` chain, or None if the swap did not settle."""
    work, out = root / leg["dir"], root / f"{leg['dir']}.out"
    nodes = root / f"{leg['dir']}.nodes.json"
    if not nodes.exists():
        nodes.write_text(json.dumps([config["nodes"][leg["from"]], config["nodes"][leg["to"]]]))
    swap = [sys.executable, "-B", str(HERE / "public_swap.py")]
    if not (work / "mode").exists():
        subprocess.run([*swap, "start", str(work), str(nodes), "settle", leg["from"], *([coin] if coin else [])],
                       check=True, cwd=HERE)
    if last_result(out) is None:
        with open(out, "a") as log:
            subprocess.run([*swap, "run", str(work), str(nodes)], stdout=log, stderr=subprocess.STDOUT, cwd=HERE)
    result = last_result(out)
    if not result or result["result"] != {"alice": "settled", "bob": "settled"}:
        return None
    claims = result["short"]["spends"]
    require(result["short"]["chain"] == leg["to"] and len(claims) == 1, f"one claim of Alice expected: {claims}")
    return claims[0] + ":0"  # her claim pays one output, to herself


def xmr_leg(root: Path, config: dict, leg: dict, coin: str) -> bool:
    x, work = config["xmr"], root / leg["dir"]
    settings = root / f"{leg['dir']}.json"
    if not settings.exists():
        txid, vout = coin.split(":")
        out = Node(config["nodes"]["bitcoin"]).rpc("gettxout", txid, int(vout), True)
        require(out is not None, f"bitcoin: {coin} is not an unspent output")
        amount = (atomic(out["value"]) - XMR_MARGIN) // 1000 * 1000
        require(amount >= 50_000, "the coin brought to the XMR leg is under the BTC minimum")
        settings.write_text(json.dumps({**json.loads(Path(x["config"]).read_text()),
                                        "route": {"from": coin, "amount": amount}}))
    if not (work / "result.json").exists():
        with open(root / f"{leg['dir']}.out", "a") as log:
            subprocess.run([x["python"], "-B", x["script"], str(work), str(settings)], cwd=x["cwd"],
                           env={**os.environ, **x.get("env", {})}, stdout=log, stderr=subprocess.STDOUT)
    if not (work / "result.json").exists():
        return False
    done = json.loads((work / "result.json").read_text()).get("settle", {})
    return done.get("alice") == done.get("bob") == "SWAP_COMPLETED"


def run(root: Path, config: dict) -> int:
    route, coin = json.loads((root / "route.json").read_text()), None
    for i, leg in enumerate(route["legs"]):
        if leg["state"] == "settled":
            coin = leg.get("received")
            continue
        require(leg["state"] == "pending", f"leg {i + 1} is {leg['state']}: the route is over")
        require(i == 0 or coin, "no coin from the previous leg")
        if leg["protocol"] == HTLC:
            received = htlc_leg(root, config, leg, coin)
            ok = received is not None
        else:
            received, ok = None, xmr_leg(root, config, leg, coin)
        leg["state"] = "settled" if ok else "stopped"
        if received:
            leg["received"] = received
        save(root, route)
        print(json.dumps({"leg": i + 1, "from": leg["from"], "to": leg["to"], "state": leg["state"],
                          "received": received}), flush=True)
        if not ok:
            held = route["legs"][i - 1]["to"] if i else route["from"]
            print(json.dumps({"route": "stopped", "aliceHolds": held,
                              "note": "her own coin, refunded or received in the last settled leg"}), flush=True)
            return 1
        coin = received
    print(json.dumps({"route": "settled", "aliceHolds": route["to"]}), flush=True)
    return 0


def retry(root: Path, config: dict) -> None:
    """A leg that stopped without spending the coin it brings (a crash before funding) may start again."""
    route = json.loads((root / "route.json").read_text())
    stopped = [i for i, leg in enumerate(route["legs"]) if leg["state"] == "stopped"]
    require(stopped, "no stopped leg")
    i = stopped[0]
    require(i > 0, "the first leg spends Alice's own coins: start a new route")
    leg, coin = route["legs"][i], route["legs"][i - 1]["received"]
    txid, vout = coin.split(":")
    out = Node(config["nodes"][leg["from"]]).rpc("gettxout", txid, int(vout), True)
    require(out is not None, f"{leg['from']}: {coin} is spent: the leg went on, look at it before anything else")
    n = 1 + sum(1 for p in root.iterdir() if p.name.startswith(f"{leg['dir']}-attempt") and p.is_dir())
    for name in (leg["dir"], f"{leg['dir']}.out"):
        if (root / name).exists():
            os.replace(root / name, root / name.replace(leg["dir"], f"{leg['dir']}-attempt{n}", 1))
    leg["state"] = "pending"
    save(root, route)
    print(json.dumps({"leg": i + 1, "state": "pending", "brings": coin, "attempt": n + 1}), flush=True)


def main() -> int:
    os.umask(0o077)
    command, root, config = sys.argv[1], Path(sys.argv[2]).resolve(), json.loads(Path(sys.argv[3]).read_text())
    if command == "start":
        start(root, config, sys.argv[4])
        return 0
    if command == "retry":
        retry(root, config)
        return 0
    require(command == "run", "start, run or retry")
    return run(root, config)


if __name__ == "__main__":
    sys.exit(main())
