#!/usr/bin/env python3
"""Crash-safe engine of one direct PRL/XMR or ZEC/XMR swap, for ONE party (laboratory networks only).

    xmr_direct_engine.py tick <directory>     one tick; prints the state as JSON

The protocol is described in prl_xmr_lab.py, what differs between coins in xmr_suites.py. "The coin" is PRL or ZEC;
Alice holds it and always locks first, whoever opened the offer. Here each party is its own program, with its own secrets, journal,
Monero wallet and mailbox. Like swap_engine.py, a tick looks at the chains and does what is needed now, so that
killing it anywhere and starting it again is always safe:

  * a coin lock, an XMR payment and every message are journalled (fsync) before they leave: a restart sends the
    same bytes again. An XMR payment is never built twice, so Bob can never pay twice;
  * the four coin transactions have identifiers known in advance: the engine recognises them on chain by name;
  * a message is verified before it is used, and the verified copy is journalled: later changes are ignored;
  * both parties sign the four transactions together before any money moves: the claim pays Bob and is signed last,
    so an address changed on the way would otherwise only show once both sides have paid;
  * NEW exposure (either lock, Alice's release, Bob's first claim) needs every coin observer to agree on the tip and
    enough blocks before the refund opens. Getting one's own money back needs one working node only, and an
    outage of Monero never holds back an action on the coin.

Alice waits for a buried refund before she recovers, because recovering reveals her XMR share.
Directory: terms.json, secrets.json, runtime.json, journal.jsonl. NOT AUDITED, laboratory keys only.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

from coincurve.keys import PrivateKey  # noqa: E402
from lab_nodes import Fail, Node, RpcError, Unreachable, require  # noqa: E402
from prl_xmr_lab import Monero, Party  # noqa: E402
from swap_engine import Journal, crash_point  # noqa: E402
from xmr_suites import SUITES  # noqa: E402

LOCK_CONF = 2      # confirmations of Alice's lock before Bob pays XMR
BURIED = 3         # confirmations before a coin transaction is treated as final
XMR_CONF = 10      # Monero's own spending lock
LOCK_MARGIN = 12    # blocks left before the refund when Bob pays: XMR maturity, then release and claim
RELEASE_MARGIN = 6  # ... when Alice hands over her claim signature
CLAIM_MARGIN = 3    # ... when Bob first publishes the claim, which reveals his share


def check_terms(t: dict) -> None:
    require(t["version"] == 1 and t["network"] == "regtest" and t["pair"] in SUITES, "laboratory terms only")
    require(t["feeBps"] == 0, "GPUbnb takes no commission: terms with a fee are refused")
    suite = SUITES[t["pair"]]
    # An absolute delay also runs while the messages are exchanged and the lock is being mined.
    setup = 8 if suite.absolute else 0
    require(t["t1"] >= max(17, LOCK_CONF + LOCK_MARGIN + 2) + setup and t["t2"] >= 17, "delays too short")
    require(t["amount"] > 10 * suite.fee and t["xmr"] > 0, "amounts")


class MoneroDown(Fail):
    """Monero cannot be used now."""


class Wallet:
    """One party's own monero-wallet-rpc, and a daemon."""

    def __init__(self, cfg: dict):
        self.cfg = cfg

    def _guard(self, fn, *args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except RpcError:
            raise
        except (OSError, ValueError, KeyError) as error:
            raise MoneroDown(f"Monero unavailable: {type(error).__name__}") from error

    def rpc(self, method, **params):
        return self._guard(Monero.call, self.cfg["wallet"], method, **params)

    def daemon(self, path, **params):
        def post():
            request = urllib.request.Request(f"http://127.0.0.1:{self.cfg['daemon']}/{path}", json.dumps(params).encode(),
                                             {"Content-Type": "application/json"})
            with urllib.request.urlopen(request, timeout=60) as reply:
                return json.load(reply)
        return self._guard(post)

    def open(self, name: str, address=None, view=None, spend=None):
        try:  # opening is slow: keep the wallet if it is already the right one
            current = self.rpc("get_attribute", key="gpubnb")["value"]
        except RpcError:
            current = None
        if current != name:
            try:
                self.rpc("open_wallet", filename=name, password="")
            except RpcError:
                if address is None:
                    raise
                extra = {"spendkey": spend[::-1].hex()} if spend else {}
                self.rpc("generate_from_keys", filename=name, address=address, password="", viewkey=view[::-1].hex(),
                         restore_height=self.cfg["restore"], **extra)
            self.rpc("set_attribute", key="gpubnb", value=name)
        self.rpc("refresh")

    def confirmations(self, txid: str) -> int | None:
        """None if unknown to the daemon, 0 in the pool, else the depth."""
        reply = self.daemon("get_transactions", txs_hashes=[txid])
        found = reply.get("txs") or []
        if not found:
            return None
        if found[0].get("in_pool"):
            return 0
        return self.daemon("get_height")["height"] - found[0]["block_height"]

    def relay(self, blob: str) -> bool:
        reply = self.daemon("send_raw_transaction", tx_as_hex=blob, do_not_relay=False)
        return reply["status"] == "OK"


class Engine:
    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.guard = open(self.dir / "engine.lock", "w")
        try:
            fcntl.flock(self.guard, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Fail("another engine already runs on this swap") from None
        self.terms = json.loads((self.dir / "terms.json").read_text())
        check_terms(self.terms)
        runtime = json.loads((self.dir / "runtime.json").read_text())
        self.role, self.peer = runtime["role"], {"alice": "bob", "bob": "alice"}[runtime["role"]]
        self.suite = SUITES[self.terms["pair"]]
        self.mail, self.pay, self.home = Path(runtime["mailbox"]), runtime["payCoin"], runtime["payXmr"]
        session = hashlib.sha256(json.dumps(self.terms, sort_keys=True).encode()).digest()
        self.me = Party(session, json.loads((self.dir / "secrets.json").read_text()), self.suite)
        self.journal = Journal(self.dir / "journal.jsonl")
        opened = self.journal.last("OPEN")
        if opened is None:
            require(runtime.get("fresh") is True, "journal missing: refusing to start again blindly")
            # From now on a missing journal is an accident, never a new swap.
            self.journal.append("OPEN", session=session.hex(), role=self.role)
            (self.dir / "runtime.json.new").write_text(json.dumps(runtime | {"fresh": False}))
            os.replace(self.dir / "runtime.json.new", self.dir / "runtime.json")
            opened = self.journal.last("OPEN")
        require(opened == {"session": session.hex(), "role": self.role}, "journal belongs to other terms")
        self.nodes, self.xmr = [Node(s) for s in runtime["coin"]], Wallet(runtime["xmr"])
        self.key, self.notes, self.deal = self.suite.key(self.me.signing), [], None

    # --- journal and messages ------------------------------------------------------------------
    def log(self, kind: str, **data) -> dict:
        crash_point(f"before:{kind}")
        self.journal.append(kind, **data)
        crash_point(f"after:{kind}")
        return data

    def did(self, kind: str):
        return self.journal.last(kind)

    def post(self, name: str, build) -> dict:
        """Send a message once built; the journalled bytes are the only version that ever leaves."""
        data = self.did(f"OUT_{name}") or self.log(f"OUT_{name}", **build())
        path = self.mail / f"{self.role}-{name}.json"
        if not path.exists():
            temporary = path.with_suffix(".tmp")
            temporary.write_text(json.dumps(data))
            os.replace(temporary, path)
        return data

    def got(self, name: str, check) -> dict | None:
        """The peer's message, once: absent, malformed or false, it simply does not exist."""
        saved = self.did(f"GOT_{name}")
        if saved:
            return saved
        path = self.mail / f"{self.peer}-{name}.json"
        if not path.exists():
            return None
        try:
            data = json.loads(path.read_text())
            check(data)
        except (Fail, ValueError, KeyError, TypeError, AttributeError) as error:
            self.notes.append(f"message {name} refused: {type(error).__name__}: {error}")
            return None
        return self.log(f"GOT_{name}", **data)

    # --- views -----------------------------------------------------------------------------------
    def look(self) -> None:
        self.views, self.live = [], []
        spks = {"lock": self.deal.lock.spk, "refund": self.deal.refund.spk} if self.deal else {}
        for node in self.nodes:
            try:
                view = {"tip": node.height()}
                view["hash"] = node.block_hash(view["tip"])
                for name, spk in spks.items():
                    view[name] = node.scan(spk, self.terms["start"])
                self.views.append(view)
                self.live.append(node)
            except (Unreachable, RpcError):
                continue
        require(self.views, "no node of the coin answers")
        self.best = max(self.views, key=lambda v: v["tip"])
        self.agreed = len(self.views) == len(self.nodes) and len({v["hash"] for v in self.views}) == 1

    def output(self, name: str, view=None) -> int | None:
        """Confirmations of the lock or refund output: None if unknown, 0 in a mempool."""
        point = (self.lock_txid, 0) if name == "lock" else (self.deal.txid("refund"), 0)
        value = self.terms["amount"] - (self.suite.fee if name == "refund" else 0)
        found = [(v["tip"] - o["height"] + 1 if o["height"] is not None else 0)
                 for v in ([view] if view else [self.best]) for p, o in v[name]["outputs"].items()
                 if p == point and o["value"] == value]
        if not found and view is None:  # unconfirmed on another node
            found = [0 for v in self.views if point in v[name]["outputs"]]
        return found[0] if found else None

    def spent(self, name: str) -> tuple[str, int, list] | None:
        """(which of our transactions, confirmations, witness) spending the lock or refund output."""
        point = (self.lock_txid, 0) if name == "lock" else (self.deal.txid("refund"), 0)
        spend = self.best[name]["spends"].get(point)
        if spend is None:
            spend = next((v[name]["spends"][point] | {"height": None} for v in self.views
                          if point in v[name]["spends"]), None)
        if spend is None:
            return None
        which = next((k for k in self.deal.txs if self.deal.txid(k) == spend["txid"]), None)
        require(which is not None, "unknown spend of a swap output")
        return which, 0 if spend["height"] is None else self.best["tip"] - spend["height"] + 1, spend["pushes"]

    def age(self, depth: int) -> int:
        """Blocks counted towards t1: since the lock was mined, or since the start for absolute locks."""
        return self.best["tip"] - self.terms["start"] if self.suite.absolute else depth

    def may_expose(self) -> bool:
        """Nothing in the coin's own rules forbids putting more money at stake now."""
        problems = {self.suite.exposure_problem(n, self.terms) for n in self.live} - {None}
        self.notes += sorted(problems)
        return not problems

    def safe_lock(self, margin: int) -> bool:
        """Every observer agrees, shows the lock unspent and buried, and enough blocks remain."""
        if not self.agreed:
            self.notes.append("observers disagree or are missing: no new exposure")
            return False
        depths = [self.output("lock", v) for v in self.views]
        if any(d is None or d < LOCK_CONF for d in depths) or self.spent("lock"):
            return False
        if self.age(max(depths)) + margin >= self.terms["t1"]:
            self.notes.append("too late: no new exposure")
            return False
        return self.may_expose()

    def send(self, raw: bytes, label: str) -> None:
        errors = []
        for node in self.live:
            try:
                node.send(raw)
            except (RpcError, Unreachable) as error:
                if "already" not in str(error).lower():
                    errors.append(str(error)[:160])
        self.notes.append(f"{label} sent" + (f", refused: {errors[0]}" if len(errors) == len(self.live) else ""))
        crash_point(f"sent:{label}")

    # --- shared steps ----------------------------------------------------------------------------
    def introduce(self) -> bool:
        def build():
            p = self.me.public()
            return {"key": p["key"].hex(), "view": p["view"].hex(), "proof": p["proof"].hex(), "pay": self.pay}

        def read(m):
            pay = bytes.fromhex(m["pay"])
            self.suite.check_pay(pay)
            require(len(bytes.fromhex(m["view"])) == 32, "sizes")
            self.me.accept({k: bytes.fromhex(m[k]) for k in ("key", "view", "proof")})
        self.post("public", build)
        peer = self.got("public", read)
        if peer is None:
            return False
        if not hasattr(self.me, "peer"):  # journalled earlier: already verified, cheap to load again
            read(peer)
        self.peer_pay = bytes.fromhex(peer["pay"])
        return True

    def agree(self, txid: str) -> None:
        a, b = (self.key, self.me.peer["key"]) if self.role == "alice" else (self.me.peer["key"], self.key)
        pay = (bytes.fromhex(self.pay), self.peer_pay) if self.role == "alice" else (self.peer_pay, bytes.fromhex(self.pay))
        self.lock_txid = txid
        self.deal = self.suite.deal(a, b, (txid, 0), *pay, self.terms)

    def sign(self, message: bytes) -> bytes:
        return self.suite.sign(self.me.signing, message)

    def agreement(self) -> bytes:
        """One digest for the terms and the four transactions, addresses included. It is no transaction digest."""
        names = ("claim", "refund", "recover", "punish")
        body = b"".join(bytes.fromhex(self.deal.txid(n)) for n in names)
        return hashlib.sha256(b"GPUbnb/xmr-direct/agreement/v1" + self.me.session + body).digest()

    def check_agreement(self, message: dict) -> None:
        require(self.suite.verify(self.me.peer["key"], self.agreement(), bytes.fromhex(message["agreed"])),
                "the peer signed other terms or addresses")

    def start_refund(self) -> None:
        other = bytes.fromhex(self.did("GOT_refund")["refund"])
        mine = bytes.fromhex(self.did("OUT_refund")["refund"])
        self.send(self.deal.raw("refund", *((mine, other) if self.role == "alice" else (other, mine))), "refund")

    def sweep(self, encrypted: bytes, signature: bytes) -> bool:
        """Learn the peer's share from the chain and move the XMR to our own wallet. True once confirmed."""
        share = self.did("SHARE")
        if share is None:
            revealed = self.suite.reveal(encrypted, signature, self.me.peer_point)
            share = self.log("SHARE", key=self.me.full_key(int.from_bytes(revealed, "big")).hex())
        done = self.did("SWEEP")
        if done:
            depths = [self.xmr.confirmations(t) for t in done["txids"]]
            if None not in depths:
                return min(depths) >= 1
            accepted = all([self.xmr.relay(b) for b, d in zip(done["blobs"], depths) if d is None])
            crash_point("sent:SWEEP")
            if accepted:
                return False
            self.notes.append("sweep refused by the daemon: building it again, to the same address")
        self.xmr.open(f"spend-{self.me.session.hex()[:16]}", self.me.xmr_address, self.me.view_key, bytes.fromhex(share["key"]))
        balance = self.xmr.rpc("get_balance")
        if balance["unlocked_balance"] < self.terms["xmr"]:
            self.notes.append("XMR not spendable yet")
            return False
        built = self.xmr.rpc("sweep_all", address=self.home, do_not_relay=True, get_tx_hex=True)
        self.log("SWEEP", txids=built["tx_hash_list"], blobs=built["tx_blob_list"])
        for blob in built["tx_blob_list"]:
            self.xmr.relay(blob)
        crash_point("sent:SWEEP")
        return False

    # --- decisions -------------------------------------------------------------------------------
    def tick(self) -> dict:
        state = "running"
        self.look()
        if self.introduce():
            state = self.alice() if self.role == "alice" else self.bob()
        return {"role": self.role, "state": state, "notes": self.notes, "tip": self.best["tip"]}

    def on_monero(self, step, *args):
        """Monero trouble is noted; it must never stop what is due on the coin."""
        try:
            return step(*args)
        except (MoneroDown, RpcError) as error:
            self.notes.append(str(error)[:200])
            return None

    def alice(self) -> str:
        funded = self.did("FUND")
        if funded is None:
            if not self.agreed:
                self.notes.append("observers disagree or are missing: no new exposure")
                return "running"
            if not self.may_expose():
                return "unexposed"
            spk = self.suite.lock_spk(self.key, self.me.peer["key"], self.terms)
            txid, raw = self.live[0].coinbase_spend([(self.terms["amount"], spk)])
            funded = self.log("FUND", txid=txid, raw=raw.hex())
        self.agree(funded["txid"])
        self.look()
        self.post("funding", lambda: {"txid": funded["txid"]})
        own = PrivateKey(self.me.share).public_key.format()

        def read(m):
            self.check_agreement(m)
            require(self.suite.verify(self.me.peer["key"], self.deal.digest("refund"), bytes.fromhex(m["refund"])),
                    "refund signature")
            require(self.suite.encrypt_verify(self.me.peer["key"], self.deal.digest("recover"), own, bytes.fromhex(m["recover"])),
                    "encrypted recover signature")
        presigned = self.got("refund", read)
        if presigned is None:
            return "unexposed"  # nothing of ours is on chain, and nothing will be before this message
        self.post("refund", lambda: {"refund": self.sign(self.deal.digest("refund")).hex(), "raw": funded["raw"],
                                       "agreed": self.sign(self.agreement()).hex()})
        depth, spend = self.output("lock"), self.spent("lock")
        if depth is None:
            # Never lock with too little time left for Bob to pay: only the refund could follow.
            if self.did("LOCK") is None:
                if not self.agreed or self.age(0) + LOCK_CONF + LOCK_MARGIN >= self.terms["t1"] or not self.may_expose():
                    self.notes.append("lock not sent")
                    return "unexposed"
                self.log("LOCK", tip=self.best["tip"])
            self.send(bytes.fromhex(funded["raw"]), "lock")
            return "running"
        if spend is None:
            if depth and self.age(depth) >= self.terms["t1"]:
                self.start_refund()
            elif self.did("OUT_claim"):
                self.post("claim", dict)
            elif self.safe_lock(RELEASE_MARGIN) and self.on_monero(self.xmr_locked):
                self.post("claim", lambda: {"claim": self.suite.encrypt_sign(
                    self.me.signing, self.deal.digest("claim"), self.me.peer_point).hex()})
            return "running"
        which, depth, witness = spend
        if which == "claim":  # Bob published our signature, completed with his share
            swept = self.on_monero(self.sweep, bytes.fromhex(self.did("OUT_claim")["claim"]),
                                   self.suite.signature(witness, "alice"))
            return "settled" if swept and depth >= BURIED else "running"
        # our refund (or the one Bob started)
        end = self.spent("refund")
        if end is None:
            if depth >= BURIED:  # revealing our share while the refund could still be undone would be unsafe
                sig = self.suite.complete(bytes.fromhex(presigned["recover"]), self.me.share)
                self.send(self.deal.raw("recover", self.sign(self.deal.digest("recover")), sig), "recover")
            return "running"
        if end[1] < BURIED:
            return "running"
        return "refunded" if end[0] == "recover" else "LOST"

    def xmr_locked(self) -> bool:
        self.xmr.open(f"view-{self.me.session.hex()[:16]}", self.me.xmr_address, self.me.view_key)
        return self.xmr.rpc("get_balance")["unlocked_balance"] >= self.terms["xmr"]

    def bob(self) -> str:
        def read_txid(m):
            require(len(bytes.fromhex(m["txid"])) == 32 and m["txid"] == m["txid"].lower(), "txid")
        funding = self.got("funding", read_txid)
        if funding is None:
            return "unexposed"
        self.agree(funding["txid"])
        self.look()
        self.post("refund", lambda: {
            "agreed": self.sign(self.agreement()).hex(),
            "refund": self.sign(self.deal.digest("refund")).hex(),
            "recover": self.suite.encrypt_sign(self.me.signing, self.deal.digest("recover"), self.me.peer_point).hex()})

        def read(m):
            self.check_agreement(m)
            require(self.suite.verify(self.me.peer["key"], self.deal.digest("refund"), bytes.fromhex(m["refund"])),
                    "refund signature")
            bytes.fromhex(m["raw"])
        refund = self.got("refund", read)
        if refund is None:
            return "unexposed"
        paid = self.did("XMR")
        depth, spend = self.output("lock"), self.spent("lock")
        if paid is None:
            if depth is None or spend or not self.safe_lock(LOCK_MARGIN):
                return "unexposed"
            self.on_monero(self.pay_xmr)
            return "running"
        known = self.on_monero(self.xmr.confirmations, paid["txid"])
        if known is None and spend is None and depth is not None and self.safe_lock(LOCK_MARGIN):
            self.on_monero(self.xmr.relay, paid["blob"])  # same bytes: it cannot pay twice
            crash_point("sent:XMR")
        if depth is None:
            self.send(bytes.fromhex(refund["raw"]), "lock")  # reorganised out: we hold Alice's signed lock too
            return "running"
        own = PrivateKey(self.me.share).public_key.format()
        if spend is None:
            offer = self.got("claim", lambda m: require(self.suite.encrypt_verify(
                self.me.peer["key"], self.deal.digest("claim"), own, bytes.fromhex(m["claim"])), "encrypted claim signature"))
            # Once published, our share is public: insist whatever the height. Before that, only with time left.
            if offer and (self.did("CLAIM") or self.safe_lock(CLAIM_MARGIN)):
                if not self.did("CLAIM"):
                    self.log("CLAIM", tip=self.best["tip"])
                sig = self.suite.complete(bytes.fromhex(offer["claim"]), self.me.share)
                self.send(self.deal.raw("claim", sig, self.sign(self.deal.digest("claim"))), "claim")
            elif depth and self.age(depth) >= self.terms["t1"]:
                self.start_refund()
            return "running"
        which, depth, _ = spend
        if which == "claim":
            if known is None:  # we took the coin: Alice must find her XMR even if Monero forgot our payment
                self.on_monero(self.xmr.relay, paid["blob"])
            return "settled" if depth >= BURIED else "running"
        end = self.spent("refund")
        if end is None:
            # Relative delay: since the refund was mined. Absolute delay: t2 blocks after t1.
            if depth and (self.age(0) - self.terms["t1"] if self.suite.absolute else depth) >= self.terms["t2"]:
                self.send(self.deal.raw("punish", self.sign(self.deal.digest("punish"))), "punish")
            return "running"
        if end[0] == "punish":
            return "punished" if end[1] >= BURIED else "running"
        # Alice recovered: her completed use of our signature reveals her share. If Monero went down before mining our
        # payment, it never left: send the same bytes again, now that both shares are ours, and sweep them back.
        if known is None:
            self.on_monero(self.xmr.relay, paid["blob"])
        mine = bytes.fromhex(self.did("OUT_refund")["recover"])
        swept = self.on_monero(self.sweep, mine, self.suite.signature(end[2], "bob"))
        return "refunded" if swept and end[1] >= BURIED else "running"

    def pay_xmr(self) -> None:
        self.xmr.open(self.xmr.cfg["funds"])
        built = self.xmr.rpc("transfer", destinations=[{"amount": self.terms["xmr"], "address": self.me.xmr_address}],
                             do_not_relay=True, get_tx_hex=True)
        self.log("XMR", txid=built["tx_hash"], blob=built["tx_blob"])
        self.xmr.relay(built["tx_blob"])
        crash_point("sent:XMR")


def main() -> int:
    if len(sys.argv) != 3 or sys.argv[1] != "tick":
        sys.exit(__doc__)
    print(json.dumps(Engine(Path(sys.argv[2])).tick()))
    return 0


if __name__ == "__main__":
    os.umask(0o077)
    sys.exit(main())
