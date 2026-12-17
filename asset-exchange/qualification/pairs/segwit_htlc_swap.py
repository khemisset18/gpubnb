#!/usr/bin/env python3
"""Cross-chain HTLC swap on Regtest: Alice's long leg on LTC or BTC (P2WSH), Bob's short leg on BTC
(P2WSH) or DOGE (legacy P2SH, doge_leg.DogeChain).

PAIR_LONG selects Alice's chain: litecoin (default) or bitcoin. PAIR_SHORT selects Bob's chain:
bitcoin (default) or dogecoin.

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
BLOCK_SECONDS = {"litecoin": 150, "bitcoin": 600, "dogecoin": 60}
BOB_LOCK_BLOCKS = {"bitcoin": 6, "dogecoin": 30}
BOB_AMOUNT = {"bitcoin": 1 * 100_000_000, "dogecoin": 1000 * 100_000_000}
# (refused, accepted) Alice/Bob block counts for the ordering scenario
ORDER_GRID = {"bitcoin": ([[20, 20], [24, 6]], [[40, 6], [48, 6]]),
              "dogecoin": ([[12, 30], [20, 30]], [[24, 30], [48, 30]]),
              # BTC (long, 600 s blocks) against DOGE (short, 60 s blocks)
              ("bitcoin", "dogecoin"): ([[3, 30], [5, 30]], [[6, 30], [12, 30]])}
# Alice's (long) lock, in blocks of her own chain. PAIR_LONG selects her chain.
ALICE_LOCK_BLOCKS = {"litecoin": 48, "bitcoin": 12}
LONG_TICKER = {"litecoin": "LTC", "bitcoin": "BTC"}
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

    def spend(self, script, utxo, dest_spk, key, *, branch, preimage=b"", locktime=0,
              fee=FEE, sequence=0xfffffffe):
        inputs = [{"txid": utxo["txid"], "vout": utxo["vout"], "sequence": sequence}]
        outputs = [(utxo["value"] - fee, dest_spk)]
        if hasattr(key, "sign_spend"):  # external signer: it recomputes the digest and applies its policy
            sig = key.sign_spend(sighash="bip143", script=script, amount=utxo["value"], inputs=inputs,
                                 outputs=outputs, locktime=locktime, branch=branch)
        else:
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


def extract_preimage(chain: Chain, txid: str, script: bytes, secret_hash: bytes, lock: dict | None = None) -> bytes:
    """Bob reads the preimage from the public witness (or scriptSig) of Alice's claim."""
    if hasattr(chain, "extract_preimage"):
        return chain.extract_preimage(lock, script, secret_hash)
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


def check_timeouts(alice_blocks_ltc: int, bob_blocks_btc: int, short: str = "bitcoin",
                   long: str = "litecoin") -> None:
    alice_s = alice_blocks_ltc * BLOCK_SECONDS[long]
    bob_s = bob_blocks_btc * BLOCK_SECONDS[short]
    require(bob_s + SAFETY_SECONDS <= alice_s,
            f"unsafe time-lock ordering: Bob {bob_s}s, Alice {alice_s}s")


def main() -> int:
    long = os.environ.get("PAIR_LONG", "litecoin")
    require(long in ALICE_LOCK_BLOCKS, f"unsupported PAIR_LONG {long}")
    ltc = Chain(long, os.path.join(os.environ[f"{long.upper()}_BIN_DIR"], f"{long}-cli"),
                os.environ[f"{long.upper()}_REGTEST_DATADIR"])
    alice_blocks = ALICE_LOCK_BLOCKS[long]
    short = os.environ.get("PAIR_SHORT", "bitcoin")
    require(short != long, "PAIR_LONG and PAIR_SHORT must differ")
    if short == "dogecoin":
        from doge_leg import DogeChain
        btc = DogeChain(os.path.join(os.environ["DOGECOIN_BIN_DIR"], "dogecoin-cli"),
                        os.environ["DOGECOIN_REGTEST_DATADIR"])
    else:
        btc = Chain("bitcoin", os.path.join(os.environ["BITCOIN_BIN_DIR"], "bitcoin-cli"),
                    os.environ["BITCOIN_REGTEST_DATADIR"])
    pair = LONG_TICKER[long] + "/" + {"bitcoin": "BTC", "dogecoin": "DOGE"}[short]
    bob_blocks = BOB_LOCK_BLOCKS[short]
    evidence = Path(os.environ.get("PAIR_EVIDENCE", pair.replace("/", "-").lower() + "-swap.jsonl")).open("w")
    results: dict[str, str] = {}

    def record(name, **data):
        results[name] = "PASS"
        line = json.dumps({"pair": pair, "scenario": name, "status": "PASS", **data}, default=str)
        evidence.write(line + "\n")
        evidence.flush()
        print("PAIR PASS", line)

    tmp = Path(tempfile.mkdtemp(prefix="swap-keys-"))
    os.chmod(tmp, 0o700)
    keys = []
    try:
        record("provenance", **{long: ltc.setup()}, counterChain=short, counterNode=btc.setup())
        alice = EphemeralKey(tmp, "alice")
        bob = EphemeralKey(tmp, "bob")
        keys += [alice, bob]
        ltc_amount, btc_amount = 4 * COIN, BOB_AMOUNT[short]
        match = None
        if os.environ.get("PAIR_MATCH"):
            # Amounts come from a match computed by two order-book nodes over the gossip
            # transport (p2p-node/tools/regtest-match.mjs), not from constants.
            match = json.loads(Path(os.environ["PAIR_MATCH"]).read_text())
            require(match["long"]["chain"] == long and match["short"]["chain"] == short, "match is for another pair")
            require(match["custody"] == "NONE" and set(match["feesAtomic"]) == {"0"}, "match is not free and non-custodial")
            ltc_amount, btc_amount = int(match["long"]["amountAtomic"]), int(match["short"]["amountAtomic"])
            record("book_match", matchId=match["matchId"], bookDigest=match["bookDigest"],
                   transport=match["transport"], protocol=match["protocol"], feesAtomic=match["feesAtomic"],
                   longAmount=ltc_amount, shortAmount=btc_amount,
                   settlementAllowedCommercially=match["settlementAllowedCommercially"], labOnly=True)

        def scripts(secret_hash, t_ltc, t_btc):
            s_ltc = build_synthetic_htlc_script(secret_hash, bob.public, alice.public, t_ltc)
            s_btc = build_synthetic_htlc_script(secret_hash, alice.public, bob.public, t_btc)
            return s_ltc, s_btc

        # --- happy path ------------------------------------------------------
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        t_ltc, t_btc = ltc.height() + alice_blocks, btc.height() + bob_blocks
        check_timeouts(t_ltc - ltc.height(), t_btc - btc.height(), short, long)
        s_ltc, s_btc = scripts(h, t_ltc, t_btc)
        a_lock = ltc.lock(s_ltc, ltc_amount)
        # Bob verifies Alice's lock independently before locking.
        require(bob_accepts_lock(ltc, a_lock["txid"], s_ltc, ltc_amount), "Alice lock not verified")
        b_lock = btc.lock(s_btc, btc_amount)
        claim_btc = btc.broadcast(btc.spend(s_btc, b_lock, btc.new_spk(), alice, branch="claim", preimage=secret))
        pre = extract_preimage(btc, claim_btc, s_btc, h, b_lock)
        claim_ltc = ltc.broadcast(ltc.spend(s_ltc, a_lock, ltc.new_spk(), bob, branch="claim", preimage=pre))
        record("happy_path", aliceLockLtc=a_lock["txid"], bobLockBtc=b_lock["txid"], aliceClaimCounter=claim_btc,
               bobClaimLtc=claim_ltc, preimageExtractedFromChain=True,
               fromBookMatch=match["matchId"] if match else None)

        # --- time-lock ordering ---------------------------------------------
        grid = ORDER_GRID[(long, short)] if long != "litecoin" else ORDER_GRID[short]
        refused_orders = []
        for a_blocks, b_blocks in grid[0] + grid[1]:
            try:
                check_timeouts(a_blocks, b_blocks, short, long)
            except Fail:
                refused_orders.append([a_blocks, b_blocks])
        require(refused_orders == grid[0], f"ordering check wrong: {refused_orders}")
        record("timeout_ordering", refused=refused_orders, accepted=grid[1],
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
        t_ltc, t_btc = ltc.height() + alice_blocks, btc.height() + bob_blocks
        check_timeouts(t_ltc - ltc.height(), t_btc - btc.height(), short, long)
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
        s_ltc, _ = scripts(h, ltc.height() + alice_blocks, btc.height() + bob_blocks)
        underfunded = ltc.lock(s_ltc, ltc_amount - 1)
        require(not bob_accepts_lock(ltc, underfunded["txid"], s_ltc, ltc_amount), "under-funded lock accepted")
        record("wrong_amount_lock", lockedSats=underfunded["value"], agreedSats=ltc_amount, bobLocks=False)

        # --- hardening: reorg of Alice's lock and of Alice's counter-chain claim ---
        import hardening as H
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        t_ltc, t_btc = ltc.height() + alice_blocks, btc.height() + bob_blocks
        s_ltc, s_btc = scripts(h, t_ltc, t_btc)
        a_lock = ltc.lock(s_ltc, ltc_amount)
        require(not H.accepts_lock(ltc, a_lock, s_ltc, ltc_amount), "lock accepted at 1 confirmation")
        lock_block = H.reorg_out(ltc, a_lock["txid"])
        require(a_lock["txid"] in H.mempool(ltc), "reorged lock not back in mempool")
        require(not H.accepts_lock(ltc, a_lock, s_ltc, ltc_amount), "reorged lock still accepted")
        H.mine_fresh(ltc, H.MIN_CONF)
        require(H.accepts_lock(ltc, a_lock, s_ltc, ltc_amount), "lock not accepted at MIN_CONF")
        b_lock = btc.lock(s_btc, btc_amount)
        claim_txid = btc.broadcast(btc.spend(s_btc, b_lock, btc.new_spk(), alice, branch="claim", preimage=secret))
        pre, _, where = H.preimage_by_outpoint(btc, b_lock, h)
        claim_block = H.reorg_out(btc, claim_txid)
        require(claim_txid in H.mempool(btc), "reorged claim not back in mempool")
        bob_claim = ltc.broadcast(ltc.spend(s_ltc, a_lock, ltc.new_spk(), bob, branch="claim", preimage=pre))
        new_block = H.remine_and_check(btc, claim_txid, claim_block)
        record("reorg_lock_and_claim", minConf=H.MIN_CONF, lockRefusedAt1Conf=True, lockReorgedOut=lock_block,
               lockRefusedAfterReorg=True, preimageFoundIn=where, counterClaimReorgedOut=claim_block,
               counterClaimBackInMempool=True, bobClaimLtcDuringReorg=bob_claim, counterClaimReconfirmed=new_block)

        # --- hardening: fees, congestion and replacement (RBF) ---------------------
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        t_ltc, t_btc = ltc.height() + alice_blocks, btc.height() + bob_blocks
        s_ltc, s_btc = scripts(h, t_ltc, t_btc)
        a_lock = ltc.lock(s_ltc, ltc_amount)
        ltc.mine(H.MIN_CONF - 1)
        require(H.accepts_lock(ltc, a_lock, s_ltc, ltc_amount), "lock not accepted")
        b_lock = btc.lock(s_btc, btc_amount)
        dest = btc.new_spk()
        alice_fees = H.fee_ladder(btc, lambda fee, seq: btc.spend(s_btc, b_lock, dest, alice, branch="claim",
                                                                 preimage=secret, fee=fee, sequence=seq))
        pre, seen_txid, where = H.preimage_by_outpoint(btc, b_lock, h)
        require(seen_txid == alice_fees["high"] and where == "mempool", "preimage not visible in mempool")
        btc.mine(1)
        require(H.confirmations(btc, alice_fees["high"]) >= 1, "replacement not confirmed")
        bob_dest = ltc.new_spk()
        bob_fees = H.fee_ladder(ltc, lambda fee, seq: ltc.spend(s_ltc, a_lock, bob_dest, bob, branch="claim",
                                                               preimage=pre, fee=fee, sequence=seq))
        ltc.mine(1)
        require(H.confirmations(ltc, bob_fees["high"]) >= 1, "Bob's claim not confirmed")
        record("fees_and_rbf", aliceCounterClaim=alice_fees, preimageSeenInMempool=True, bobClaimLtc=bob_fees)

        # --- hardening: external signers (keys outside the harness process) --------
        from external_signer import ExternalKey
        # Each signer spends on both chains (a claim on one, a refund on the other),
        # so its fee cap covers the larger of the two normal fees.
        cap = max(H.NORMAL_FEE[btc.name], H.NORMAL_FEE[ltc.name])
        ext_a = ExternalKey(max_fee=cap)  # Alice: claims the counter leg, refunds LTC
        ext_b = ExternalKey(max_fee=cap)  # Bob: claims LTC, refunds the counter leg
        keys += [ext_a, ext_b]
        a_dest, a_refund_dest = btc.new_spk(), ltc.new_spk()
        b_dest, b_refund_dest = ltc.new_spk(), btc.new_spk()
        for k, spks in ((ext_a, (a_dest, a_refund_dest)), (ext_b, (b_dest, b_refund_dest))):
            for spk in spks:
                k.allow(spk)
            k.seal()
        secret = os.urandom(32)
        h = hashlib.sha256(secret).digest()
        t_ltc, t_btc = ltc.height() + alice_blocks, btc.height() + bob_blocks
        check_timeouts(t_ltc - ltc.height(), t_btc - btc.height(), btc.name, long)
        s_ltc = build_synthetic_htlc_script(h, ext_b.public, ext_a.public, t_ltc)
        s_btc = build_synthetic_htlc_script(h, ext_a.public, ext_b.public, t_btc)
        a_lock = ltc.lock(s_ltc, ltc_amount)
        ltc.mine(H.MIN_CONF - 1)
        b_lock = btc.lock(s_btc, btc_amount)
        refusals = {}
        attempts = {
            "redirectToUnallowedOutput": lambda: btc.spend(s_btc, b_lock, btc.new_spk(), ext_a, branch="claim",
                                                           preimage=secret),
            "feeAboveCap": lambda: btc.spend(s_btc, b_lock, a_dest, ext_a, branch="claim", preimage=secret,
                                             fee=cap * 10),
            "refundBeforeScriptHeight": lambda: btc.spend(s_btc, b_lock, b_refund_dest, ext_b, branch="refund",
                                                          locktime=t_btc - 1),
        }
        for name_, attempt in attempts.items():
            try:
                attempt()
                raise RuntimeError(f"external signer signed {name_}")
            except Fail as error:
                refusals[name_] = str(error)[:160]
        expected = {"redirectToUnallowedOutput": "did not allow", "feeAboveCap": "outside",
                    "refundBeforeScriptHeight": "below script height"}
        for name_, marker in expected.items():
            require(marker in refusals[name_], f"{name_} refused for the wrong reason: {refusals[name_]}")
        tampered = ext_a.try_sign(sighash="bip143", script=b"\x51", amount=btc_amount, inputs=[],
                                  outputs=[(btc_amount - 1000, a_dest)], locktime=0, branch="claim")
        require("refused" in tampered, "external signer signed a non-HTLC script")
        refusals["nonTemplateScript"] = tampered["refused"][:160]
        claim_counter = btc.broadcast(btc.spend(s_btc, b_lock, a_dest, ext_a, branch="claim", preimage=secret))
        pre = extract_preimage(btc, claim_counter, s_btc, h, b_lock)
        claim_ltc = ltc.broadcast(ltc.spend(s_ltc, a_lock, b_dest, ext_b, branch="claim", preimage=pre))
        record("external_signer", signerProcesses=2, harnessHoldsKeys=False, refusals=refusals,
               aliceClaimCounter=claim_counter, bobClaimLtc=claim_ltc)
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
