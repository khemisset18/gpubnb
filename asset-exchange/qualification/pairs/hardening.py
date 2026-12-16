"""Adversarial helpers shared by the pair harnesses (Regtest only).

Works with segwit_htlc_swap.Chain (Litecoin, Bitcoin Core) and
doge_leg.DogeChain (Dogecoin Core): both expose chain(method, *params),
height(), mine(n) and spend(..., fee=, sequence=).

  MIN_CONF            confirmations a counter-party requires on the other
                      side's lock before locking its own funds
  lock_depth()        the lock is only accepted at MIN_CONF; a reorg that
                      removes the lock block drops it back to 0 and the
                      counter-party refuses again until it is re-mined
  reorg_out()         invalidate the block holding a transaction (one-node
                      reorg); Core puts the transaction back in its mempool
  preimage_by_outpoint()
                      find, in the mempool or in recent blocks, any spend of
                      the lock outpoint and read the preimage from its
                      witness or scriptSig: txid-agnostic, so it survives a
                      fee bump (RBF) or DOGE malleability
"""
from __future__ import annotations

import hashlib

from native_regtest import Fail, require

MIN_CONF = 2
RBF_SEQUENCE = 0xfffffffd  # BIP125 opt-in, below the final-locktime value
LOW_FEE = {"litecoin": 3_000, "bitcoin": 300, "dogecoin": 1_000_000}
NORMAL_FEE = {"litecoin": 20_000, "bitcoin": 20_000, "dogecoin": 100_000_000}
UNRELAYABLE_FEE = 1


def tx(chain, txid):
    return chain("getrawtransaction", txid, 1)


def confirmations(chain, txid) -> int:
    return int(tx(chain, txid).get("confirmations", 0))


def lock_depth(chain, txid) -> int:
    return confirmations(chain, txid)


def accepts_lock(chain, lock, script, amount, min_conf=MIN_CONF) -> bool:
    seen = chain.find_lock(lock["txid"], script, amount)
    return seen["value"] == amount and seen["confirmations"] >= min_conf


def mempool(chain) -> list[str]:
    return list(chain("getrawmempool"))


def reorg_out(chain, txid) -> str:
    """Invalidate the block that holds txid; return that block hash."""
    block = tx(chain, txid).get("blockhash")
    require(block, f"{chain.name}: {txid} not confirmed")
    chain("invalidateblock", block)
    require(confirmations(chain, txid) == 0, f"{chain.name}: tx still confirmed after reorg")
    return block


def mine_fresh(chain, n: int):
    """Mine to a new address: after invalidateblock, mining the same template
    to the same address can rebuild the very block that was invalidated."""
    addr = chain("getnewaddress") if chain.name == "dogecoin" else chain("getnewaddress", wallet="swap")
    return chain("generatetoaddress", n, addr)


def remine_and_check(chain, txid, old_block) -> str:
    mine_fresh(chain, 2)
    info = tx(chain, txid)
    require(info.get("confirmations", 0) >= 1 and info.get("blockhash") != old_block,
            f"{chain.name}: tx not re-confirmed on the new branch")
    return info["blockhash"]


def broadcast_only(chain, raw: bytes) -> str:
    return chain("sendrawtransaction", raw.hex())


def refused_reason(chain, raw: bytes) -> str:
    try:
        chain("sendrawtransaction", raw.hex())
    except Fail as error:
        return str(error).replace("\n", " ")[:200]
    raise Fail(f"{chain.name}: transaction unexpectedly accepted")


def fee_ladder(chain, build) -> dict:
    """Claim under fee pressure. build(fee, sequence) -> raw signed spend.

    1. a near-zero fee spend is probed: Litecoin and Bitcoin Core refuse it
       (min relay fee); Dogecoin 1.14 may still admit it as a free
       high-priority transaction, which is recorded, not hidden;
    2. a low but relayable fee spend (BIP125 opt-in) enters the mempool;
    3. a normal-fee replacement evicts every earlier version.
    All versions signal RBF, so an early cheap version cannot pin the claim.
    """
    out = {"probeFee": UNRELAYABLE_FEE}
    try:
        out["probeAcceptedTxid"] = chain("sendrawtransaction", build(UNRELAYABLE_FEE, RBF_SEQUENCE).hex())
    except Fail as error:
        out["probeRefused"] = str(error).replace("\n", " ")[:200]
    out["low"] = broadcast_only(chain, build(LOW_FEE[chain.name], RBF_SEQUENCE))
    require(out["low"] in mempool(chain), f"{chain.name}: low-fee claim not in mempool")
    try:
        out["high"] = broadcast_only(chain, build(NORMAL_FEE[chain.name], RBF_SEQUENCE))
    except Fail as error:
        # Litecoin Core 0.21 does not relay replacements at all: the claim
        # cannot be bumped by RBF, so the claimer pays for it with a child
        # (CPFP) spending the claim output it controls.
        require("conflict" in str(error), f"{chain.name}: unexpected replacement error {error}")
        out["rbfRefused"] = str(error).replace("\n", " ")[:160]
        out["cpfpChild"] = cpfp(chain, out["low"])
        pool = mempool(chain)
        require(out["low"] in pool and out["cpfpChild"] in pool, f"{chain.name}: CPFP package not in mempool")
        out["high"] = out["low"]
        out["fees"] = {"low": LOW_FEE[chain.name], "cpfpChild": NORMAL_FEE[chain.name]}
        return out
    pool = mempool(chain)
    require(out["high"] in pool and out["low"] not in pool
            and out.get("probeAcceptedTxid") not in pool, f"{chain.name}: replacement did not evict earlier claims")
    out["fees"] = {"low": LOW_FEE[chain.name], "normal": NORMAL_FEE[chain.name]}
    return out


def cpfp(chain, parent_txid: str) -> str:
    """Child-pays-for-parent: spend output 0 of the parent (a wallet address)
    with a normal fee so that miners take the pair together."""
    from decimal import Decimal
    value = Decimal(str(tx(chain, parent_txid)["vout"][0]["value"]))
    fee = Decimal(NORMAL_FEE[chain.name]) / Decimal(100_000_000)
    wallet = {} if chain.name == "dogecoin" else {"wallet": "swap"}
    addr = chain("getnewaddress", **wallet)
    raw = chain("createrawtransaction", [{"txid": parent_txid, "vout": 0}], {addr: str(value - fee)})
    signer = "signrawtransaction" if chain.name == "dogecoin" else "signrawtransactionwithwallet"
    signed = chain(signer, raw, **wallet)
    require(signed["complete"], f"{chain.name}: CPFP child not signed by the claimer's wallet")
    return chain("sendrawtransaction", signed["hex"])


def _pushes_from_vin(vin) -> list[bytes]:
    items = list(vin.get("txinwitness", []))
    items += vin.get("scriptSig", {}).get("asm", "").split()
    out = []
    for item in items:
        try:
            out.append(bytes.fromhex(item))
        except ValueError:
            continue
    return out


def preimage_by_outpoint(chain, lock: dict, secret_hash: bytes, depth: int = 20) -> tuple[bytes, str, str]:
    """Return (preimage, spending txid, where) for any spend of the lock outpoint."""
    candidates = [(t, "mempool") for t in mempool(chain)]
    tip = chain.height()
    for height in range(tip, max(tip - depth, 0), -1):
        block = chain("getblock", chain("getblockhash", height), 1)
        candidates += [(t, f"block {height}") for t in block["tx"]]
    for txid, where in candidates:
        for vin in tx(chain, txid)["vin"]:
            if vin.get("txid") == lock["txid"] and vin.get("vout") == lock["vout"]:
                for item in _pushes_from_vin(vin):
                    if len(item) == 32 and hashlib.sha256(item).digest() == secret_hash:
                        return item, txid, where
    raise Fail(f"{chain.name}: no spend of the lock outpoint carries the preimage")
