#!/usr/bin/env python3
"""The guardian on the public test networks, or a second one in the laboratory. Coins without any value.

    watch.py <directory>                  answers on <directory>/hub.sock, for gateway.mjs
    watch.py <directory> <hub.sock>       laboratory: reads the private nodes through the socket of nodes.py
    watch.py <directory> <hub.json>       laboratory, on another computer: through the encrypted link of that file

Several of them can look after the same swap: each has its own directory, identity, packages and coins for the fees.

It keeps the packages of the users (guardian.py: signed payments to their owner, never a key) and reads the chains by
itself, through the same kind of public servers. It has a small Ethereum and Solana account for the network fees."""
from __future__ import annotations

import json
import os
import signal
import socket
import sys
import threading
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, utils

APP = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(APP), str(APP / "agent")]
if Path(sys.argv[0]).name == "watch.py" and len(sys.argv) == 3:  # the speed of the clock, before anything reads it
    if sys.argv[2].endswith(".json"):
        import hublink
        hublink.learn_speed()
    else:
        with socket.socket(socket.AF_UNIX) as s:
            s.connect(sys.argv[2])
            s.sendall(b'{"op": "info"}\n')
            os.environ["LAB_SOLANA_SECONDS"] = str(json.loads(s.makefile("rb").readline())["result"]["speed"])
from common import CHAINS, FAUCET, MODE, PROFILE, TICK, Fail, alone, ask, require, serve  # noqa: E402

import sources  # noqa: E402
import destination  # noqa: E402
import eth_leg  # noqa: E402
import sol_leg  # noqa: E402
from account_terms import ACCOUNT_CHAINS  # noqa: E402
from guardian import FINAL, Courier, Guardian, Presigned, check_package, legs_of, prepare  # noqa: E402
from lab_nodes import bip143_digest, legacy_sighash  # noqa: E402
from taproot import N as SECP256K1_ORDER  # noqa: E402
from watching import NAME, Keeper, oldest  # noqa: E402

KEEP = 60  # seconds an answer about a chain or a balance is used again


class VerifiedRefund(Presigned):
    """Check each stored signature against the exact DOGE or LTC refund being reconstructed."""

    def __init__(self, package):
        super().__init__(package["signed"])
        public = bytes.fromhex(package["terms"][package["party"]])
        self.key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(), public)

    def sign_spend(self, **request):
        signature = super().sign_spend(**request)
        require(signature[-1:] == b"\x01" and request["branch"] == "refund", "invalid refund signature type")
        inputs, script = request["inputs"], request["script"]
        outputs, locktime = request["outputs"], request["locktime"]
        if request["chain"] == "litecoin":
            digest = bip143_digest(2, inputs, 0, script, request["amount"], outputs, locktime)
        else:
            require(request["chain"] == "dogecoin", "unsupported refund chain")
            digest = legacy_sighash(1, inputs, 0, script, outputs, locktime)
        try:
            _, s = utils.decode_dss_signature(signature[:-1])
            require(0 < s <= SECP256K1_ORDER // 2, "nonstandard refund signature")
            self.key.verify(signature[:-1], digest, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        except (ValueError, InvalidSignature) as error:
            raise Fail("invalid refund signature") from error
        return signature


class Watch:
    def __init__(self, root: Path, nodes: dict | None = None):
        self.root, self.nodes, self.stop = root, nodes or sources.open_nodes(), threading.Event()
        self.courier, self.lock = Courier(root / "courier"), threading.Lock()
        self.guards: dict[str, Guardian] = {}
        self.keeper, self.known, self.broken = Keeper(root), {}, {}
        self.troubles = (float("-inf"), {})  # when the networks were last looked at, and what was wrong
        (root / "guards").mkdir(mode=0o700, exist_ok=True)
        for folder in (root / "guards").iterdir():
            if NAME.fullmatch(folder.name) and (folder / "package.json").exists():
                try:
                    self._resume(folder)
                except (Fail, KeyError, TypeError, ValueError, OSError) as error:  # one bad file must not leave the others alone
                    self.broken[folder.name] = str(error)[:200]
                    print(time.strftime("%H:%M:%S"), folder.name, f"unreadable package: {error}"[:300], flush=True)

    def _refund_coverage(self, package: dict) -> bool:
        """Match every configured refund fee to its exact spend, without sending anything."""
        check_package(package)
        own, other = legs_of(package["party"])
        chain = package["terms"][own]
        if chain not in ("dogecoin", "litecoin") or own not in package["points"]:
            return False
        require(own in package["destinations"] and self.nodes[chain], "missing refund destination or node")
        replay = prepare(package["terms"], package["party"], VerifiedRefund(package),
                         {own: self.nodes[chain][0], other: None}, {own: package["points"][own]},
                         {own: bytes.fromhex(package["destinations"][own])})
        require(replay["signed"] and all(replay["signed"].values()), "missing refund signatures")
        return True

    def _resume(self, folder: Path):
        """A previous empty scan is not final once a signed deposit package arrives.
        Also used at startup if interrupted between installation and reopening.
        """
        marker = folder / "over"
        if marker.exists():
            if marker.read_text() != "nothing":
                return
            package = json.loads((folder / "package.json").read_text())
            if not self._refund_coverage(package):
                return
            self._open(folder)
            marker.unlink()
            return
        self._open(folder)

    def _open(self, folder: Path):
        package = json.loads((folder / "package.json").read_text())
        self._refund_coverage(package)
        terms = package["terms"]
        nodes = {leg: self.nodes[terms[leg]] for leg in ("long", "short")}
        self.guards[folder.name] = Guardian(folder, self.courier, nodes=nodes)

    def answer(self, r: dict):
        if r["op"] == "info":
            return {"speed": 1, "profile": PROFILE, **MODE, "watching": len(self.guards),
                    "chains": {}, "courier": self.courier.addresses, "guardian": self.keeper.public,
                    "unreadable": len(self.broken), "trouble": self.said(),
                    # who wants Ethereum or Solana swaps sends the network fees there: the page must be able to say where
                    "fees": {c: {"address": destination.show(c, a), "enough": "no coins" not in self.said().get(c, "")}
                             for c, a in self.courier.addresses.items() if c in self.nodes}}
        require(NAME.fullmatch(r.get("id") or "") is not None, "bad name")
        folder = self.root / "guards" / r["id"]
        if r["op"] == "guard":
            package = r["package"]
            require(all(package["terms"][leg] in self.nodes for leg in ("long", "short")), "unknown chain")
            with self.lock:
                self.keeper.admit(r["id"], folder, r)
                self._refund_coverage(package)
                previous = folder / "package.json"
                if previous.exists() and any(package["terms"][leg] in ("dogecoin", "litecoin")
                                             for leg in ("long", "short")):
                    old = json.loads(previous.read_text())
                    sequence = folder / "number.json"
                    if old != package:
                        require(not sequence.exists() or r["number"] > json.loads(sequence.read_text()),
                                "package number already used")
                        marker = folder / "over"
                        require(not marker.exists() or marker.read_text() == "nothing", "swap already closed")
                        require(isinstance(package.get("points"), dict)
                                and old["points"].keys() <= package["points"].keys(), "missing previous deposit")
                Guardian.install(folder, package)
                self.keeper.admitted(folder, r["number"])
                self._resume(folder)
                self.broken.pop(r["id"], None)
            return {"points": package["points"], "receipt": self.keeper.receipt(r["id"], folder, r.get("nonce"))}
        if r["op"] == "guard-state":
            log = folder / "actions.log"
            return {"known": folder.exists(), "over": (folder / "over").exists(),
                    "receipt": self.keeper.receipt(r["id"], folder, r["nonce"]) if r.get("nonce") else None,
                    "actions": [json.loads(x) for x in log.read_text().splitlines()[-5:]] if log.exists() else []}
        raise Fail("the guardian only keeps packages")

    def look_around(self) -> None:
        try:
            self.troubles = (time.monotonic(), self.trouble())
        except Exception as error:  # pylint: disable=broad-except
            self.troubles = (time.monotonic(), {c: f"{type(error).__name__}: {error}"[:120] for c in self.nodes})

    def _once(self, key, load):
        at, value = self.known.get(key, (float("-inf"), None))
        if time.monotonic() - at > KEEP:
            value = load()
            self.known[key] = (time.monotonic(), value)
        return value

    def _old(self, chain: str) -> bool:
        """No server of this chain knows a recent block. Private networks make one only when somebody needs it."""
        if PROFILE == "lab":
            return False
        ages = []
        for node in self.nodes[chain]:
            try:
                ages.append(time.time() - node.tip_time())
            except (Fail, KeyError, TypeError, ValueError):
                continue
        return not ages or min(ages) > oldest(chain)

    def _poor(self, chain: str) -> bool:
        """The guardian pays the fee itself on Ethereum and Solana: without coins it can only look."""
        dearest = CHAINS[chain]["fees"][-1]
        need = dearest * eth_leg.GAS["claim"] if chain == "ethereum" else sol_leg.fee(dearest)
        for node in self.nodes[chain]:
            try:
                return self.balance(node, chain) < need
            except Fail:
                continue
        return True

    def balance(self, node, chain: str) -> int:
        return sources.Sources._balance(node, self.courier.addresses[chain])  # pylint: disable=protected-access

    def said(self) -> dict:
        """For the wallets that ask before they start something. Only the loop below reads the networks: a connection to a
        public server is not made for several questions at once."""
        at, found = self.troubles
        return found if time.monotonic() - at < 300 else {c: "not looked at for a while" for c in self.nodes}

    def trouble(self) -> dict:
        """The coins this guardian could not look after now."""
        out = {}
        for chain in self.nodes:
            if self._once(("old", chain), lambda c=chain: self._old(c)):
                out[chain] = "no recent block"
            elif chain in ACCOUNT_CHAINS and self._once(("poor", chain), lambda c=chain: self._poor(c)):
                out[chain] = "the guardian has no coins for the network fee"
        return out

    def problem(self, guardian: Guardian) -> str | None:
        """Why this package is not looked after properly at this moment, or None."""
        for side in guardian.side.values():
            if not side.views:
                return f"{side.chain}: no server answers"
            if side.chain in ("dogecoin", "litecoin"):
                # Coverage is permission to risk new funds, not permission to
                # stop recovering old funds. Never acknowledge it from a split
                # or incomplete view, even when a previous round was healthy.
                if (len(side.nodes) < 2 or len(side.views) != len(side.nodes)
                        or not side.agreed or not side.best.get("tipHash")):
                    return f"{side.chain}: observers disagree or are unavailable"
                if any(v["tip"] != side.tip or v["outputs"] != side.best["outputs"]
                       or v["spends"] != side.best["spends"] for v in side.views):
                    return f"{side.chain}: observers disagree on the swap history"
            if self._once(("old", side.chain), lambda c=side.chain: self._old(c)):
                return f"{side.chain}: no recent block"
            if side.chain in ACCOUNT_CHAINS and self._once(("poor", side.chain), lambda c=side.chain: self._poor(c)):
                return f"{side.chain}: the guardian has no coins for the network fee"
        return None

    def round(self):
        self.look_around()
        for key, guardian in list(self.guards.items()):
            try:
                state = guardian.tick()
                problem = ("swap LOST: own deposit claimed, opposite deposit refunded"
                           if state["state"] == "LOST" else self.problem(guardian))
                self.keeper.looked(key, guardian.package, problem, invalidate=state["state"] == "LOST")
            except Exception as error:  # pylint: disable=broad-except
                self.keeper.looked(key, guardian.package, f"{type(error).__name__}: {error}"[:200])
                print(time.strftime("%H:%M:%S"), key, f"{type(error).__name__}: {error}"[:300], flush=True)
                continue
            if state["notes"]:
                print(time.strftime("%H:%M:%S"), key, state["notes"], flush=True)
                with open(guardian.dir / "actions.log", "a") as f:
                    f.write(json.dumps({"at": int(time.time()), "notes": state["notes"]}) + "\n")
            with self.lock:
                if state["state"] in FINAL and self.guards.get(key) is guardian:
                    (guardian.dir / "over").write_text(state["state"])
                    del self.guards[key]


def asker(path: Path):
    if path.suffix != ".json":
        return lambda request: ask(path, request)
    import hublink  # pylint: disable=import-outside-toplevel,redefined-outer-name
    return hublink.Hub(path).node


def laboratory(question) -> dict:
    """The private nodes, seen through nodes.py: the same questions as a wallet, without its keys."""
    from types import SimpleNamespace  # pylint: disable=import-outside-toplevel
    from wallet import CoinNode, account_node  # pylint: disable=import-outside-toplevel
    hub = SimpleNamespace(node=question)
    seen = SimpleNamespace(hub=hub)
    return {c: [(account_node if c in ACCOUNT_CHAINS else CoinNode)(c, n, seen) for n in (0, 1)]
            for c in question({"op": "info"})["chains"]}


def main():
    os.umask(0o077)
    root = Path(sys.argv[1])
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    held = alone(root / "watch.lock")  # noqa: F841  one guardian
    require(PROFILE != "lab" or len(sys.argv) == 3, "laboratory: the socket of nodes.py is needed")
    question = asker(Path(sys.argv[2])) if PROFILE == "lab" else None
    watch = Watch(root, laboratory(question) if PROFILE == "lab" else None)
    if PROFILE == "lab":
        for chain in set(watch.nodes) & set(ACCOUNT_CHAINS):
            if watch.balance(watch.nodes[chain][0], chain) < FAUCET[chain] // 5:
                question({"op": "faucet", "chain": chain, "to": watch.courier.addresses[chain]})
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda *_: watch.stop.set())
    watch.look_around()
    threading.Thread(target=serve, args=(root / "hub.sock", watch.answer), daemon=True).start()
    for chain in sorted(set(watch.courier.addresses) & set(watch.nodes)):
        address = watch.courier.addresses[chain]
        print("fees", chain, destination.show(chain, address), flush=True)
    print("ready", flush=True)
    while not watch.stop.wait(TICK):
        watch.round()


if __name__ == "__main__":
    main()
