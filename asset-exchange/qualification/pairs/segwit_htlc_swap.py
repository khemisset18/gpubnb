#!/usr/bin/env python3
"""Cross-chain HTLC swap between two SegWit-v0 chains (LTC <-> BTC) on Regtest.

Protocol HTLC_SECRET_HASH_V1, both legs P2WSH with the same SHA-256 hash:
  Alice gives LTC, wants BTC. Bob gives BTC, wants LTC.
  1. Alice draws the secret, locks LTC to (Bob+preimage | Alice after T_long).
  2. Bob checks Alice's lock on the LTC chain, then locks BTC to
     (Alice+preimage | Bob after T_short), with T_short well before T_long.
  3. Alice claims BTC, which publishes the preimage on the BTC chain.
  4. Bob extracts the preimage from the BTC witness and claims LTC.

Scenarios (one JSON line each, also printed):
  happy_path          steps 1-4, both claims confirmed, preimage extracted on-chain
  timeout_ordering    a Bob lock whose timeout is not well before Alice's is refused
  bob_refuses_lock    Alice locks, Bob never locks: Alice refunds LTC after T_long
  alice_vanishes      both lock, Alice never claims: Bob refunds BTC after T_short,
                      Alice refunds LTC after T_long; nobody loses funds
  wrong_amount_lock   Bob refuses an LTC lock that pays less than the agreed amount

Disposable Regtest nodes only (no peers), ephemeral OpenSSL keys, no real funds.
"""
from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "litecoin"))

from candidate_htlc import build_synthetic_htlc_script  # noqa: E402
from native_regtest import EphemeralKey, Fail, Node, require, sats  # noqa: E402
from segwit_v0 import bip143_digest, p2wsh_script_pubkey, serialize_witness_tx  # noqa: E402

COIN = 100_000_000
FEE = 20_000
# Time-lock ordering is checked in expected wall-clock time, because the two
# chains do not share a block interval (Mainnet targets: LTC 150 s, BTC 600 s).
BLOCK_SECONDS = {"litecoin": 150, "bitcoin": 600}
SAFETY_SECONDS = 1800  # Bob's refund must open at least 30 min before Alice's


class Chain:
    def __init__(self, name: str, cli: str, datadir: str):
        self.name = name
        self.node = Node.__new__(Node)
        self.node.base = [cli, "-regtest", f"-datadir={datadir}"]

    def __call__(self, *a, **k):
        return self.node(*a, **k)

    def setup(self):
        info = self("getnetworkinfo")
        require(self("getblockchaininfo")["chain"] == "regtest", f"{self.name}: regtest required")
        require(info["connections"] == 0, f"{self.name}: no peers allowed")
        self("createwallet", "swap")
        self.miner = self("getnewaddress", "miner", "bech32", wallet="swap")
        self("generatetoaddress", 150, self.miner)
        return info["subversion"]

    def mine(self, n=1):
        return self("generatetoaddress", n, self.miner)

    def height(self):
        return self("getblockcount")

    def new_spk(self):
        addr = self("getnewaddress", "dest", "bech32", wallet="swap")
        return bytes.fromhex(self("getaddressinfo", addr, wallet="swap")["scriptPubKey"])

    def lock(self, script: bytes, amount: int) -> dict:
        spk = p2wsh_script_pubkey(script)
        seg = self("decodescript", script.hex())["segwit"]
        addr = seg.get("address") or seg["addresses"][0]
        require(seg["hex"] == spk.hex(), "P2WSH mismatch")
        txid = self("sendtoaddress", addr, str(Decimal(amount) / COIN), wallet="swap")
        self.mine(1)
        return self.find_lock(txid, script, amount)

    def find_lock(self, txid: str, script: bytes, amount: int) -> dict:
        tx = self("getrawtransaction", txid, True)
        outs = [v for v in tx["vout"] if v["scriptPubKey"]["hex"] == p2wsh_script_pubkey(script).hex()]
        require(len(outs) == 1, "exactly one lock output expected")
        return {"txid": txid, "vout": outs[0]["n"], "value": sats(outs[0]["value"]),
                "confirmations": tx.get("confirmations", 0)}

    def spend(self, script, utxo, dest_spk, key, *, branch, preimage=b"", locktime=0):
        inputs = [{"txid": utxo["txid"], "vout": utxo["vout"], "sequence": 0xfffffffe}]
        outputs = [(utxo["value"] - FEE, dest_spk)]
        sig = key.sign(bip143_digest(2, inputs, 0, script, utxo["value"], outputs, locktime))
        stack = [sig, preimage, b"\x01", script] if branch == "claim" else [sig, b"", script]
        return serialize_witness_tx(2, inputs, outputs, [stack], locktime)

    def broadcast(self, raw: bytes) -> str:
        res = self("testmempoolaccept", [raw.hex()])[0]
        require(res["allowed"], f"{self.name}: refused {res.get('reject-reason')}")
        txid = self("sendrawtransaction", raw.hex())
        self.mine(1)
        require(self("getrawtransaction", txid, True)["confirmations"] >= 1, "not confirmed")
        return txid

    def refused(self, raw: bytes) -> str:
        res = self("testmempoolaccept", [raw.hex()])[0]
        require(not res["allowed"], f"{self.name}: unexpectedly accepted")
        return res.get("reject-reason", "")


def extract_preimage(chain: Chain, txid: str, script: bytes, secret_hash: bytes) -> bytes:
    """Bob reads the preimage from the public witness of Alice's claim."""
    tx = chain("getrawtransaction", txid, True)
    for vin in tx["vin"]:
        wit = vin.get("txinwitness", [])
        if len(wit) == 4 and wit[3] == script.hex():
            pre = bytes.fromhex(wit[1])
            if hashlib.sha256(pre).digest() == secret_hash:
                return pre
    raise Fail("preimage not found in claim witness")


def bob_accepts_lock(chain: Chain, txid: str, script: bytes, agreed: int) -> bool:
    seen = chain.find_lock(txid, script, agreed)
    return seen["value"] == agreed and seen["confirmations"] >= 1


def check_timeouts(alice_blocks_ltc: int, bob_blocks_btc: int) -> None:
    alice_s = alice_blocks_ltc * BLOCK_SECONDS["litecoin"]
    bob_s = bob_blocks_btc * BLOCK_SECONDS["bitcoin"]
    require(bob_s + SAFETY_SECONDS <= alice_s,
            f"unsafe time-lock ordering: Bob {bob_s}s, Alice {alice_s}s")


def main() -> int:
    ltc = Chain("litecoin", os.path.join(os.environ["LITECOIN_BIN_DIR"], "litecoin-cli"),
                os.environ["LITECOIN_REGTEST_DATADIR"])
    btc = Chain("bitcoin", os.path.join(os.environ["BITCOIN_BIN_DIR"], "bitcoin-cli"),
                os.environ["BITCOIN_REGTEST_DATADIR"])
    evidence = Path(os.environ.get("PAIR_EVIDENCE", "ltc-btc-swap.jsonl")).open("w")
    results: dict[str, str] = {}

    def record(name, **data):
        results[name] = "PASS"
        line = json.dumps({"pair": "LTC/BTC", "scenario": name, "status": "PASS", **data}, default=str)
        evidence.write(line + "\n")
        evidence.flush()
        print("PAIR PASS", line)

    tmp = Path(tempfile.mkdtemp(prefix="swap-keys-"))
    os.chmod(tmp, 0o700)
    keys = []
    try:
        record("provenance", litecoin=ltc.setup(), bitcoin=btc.setup())
        alice = EphemeralKey(tmp, "alice")
        bob = EphemeralKey(tmp, "bob")
        keys += [alice, bob]
        ltc_amount, btc_amount = 4 * COIN, 1 * COIN

        def scripts(secret_hash, t_ltc, t_btc):
            s_ltc = build_synthetic_htlc_script(secret_hash, bob.public, alice.public, t_ltc)
            s_btc = build_synthetic_htlc_script(secret_hash, alice.public, bob.public, t_btc)
            return s_ltc, s_btc

        # --- happy path ------------------------------------------------------
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        t_ltc, t_btc = ltc.height() + 48, btc.height() + 6
        check_timeouts(t_ltc - ltc.height(), t_btc - btc.height())
        s_ltc, s_btc = scripts(h, t_ltc, t_btc)
        a_lock = ltc.lock(s_ltc, ltc_amount)
        # Bob verifies Alice's lock independently before locking.
        require(bob_accepts_lock(ltc, a_lock["txid"], s_ltc, ltc_amount), "Alice lock not verified")
        b_lock = btc.lock(s_btc, btc_amount)
        claim_btc = btc.broadcast(btc.spend(s_btc, b_lock, btc.new_spk(), alice, branch="claim", preimage=secret))
        pre = extract_preimage(btc, claim_btc, s_btc, h)
        claim_ltc = ltc.broadcast(ltc.spend(s_ltc, a_lock, ltc.new_spk(), bob, branch="claim", preimage=pre))
        record("happy_path", aliceLockLtc=a_lock["txid"], bobLockBtc=b_lock["txid"], aliceClaimBtc=claim_btc,
               bobClaimLtc=claim_ltc, preimageExtractedFromChain=True)

        # --- time-lock ordering ---------------------------------------------
        refused_orders = []
        for alice_blocks, bob_blocks in ((20, 20), (24, 6), (40, 6)):
            try:
                check_timeouts(alice_blocks, bob_blocks)
            except Fail:
                refused_orders.append([alice_blocks, bob_blocks])
        require(refused_orders == [[20, 20], [24, 6]], f"ordering check wrong: {refused_orders}")
        check_timeouts(48, 6)
        record("timeout_ordering", refused=refused_orders, accepted=[[40, 6], [48, 6]],
               blockSeconds=BLOCK_SECONDS, safetySeconds=SAFETY_SECONDS)

        # --- Bob never locks: Alice refunds -----------------------------------
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        t_ltc = ltc.height() + 12
        s_ltc, _ = scripts(h, t_ltc, btc.height() + 4)
        a_lock = ltc.lock(s_ltc, ltc_amount)
        refund = ltc.spend(s_ltc, a_lock, ltc.new_spk(), alice, branch="refund", locktime=t_ltc)
        early = ltc.refused(refund)
        ltc.mine(t_ltc - ltc.height())
        record("bob_refuses_lock", earlyRefundReason=early, aliceRefundLtc=ltc.broadcast(refund))

        # --- Alice vanishes after both locks: both refund ----------------------
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        t_ltc, t_btc = ltc.height() + 48, btc.height() + 6
        check_timeouts(t_ltc - ltc.height(), t_btc - btc.height())
        s_ltc, s_btc = scripts(h, t_ltc, t_btc)
        a_lock = ltc.lock(s_ltc, ltc_amount)
        b_lock = btc.lock(s_btc, btc_amount)
        bob_refund = btc.spend(s_btc, b_lock, btc.new_spk(), bob, branch="refund", locktime=t_btc)
        btc.refused(bob_refund)
        btc.mine(t_btc - btc.height())
        bob_txid = btc.broadcast(bob_refund)
        alice_refund = ltc.spend(s_ltc, a_lock, ltc.new_spk(), alice, branch="refund", locktime=t_ltc)
        ltc.refused(alice_refund)
        ltc.mine(t_ltc - ltc.height())
        record("alice_vanishes", bobRefundBtc=bob_txid, aliceRefundLtc=ltc.broadcast(alice_refund),
               bobRefundBeforeAlice=True)

        # --- Bob refuses an under-funded Alice lock ----------------------------
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        s_ltc, _ = scripts(h, ltc.height() + 48, btc.height() + 6)
        short = ltc.lock(s_ltc, ltc_amount - 1)
        require(not bob_accepts_lock(ltc, short["txid"], s_ltc, ltc_amount), "under-funded lock accepted")
        record("wrong_amount_lock", lockedSats=short["value"], agreedSats=ltc_amount, bobLocks=False)
    finally:
        for k in keys:
            k.destroy()
        try:
            tmp.rmdir()
        except OSError:
            pass
        evidence.write(json.dumps({"scenario": "summary", "results": results, "realFunds": False}) + "\n")
        evidence.close()
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as exc:
        print(f"PAIR FAIL {exc}", file=sys.stderr)
        sys.exit(1)
