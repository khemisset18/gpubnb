#!/usr/bin/env python3
"""Direct PRL/XMR swap by adaptor signatures, on real nodes (Simnet + Monero Regtest, worthless coins).

    prl_xmr_lab.py <pearld> <monero directory> <evidence.jsonl> [scenario ...]

Alice has PRL and wants XMR; Bob has XMR and wants PRL. Whoever opened the offer, the PRL holder locks first,
because Monero has neither scripts nor time-locks: both directions of the pair are this same protocol.

  lock      PRL, 2-of-2. Leaves: claim (both sign) | refund (both sign, after T1 blocks)
  refund    signed by both BEFORE the lock is sent. Leaves: recover (both sign) | punish (Bob alone, T2 blocks later)
  XMR lock  one output whose spend key is a + b; each party proves its share with a cross-curve proof (DLEAG)
  claim     Alice hands Bob her signature encrypted for B = b*G: using it reveals b, so Alice gets the XMR
  recover   Bob hands Alice his signature encrypted for A = a*G: using it reveals a, so Bob gets his XMR back

Laboratory only: one process drives both parties, nothing is journalled, the cryptography is not constant-time
and has not been audited. The DLEAG comes from the coincurve fork of BasicSwap; it needs basicswap on PYTHONPATH.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from lab_nodes import Daemon, EphemeralKey, Fail, Pair, RpcError, free_port, require, require_isolation, sha256_file
import schnorr_adaptor as sa
import taproot
from segwit_v0 import compact, serialize_witness_tx
from basicswap.util_xmr import encode_address
from coincurve.dleag import dleag_prove, dleag_verify
from coincurve.ed25519 import ed25519_add, ed25519_get_pubkey, ed25519_scalar_add, get_valid_secret
from coincurve.keys import PrivateKey

PRL, XMR = 10_000_000, 10**12
T1, T2, FEE = 20, 20, 20_000
NO_LOCK = 0xFFFFFFFE


def sha256d(data: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(data).digest()).digest()


class Monero:
    def __init__(self, binaries: Path, root: Path):
        self.dir, self.port, self.wallet_port, self.processes = root, free_port(), free_port(), []
        root.mkdir()
        self.binaries, self.current = binaries, None

    def _spawn(self, name, *args):
        log = open(self.dir / f"{name}.log", "ab")
        self.processes.append(subprocess.Popen([str(self.binaries / name), *args], stdout=log, stderr=log,
                                               stdin=subprocess.DEVNULL, cwd=self.dir))

    def start(self):
        self._spawn("monerod", "--regtest", "--offline", "--fixed-difficulty", "1", "--non-interactive",
                    "--data-dir", str(self.dir / "chain"), "--rpc-bind-port", str(self.port), "--no-zmq",
                    "--p2p-bind-ip", "127.0.0.1", "--p2p-bind-port", str(free_port()))
        self._wait(self.port, "get_info")
        (self.dir / "wallets").mkdir()
        self._spawn("monero-wallet-rpc", "--daemon-address", f"127.0.0.1:{self.port}", "--trusted-daemon",
                    "--rpc-bind-port", str(self.wallet_port), "--disable-rpc-login", "--wallet-dir",
                    str(self.dir / "wallets"), "--allow-mismatched-daemon-version")
        self._wait(self.wallet_port, "get_version")
        info = self.call(self.port, "get_info")
        require(info["nettype"] == "fakechain" and info["offline"], "Monero Regtest offline required")
        self.version = self.call(self.port, "get_info").get("version")
        self.funder = self.create("funder")
        self.mine(130)
        return self

    def _wait(self, port, method):
        deadline = time.monotonic() + 60
        while True:
            try:
                return self.call(port, method)
            except OSError:
                require(time.monotonic() < deadline and self.processes[-1].poll() is None, "Monero did not start")
                time.sleep(0.2)

    @staticmethod
    def call(port, method, **params):
        body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params}).encode()
        request = urllib.request.Request(f"http://127.0.0.1:{port}/json_rpc", body, {"Content-Type": "application/json"})
        with urllib.request.urlopen(request, timeout=120) as reply:
            data = json.load(reply)
        if "error" in data:
            raise RpcError(f"{method}: {data['error']['message']}")
        return data["result"]

    def wallet(self, name, method, **params):
        if self.current != name:
            self.call(self.wallet_port, "open_wallet", filename=name, password="")
            self.current = name
        if method != "get_address":
            self.call(self.wallet_port, "refresh")
        return self.call(self.wallet_port, method, **params)

    def create(self, name) -> str:
        self.call(self.wallet_port, "create_wallet", filename=name, password="", language="English")
        self.current = name
        return self.call(self.wallet_port, "get_address")["address"]

    def mine(self, n):
        self.call(self.port, "generateblocks", amount_of_blocks=n, wallet_address=self.funder)

    def open_shared(self, name, address, view, spend=None):
        extra = {"spendkey": spend[::-1].hex()} if spend else {}
        self.call(self.wallet_port, "generate_from_keys", filename=name, address=address, password="",
                  viewkey=view[::-1].hex(), restore_height=0, **extra)
        self.current = name

    def balance(self, name):
        b = self.wallet(name, "get_balance")
        return b["balance"], b["unlocked_balance"]

    def stop(self):
        for p in reversed(self.processes):
            p.terminate()
        for p in self.processes:
            try:
                p.wait(20)
            except subprocess.TimeoutExpired:
                p.kill()


class Party:
    """Holds its own secrets only. Everything it learns arrives through public() or through a chain."""

    def __init__(self, session: bytes, secrets: dict | None = None, suite=None):
        self.own_key = suite.key if suite else sa.xonly
        self.check_key = suite.check_key if suite else taproot.lift_x
        secrets = secrets or self.draw()
        self.session = session
        self.signing = int(secrets["signing"], 16)
        self.share, self.view = bytes.fromhex(secrets["share"]), bytes.fromhex(secrets["view"])

    @staticmethod
    def draw() -> dict:
        return {"signing": PrivateKey().secret.hex(), "share": get_valid_secret().hex(), "view": get_valid_secret().hex()}

    def public(self) -> dict:
        return {"key": self.own_key(self.signing), "view": self.view,
                "proof": dleag_prove(PrivateKey(self.share), msg32=self.session)}

    def accept(self, peer: dict) -> None:
        """The proof binds the same number on both curves, for this session only."""
        require(peer["key"] != self.own_key(self.signing), "peer copied our key")
        self.check_key(peer["key"])
        require(dleag_verify(peer["proof"], msg32=self.session), "invalid cross-curve proof")
        self.peer = peer
        self.peer_point, self.peer_ed = peer["proof"][:33], peer["proof"][33:65]
        own = PrivateKey(self.share).public_key.format()
        require(self.peer_point != own, "peer copied our share")
        self.view_key = ed25519_scalar_add(self.view, peer["view"])
        self.xmr_address = encode_address(ed25519_get_pubkey(self.view_key),
                                          ed25519_add(ed25519_get_pubkey(self.share), self.peer_ed), 18)

    def sign(self, message: bytes) -> bytes:
        return taproot.schnorr_sign(self.signing, message, os.urandom(32))

    def full_key(self, revealed: int) -> bytes:
        """Private spend key of the shared XMR output, checked against the address both computed."""
        share = revealed.to_bytes(32, "big")
        require(ed25519_get_pubkey(share) == self.peer_ed, "revealed share does not open the XMR output")
        return ed25519_scalar_add(self.share, share)


class Deal:
    """The four PRL transactions, computed from public data only: both parties get the same bytes."""

    def __init__(self, alice: bytes, bob: bytes, funding: tuple[str, int], pay_alice: bytes, pay_bob: bytes,
                 t1: int = T1, t2: int = T2, prl: int = PRL):
        self.lock, self.refund = sa.lock_contract(alice, bob, t1), sa.refund_contract(alice, bob, t2)
        self.txs = {}
        self._add("claim", funding, prl, self.lock, "claim", NO_LOCK, prl - FEE, pay_bob)
        self._add("refund", funding, prl, self.lock, "refund", t1, prl - FEE, self.refund.spk)
        second = (self.txid("refund"), 0)
        self._add("recover", second, prl - FEE, self.refund, "recover", NO_LOCK, prl - 2 * FEE, pay_alice)
        self._add("punish", second, prl - FEE, self.refund, "punish", t2, prl - 2 * FEE, pay_bob)

    def _add(self, name, point, value, contract, leaf, sequence, paid, spk):
        self.txs[name] = ([{"txid": point[0], "vout": point[1], "sequence": sequence}], value, contract, leaf,
                          [(paid, spk)])

    def with_sequence(self, name, sequence):
        """Same spend with another relative lock: used by the scenarios that try to cheat."""
        inputs, value, contract, leaf, outputs = self.txs[name]
        self.txs[name + "*"] = ([inputs[0] | {"sequence": sequence}], value, contract, leaf, outputs)
        return name + "*"

    def digest(self, name) -> bytes:
        inputs, value, contract, leaf, outputs = self.txs[name]
        return taproot.digest(inputs, 0, [(value, contract.spk)], outputs, 0, contract.leaves[leaf])

    def txid(self, name) -> str:
        inputs, *_, outputs = self.txs[name]
        return taproot.txid(inputs, outputs, 0)

    def raw(self, name, *signatures) -> bytes:
        inputs, _, contract, leaf, outputs = self.txs[name]
        return serialize_witness_tx(2, inputs, outputs, [contract.witness(leaf, *signatures)], 0)


def in_block(node, raw: bytes, txid: str) -> str | None:
    """Would the consensus rules accept a block holding this transaction now? None if yes, else the refusal."""
    template = node.rpc("getblocktemplate", {"capabilities": ["coinbasetxn"], "rules": ["segwit"]})
    require(not template["transactions"], "empty mempool expected")
    tip = node.rpc("getblock", template["previousblockhash"], 0)
    tip = bytes.fromhex(tip)
    coinbase = bytes.fromhex(template["coinbasetxn"]["data"])
    root = sha256d(bytes(32) + sha256d(raw))
    old = bytes.fromhex(template["default_witness_commitment"])
    require(coinbase.count(old) == 1, "witness commitment not found")
    coinbase = coinbase.replace(old, sha256d(root + bytes(32)))
    # coinbase without marker, flag and witness (01, 32 bytes) -> its txid
    cb_id = sha256d(coinbase[:4] + coinbase[6:-38] + coinbase[-4:])
    merkle = sha256d(cb_id + bytes.fromhex(txid)[::-1])
    previous = bytes.fromhex(node.rpc("getblock", template["previousblockhash"], 1)["previousblockhash"])[::-1]
    at = tip.index(previous) - 4  # certificate, then: version, previous, merkle root, time, bits, proof commitment
    header = (template["version"].to_bytes(4, "little") + bytes.fromhex(template["previousblockhash"])[::-1] + merkle
              + template["curtime"].to_bytes(4, "little") + bytes.fromhex(template["bits"])[::-1] + tip[at + 76:at + 108])
    return node.rpc("getblocktemplate", {"mode": "proposal",
                                         "data": (tip[:at] + header + compact(2) + coinbase + raw).hex()})


class Lab:
    def __init__(self, prl: Pair, xmr: Monero):
        self.prl, self.node, self.xmr, self.n = prl, prl.first, xmr, 0

    def refused(self, raw, why) -> str:
        try:
            self.node.send(raw)
        except RpcError as error:
            return str(error)[:160]
        raise Fail(f"accepted: {why}")

    def mined(self, raw, blocks=1) -> str:
        txid = self.node.send(raw)
        self.prl.mine(blocks)
        for node in self.prl.nodes:
            require(node.tx(txid).get("confirmations", 0) >= 1, "not mined on both nodes")
        return txid

    def setup(self, lock=True):
        """Every message is checked by its receiver before the next step; money moves last."""
        self.n += 1
        session = hashlib.sha256(f"gpubnb-prl-xmr-lab {self.n} {PRL} {XMR} {T1} {T2}".encode() + os.urandom(16)).digest()
        a, b = Party(session), Party(session)
        a.accept(b.public())
        b.accept(a.public())
        require(a.xmr_address == b.xmr_address, "parties computed different XMR addresses")
        self.pay_a, self.pay_b = (b"\x51\x20" + sa.xonly(int.from_bytes(PrivateKey().secret, "big")) for _ in "ab")
        contract = sa.lock_contract(sa.xonly(a.signing), sa.xonly(b.signing), T1)
        txid, raw = self.node.coinbase_spend([(PRL, contract.spk)])
        deal = Deal(sa.xonly(a.signing), sa.xonly(b.signing), (txid, 0), self.pay_a, self.pay_b)
        # Bob -> Alice, BEFORE the lock is sent: refund signature, and recover signature encrypted for A
        a_point = PrivateKey(a.share).public_key.format()
        bob_refund = b.sign(deal.digest("refund"))
        bob_recover = sa.encrypt_sign(b.signing, deal.digest("recover"), b.peer_point)
        require(taproot.schnorr_verify(a.peer["key"], deal.digest("refund"), bob_refund), "Bob's refund signature")
        require(sa.encrypt_verify(a.peer["key"], deal.digest("recover"), a_point, bob_recover), "Bob's recover signature")
        # Alice -> Bob: her refund signature, so that he can start the refund alone
        alice_refund = a.sign(deal.digest("refund"))
        require(taproot.schnorr_verify(b.peer["key"], deal.digest("refund"), alice_refund), "Alice's refund signature")
        self.since = self.node.height()
        self.a, self.b, self.deal, self.lock_raw, self.lock_txid = a, b, deal, raw, txid
        self.refund_raw = deal.raw("refund", alice_refund, bob_refund)
        self.bob_recover, self.a_point = bob_recover, a_point
        if lock:
            require(self.mined(raw, 2) == txid, "the lock txid changed")
        return a, b, deal

    def lock_xmr(self):
        """Bob checks the PRL lock on both observers, then pays the shared address; Alice sees it with the view key."""
        for node in self.prl.nodes:
            seen = node.scan(self.deal.lock.spk, self.since)["outputs"].get((self.lock_txid, 0))
            require(seen and seen["value"] == PRL and seen["height"], "PRL lock not confirmed")
        self.xmr.wallet("funder", "transfer", destinations=[{"amount": XMR, "address": self.b.xmr_address}])
        self.xmr.mine(11)
        watch = f"watch{self.n}"
        self.xmr.open_shared(watch, self.a.xmr_address, self.a.view_key)
        require(self.xmr.balance(watch) == (XMR, XMR), "Alice does not see the XMR lock")

    def release(self) -> bytes:
        """Alice -> Bob, only once the XMR are locked: her claim signature encrypted for B."""
        b_point = PrivateKey(self.b.share).public_key.format()
        out = sa.encrypt_sign(self.a.signing, self.deal.digest("claim"), self.a.peer_point)
        require(sa.encrypt_verify(self.b.peer["key"], self.deal.digest("claim"), b_point, out), "Alice's claim signature")
        self.alice_claim = out
        return out

    def on_chain(self, spk, txid):
        """Signatures seen by the other party, read from the second node."""
        return self.prl.second.scan(spk, self.since)["spends"][(txid, 0)]["pushes"]

    def sweep(self, party, revealed, who) -> int:
        key, name = party.full_key(revealed), f"swept{self.n}"
        self.xmr.open_shared(name, party.xmr_address, party.view_key, key)
        self.xmr.wallet(name, "get_balance")
        target = self.xmr.create(f"{who}{self.n}")
        self.xmr.wallet(name, "sweep_all", address=target)
        self.xmr.mine(11)
        got = self.xmr.balance(f"{who}{self.n}")[1]
        require(0.99 * XMR < got < XMR, f"{who} did not get the XMR")
        return got

    def paid(self, spk, amount):
        for node in self.prl.nodes:
            out = node.scan(spk, self.since)["outputs"]
            require([o["value"] for o in out.values()] == [amount], "unexpected PRL payment")
        return amount

    def nothing(self, spk):
        require(not self.node.scan(spk, self.since)["outputs"], "this party must not be paid")

    # --- scenarios --------------------------------------------------------------------------------------------
    def settlement(self):
        a, b, deal = self.setup()
        self.lock_xmr()
        encrypted = self.release()
        claim = self.mined(deal.raw("claim", sa.complete(encrypted, int.from_bytes(b.share, "big")),
                                    b.sign(deal.digest("claim"))))
        _, alice_sig, *_ = self.on_chain(deal.lock.spk, self.lock_txid)
        got = self.sweep(a, sa.reveal(encrypted, alice_sig[:64], a.peer_point), "alice")
        self.nothing(self.pay_a)
        return {"claim": claim, "bobPrl": self.paid(self.pay_b, PRL - FEE), "aliceXmr": got}

    def both_refunded(self):
        """Bob locked his XMR, then Alice stops: she takes her PRL back, which gives Bob his XMR back."""
        a, b, deal = self.setup()
        self.lock_xmr()
        self.prl.mine(T1)
        refund = self.mined(self.refund_raw)
        self.recover(a, b, deal)
        bob_sig, *_ = self.on_chain(deal.refund.spk, refund)
        got = self.sweep(b, sa.reveal(self.bob_recover, bob_sig[:64], b.peer_point), "bob")
        self.nothing(self.pay_b)
        return {"alicePrl": self.paid(self.pay_a, PRL - 2 * FEE), "bobXmr": got}

    def recover(self, a, b, deal):
        return self.mined(deal.raw("recover", a.sign(deal.digest("recover")),
                                   sa.complete(self.bob_recover, int.from_bytes(a.share, "big"))))

    def bob_absent(self):
        """Bob signs, then never locks anything: Alice gets her PRL back without him."""
        a, b, deal = self.setup()
        self.prl.mine(T1)
        self.mined(self.refund_raw)
        self.recover(a, b, deal)
        self.nothing(self.pay_b)
        return {"alicePrl": self.paid(self.pay_a, PRL - 2 * FEE)}

    def alice_absent(self):
        """Alice disappears for good: Bob starts the refund, and takes the PRL only after the second delay."""
        a, b, deal = self.setup()
        self.lock_xmr()
        self.prl.mine(T1)
        self.mined(self.refund_raw)
        punish = deal.raw("punish", b.sign(deal.digest("punish")))
        early = self.refused(punish, "punish before its delay")
        consensus = in_block(self.node, punish, deal.txid("punish"))
        require(consensus, "consensus accepted an early punish")
        self.prl.mine(T2)
        self.mined(punish)
        self.nothing(self.pay_a)
        return {"bobPrl": self.paid(self.pay_b, PRL - 2 * FEE), "earlyRelay": early, "earlyBlock": consensus,
                "note": "Alice loses her PRL and Bob's XMR stay locked: she must be online before the second delay"}

    def relative_locks(self):
        """T1 is enforced by consensus, to the block, both by the sequence (BIP 68) and by the script (BIP 112)."""
        a, b, deal = self.setup(lock=False)
        require(self.mined(self.lock_raw, 1) == self.lock_txid, "the lock txid changed")
        fake = deal.with_sequence("refund", 17)
        shorter = deal.raw(fake, a.sign(deal.digest(fake)), b.sign(deal.digest(fake)))
        self.prl.mine(T1 - 2)  # the lock now has T1 - 1 confirmations
        out = {"relayEarly": self.refused(self.refund_raw, "refund before T1"),
               "blockEarly": in_block(self.node, self.refund_raw, deal.txid("refund")),
               "relayShorterSequence": self.refused(shorter, "sequence under the script's lock"),
               "blockShorterSequence": in_block(self.node, shorter, deal.txid(fake))}
        require(out["blockEarly"] and out["blockShorterSequence"], f"consensus does not enforce the lock: {out}")
        self.prl.mine(1)
        require(in_block(self.node, self.refund_raw, deal.txid("refund")) is None, "control: the due refund is refused")
        self.mined(self.refund_raw)
        self.recover(a, b, deal)
        return out | {"blockWhenDue": None}

    def cheating(self):
        """What a dishonest party can try with what it holds."""
        a, b, deal = self.setup()
        out, claim = {}, deal.digest("claim")
        encrypted = self.release()
        out["claim with the encrypted signature"] = self.refused(
            deal.raw("claim", encrypted[1:], b.sign(claim)), "encrypted signature used as is")
        out["claim signed by Bob twice"] = self.refused(deal.raw("claim", b.sign(claim), b.sign(claim)), "Bob alone")
        out["claim signed by Alice twice"] = self.refused(deal.raw("claim", a.sign(claim), a.sign(claim)), "Alice alone")
        refund = deal.digest("refund")
        out["refund signatures on the claim leaf"] = self.refused(
            deal.raw("claim", a.sign(refund), b.sign(refund)), "signatures moved to another leaf")
        for name, change in {
                "proof of another session": lambda p: p | {"proof": dleag_prove(PrivateKey(b.share), msg32=bytes(32))},
                "altered proof": lambda p: p | {"proof": p["proof"][:33] + ed25519_get_pubkey(get_valid_secret())
                                                + p["proof"][65:]},
                "copied share": lambda p: p | {"proof": a.public()["proof"]}}.items():
            try:
                Party.accept(a, change(b.public()))
            except Fail as error:
                out[name] = str(error)
            else:
                raise Fail(f"accepted: {name}")
        wrong = sa.encrypt_sign(b.signing, deal.digest("recover"), PrivateKey().public_key.format())
        require(not sa.encrypt_verify(sa.xonly(b.signing), deal.digest("recover"), self.a_point, wrong),
                "recover signature for another point accepted")
        out["recover signature for another point"] = "refused before the lock"
        return out


SCENARIOS = ["settlement", "both_refunded", "bob_absent", "alice_absent", "relative_locks", "cheating"]


def main() -> int:
    require_isolation()
    pearld, monero, failed = sys.argv[1], Path(sys.argv[2]), 0
    with open(sys.argv[3], "a") as log, tempfile.TemporaryDirectory(prefix="prl-xmr-") as tmp:
        root = Path(tmp)
        key = EphemeralKey(root, "miner")
        nodes = [Daemon("pearld", pearld, root / f"prl{i}", miner_key=key) for i in range(2)]
        prl, xmr = Pair(*nodes), Monero(monero, root / "xmr")
        try:
            for n in nodes:
                n.start()
            xmr.start()
            prl.mine(120)
            lab = Lab(prl, xmr)
            for name in sys.argv[4:] or SCENARIOS:
                row = {"scenario": name, "pair": "PRL/XMR", "pearld": nodes[0].spec["version"],
                       "pearldSha256": nodes[0].spec["sha256"], "monerod": xmr.version,
                       "monerodSha256": sha256_file(monero / "monerod"), "T1": T1, "T2": T2}
                began = time.monotonic()
                try:
                    row |= {"status": "PASS", "result": getattr(lab, name)()}
                except Exception as error:  # record it and go on with the other scenarios
                    row |= {"status": "FAIL", "error": f"{type(error).__name__}: {error}"[:600]}
                    failed += 1
                row["seconds"] = round(time.monotonic() - began, 1)
                log.write(json.dumps(row) + "\n")
                log.flush()
                print(json.dumps(row), flush=True)
        finally:
            xmr.stop()
            prl.stop()
            key.destroy()
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
