#!/usr/bin/env python3
"""Watchtower for one party of an HTLC swap: it finishes the swap when that party is absent. It holds no user key.

Why: once Alice has claimed, Bob must claim before the end of the long time-lock. Offline until then, he loses his coins.
A warning does not protect him. So before he locks anything, he hands over his claim and his refund, already signed:

  * signatures cover the coin spent, every output and the time-lock, not the secret. The guardian adds the secret when
    the chain shows it. The outputs pay the party's own address: the guardian can broadcast or stay silent, nothing else;
  * the secret itself is never given to the guardian: Alice's package only works once she has revealed it herself;
  * Ethereum and Solana need no signature at all: both contracts let anybody trigger the payment, to the address of the
    terms. The guardian pays the network fee with its own small account.

It uses the same view of the chains as the engine (swap_engine.Side) and acts only if the party did not do it first.

What it does not cover, and why several guardians are better than one: a guardian that is off or silent; a deposit that
returns under another transaction id after a reorganisation (the party must then come back and sign again); on Zcash, a
network upgrade during the swap, so prepare() refuses to start when one is announced. On Litecoin a claim already sent
with too low a fee cannot be replaced by the guardian.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path

from lab_nodes import EphemeralKey, Fail, FileKey, open_node, require  # first: it sets the path of the others
import eth_leg
import sol_leg
from account_terms import ACCOUNT_CHAINS
from signer_service import SolanaKey
from swap_engine import BUMP_AFTER, Side, check_terms, final_conf, scripts

FINAL = ("settled", "refunded", "nothing")


def request_id(request: dict) -> str:
    """One number for one exact spend: change a satoshi, an address or a height and it is another one."""
    clean = {k: v.hex() if isinstance(v, bytes) else v for k, v in request.items()}
    clean["outputs"] = [[v, s.hex()] for v, s in request["outputs"]]
    return hashlib.sha256(json.dumps(clean, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


class Recorder:
    """The party's signer, keeping a copy of each signature it gives."""

    def __init__(self, signer):
        self.signer, self.signed = signer, {}

    def sign_spend(self, **request) -> bytes:
        sig = self.signer.sign_spend(**request)
        self.signed[request_id(request)] = sig.hex()
        return sig


class Presigned:
    """The guardian's side: replays a signature it was given. Any other spend is impossible."""

    def __init__(self, signed: dict):
        self.signed = signed

    def sign_spend(self, **request) -> bytes:
        sig = self.signed.get(request_id(request))
        if sig is None:
            raise Fail("this spend was never signed by its owner")
        return bytes.fromhex(sig)


def legs_of(party: str) -> tuple[str, str]:
    """(leg this party locks, leg this party claims)"""
    return ("long", "short") if party == "alice" else ("short", "long")


def upgrade_ahead(node, until: int) -> bool:
    """Zcash: a signature is only valid for the rules in force when it was made."""
    if node.chain != "zcash":
        return False
    info = node.rpc("getblockchaininfo")
    return any(u["status"] != "active" and u["activationheight"] <= until + 100
               for u in (info.get("upgrades") or {}).values())


def prepare(terms: dict, party: str, signer, nodes: dict, points: dict, destinations: dict) -> dict:
    """Package for the guardian. points: {leg: (txid, vout)} of the locks known so far; call again when one appears.

    destinations: {leg: scriptPubKey} of this party. The signer applies its own policy, as for any other spend."""
    check_terms(terms)
    own, other = legs_of(party)
    recorder, code, branches = Recorder(signer), scripts(terms), {}
    for leg, branch in ((own, "refund"), (other, "claim")):
        node, point = nodes[leg], points.get(leg)
        if terms[leg] in ACCOUNT_CHAINS or point is None:
            continue
        require(not upgrade_ahead(node, terms["longLock"] if leg == "long" else terms["shortLock"]),
                f"{node.chain}: a network upgrade is announced during this swap")
        if node.chain == "zcash":
            branches[leg] = node.next_branch()
        for fee in node.cfg["fees"]:
            node.spend(code[leg], tuple(point), terms[leg + "Amount"], destinations[leg], recorder, branch=branch,
                       preimage=bytes(32), fee=fee, locktime=terms[leg + "Lock"] if branch == "refund" else 0,
                       consensus_branch=branches.get(leg))
    return {"version": 1, "party": party, "terms": terms, "points": {k: list(v) for k, v in points.items()},
            "destinations": {k: v.hex() for k, v in destinations.items() if terms[k] not in ACCOUNT_CHAINS},
            "branches": branches, "signed": recorder.signed}


def check_package(package: dict) -> dict:
    require(isinstance(package, dict) and set(package) == {
        "version", "party", "terms", "points", "destinations", "branches", "signed"}, "unknown package")
    require(package["version"] == 1 and package["party"] in ("alice", "bob"), "unknown package")
    check_terms(package["terms"])
    for leg, point in package["points"].items():
        require(leg in ("long", "short") and len(point) == 2 and isinstance(point[1], int), "invalid point")
    require(len(package["signed"]) <= 16 and all(len(bytes.fromhex(s)) <= 80 for s in package["signed"].values()),
            "invalid signatures")
    for spk in package["destinations"].values():
        bytes.fromhex(spk)
    return package


class Courier:
    """The guardian's own Ethereum and Solana account. It only ever calls claim and refund, and pays the fee."""

    def __init__(self, directory: Path):
        directory.mkdir(mode=0o700, exist_ok=True)
        fresh = not (directory / "key.pem").exists()
        self.key = EphemeralKey(directory, "key") if fresh else FileKey(directory / "key.pem")
        self.solana = SolanaKey(directory / "ed25519.pem", create=not (directory / "ed25519.pem").exists())

    @property
    def addresses(self) -> dict:
        return {"ethereum": eth_leg.address(self.key.public), "solana": self.solana.public.hex()}

    def build(self, node, script: bytes, action: str, price: int, preimage: bytes) -> bytes:
        require(action in ("claim", "refund"), "a courier never deposits")
        if node.chain == "ethereum":
            nonce = int(node.rpc("eth_getTransactionCount", "0x" + self.addresses["ethereum"], "latest"), 16)
            tx = eth_leg.fields(script, action, nonce, price, preimage)
            return eth_leg.signed(tx, self.key.sign(eth_leg.digest(tx))[:-1], self.key.public)[1]
        blockhash = sol_leg.unb58(node.rpc("getLatestBlockhash", {"commitment": "confirmed"})["value"]["blockhash"])
        text = sol_leg.build(script, action, self.solana.public, blockhash, price, preimage)
        return b"\1" + self.solana.sign(text) + text


def _durable_json(path: Path, data: dict) -> None:
    temporary = path.with_suffix(".tmp")
    with open(temporary, "w") as f:
        json.dump(data, f)
        f.flush()
        os.fsync(f.fileno())
    temporary.replace(path)
    parent = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(parent)
    finally:
        os.close(parent)


class Guardian:
    """One package. State on disk, so that a killed guardian goes on where it was."""

    def __init__(self, directory: Path, courier: Courier | None, *, nodes: dict | None = None, specs: dict | None = None,
                 patience: int = BUMP_AFTER):
        self.dir, self.courier, self.patience = Path(directory), courier, patience
        self.package = check_package(json.loads((self.dir / "package.json").read_text()))
        self.terms, self.party = self.package["terms"], self.package["party"]
        nodes = nodes or {leg: [open_node(s) for s in specs[leg]] for leg in ("long", "short")}
        code = scripts(self.terms)
        self.side = {leg: Side(nodes[leg], code[leg], self.terms[leg + "Amount"], self.terms[leg + "Start"])
                     for leg in ("long", "short")}
        self.own, self.other = legs_of(self.party)
        self.signer, self.state_file = Presigned(self.package["signed"]), self.dir / "state.json"
        self.state = json.loads(self.state_file.read_text()) if self.state_file.exists() else {}
        self.saved_state = deepcopy(self.state)

    @staticmethod
    def install(directory: Path, package: dict) -> None:
        """Write, or replace by a more complete one for the same swap and party."""
        check_package(package)
        directory.mkdir(mode=0o700, exist_ok=True)
        path = directory / "package.json"
        if path.exists():
            old = json.loads(path.read_text())
            require(old["terms"] == package["terms"] and old["party"] == package["party"], "package of another swap")
        _durable_json(path, package)

    def _save(self) -> None:
        if self.state != self.saved_state:
            _durable_json(self.state_file, self.state)
            self.saved_state = deepcopy(self.state)

    def _secret(self) -> bytes | None:
        if "secret" in self.state:
            return bytes.fromhex(self.state["secret"])
        for side in self.side.values():
            for view in side.views:
                for spend in view["spends"].values():
                    for p in spend["pushes"]:
                        if len(p) == 32 and hashlib.sha256(p).hexdigest() == self.terms["secretHash"]:
                            self.state["secret"] = p.hex()
                            self._save()
                            return p
        return None

    def _due(self, leg: str, branch: str, side: Side) -> int | None:
        """How long the party has had to do it alone, in patience steps; None: leave it more time."""
        first = self.state.setdefault("since", {}).setdefault(f"{branch}-{leg}", side.tip)
        left = self.terms[leg + "Lock"] - side.tip
        step = max(1, self.patience if side.chain != "solana" else side.cfg["bumpAfter"])
        waited = max(0, side.tip - first) // step
        if branch == "claim" and left <= 2 * side.margin:
            return max(1, waited)  # no time left to be polite
        return waited or None

    def _act(self, leg: str, branch: str, secret: bytes = b"") -> str | None:
        side = self.side[leg]
        point = side.lock()
        if point is None or not side.live:
            return None
        spend = side.spend_of(point)
        if spend and spend["height"] is not None:
            return None
        waited = self._due(leg, branch, side)
        if waited is None:
            return None
        fees, node, code = side.cfg["fees"], side.live[0], scripts(self.terms)[leg]
        # No replacement possible on this chain: the best fee at once. Otherwise climb, one step at a time.
        levels = range(min(waited - 1, len(fees) - 1), len(fees)) if side.cfg["bump"] == "rbf" else [len(fees) - 1]
        note = None
        for level in levels:
            try:
                if side.is_account:
                    require(self.courier is not None, "no courier account")
                    raw = self.courier.build(node, code, branch, fees[level], secret)
                else:
                    require(list(point) == self.package["points"].get(leg), "deposit not covered by the package")
                    raw = node.spend(code, point, side.amount, bytes.fromhex(self.package["destinations"][leg]),
                                     self.signer, branch=branch, preimage=secret, fee=fees[level],
                                     locktime=self.terms[leg + "Lock"] if branch == "refund" else 0,
                                     consensus_branch=self.package["branches"].get(leg))
                result = side.send(raw)
            except (Fail, ValueError) as error:
                note = f"{branch} {leg}: {error}"
                break
            note = f"{branch} {leg} level {level}: {result}"
            if result["ok"]:
                break
        return note

    def tick(self) -> dict:
        for side in self.side.values():
            side.look()
        notes, secret = [], self._secret()
        own, other = self.side[self.own], self.side[self.other]
        if secret and other.views:
            notes.append(self._act(self.other, "claim", secret))
        if own.views and own.tip >= self.terms[self.own + "Lock"]:
            notes.append(self._act(self.own, "refund"))
        self._save()
        return {"party": self.party, "state": self._state(own, other), "secretSeen": secret is not None,
                "notes": [n for n in notes if n]}

    def _state(self, own: Side, other: Side) -> str:
        def claimed(spend):
            return any(len(p) == 32 and hashlib.sha256(p).hexdigest() == self.terms["secretHash"]
                       for p in spend["pushes"])

        def closed(side):
            point = side.lock()
            spend = side.spend_of(point) if point else None
            # A final state stops the watch. Keep monitoring until every configured
            # observer independently confirms the same spend at final depth.
            if not spend or not spend.get("txid") or len(side.views) != len(side.nodes):
                return False
            # UTXO observers can report the same transaction on competing
            # forks. Keep watching until the funding output, inclusion height
            # and current tip agree. This never delays the refund broadcast.
            paired = side.chain in ("dogecoin", "litecoin")
            leg = self.own if side is own else self.other
            if paired and (not side.agreed or not side.best.get("tipHash")
                           or list(point) != self.package["points"].get(leg)):
                return False
            funding = side.best["outputs"][point]
            if paired and (funding.get("height") is None or spend.get("height") is None
                           or spend["height"] < funding["height"]):
                return False
            for view in side.views:
                seen = view["spends"].get(point)
                if paired and (not seen or seen.get("height") != spend.get("height")
                               or view["outputs"].get(point, {}).get("value") != side.amount
                               or view["outputs"].get(point, {}).get("height") != funding["height"]
                               or sum(o["value"] == side.amount for o in view["outputs"].values()) != 1):
                    return False
                if (not seen or seen.get("txid") != spend["txid"] or claimed(seen) != claimed(spend)
                        or side.conf(view, seen["height"]) < final_conf(side.chain)):
                    return False
            return True

        if not (own.views and other.views):
            return "watching"
        mine, theirs = own.lock(), other.lock()
        if mine is None:
            # Losing sight of a known outpoint is not proof that no deposit was
            # made. Keep the saved package across outages and reorganisations.
            if own.chain in ("dogecoin", "litecoin") and (
                    self.own in self.package["points"] or not own.agreed or not own.best.get("tipHash")):
                return "watching"
            over = all(len(side.views) == len(side.nodes) and
                       all(v["tip"] >= self.terms[leg + "Lock"] for v in side.views)
                       for leg, side in ((self.own, own), (self.other, other)))
            # The best observer may have missed our deposit. The other party's
            # deposit alone does not require us to keep watching forever.
            over = over and not any(v["outputs"] for v in own.views)
            return "nothing" if over else "watching"
        if not closed(own):
            return "watching"
        if not claimed(own.spend_of(mine)):
            return "refunded"
        if not theirs or not closed(other):
            return "watching"
        # Mirror Engine.state(). An opposite-leg refund is not a successful
        # exchange. Keep observing this exceptional outcome across restarts.
        return "settled" if claimed(other.spend_of(theirs)) else "LOST"
