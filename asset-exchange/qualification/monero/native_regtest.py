#!/usr/bin/env python3
"""Monero Regtest qualification: XMR_PROOF_ONLY_V1 (M1/M2/M3 native evidence).

Runs ONLY against a disposable `monerod --regtest --offline` and local
`monero-wallet-rpc` processes started by the CI job. Wallets are throw-away
Regtest wallets with no seed recorded. No Mainnet daemon, no real XMR.

What this qualifies (non-custodial evidence model, no swap):
  provenance        daemon version, regtest/offline, no peers
  fund              coinbase maturity then a 1 XMR transfer A -> B
  tx_key_proof      third party verifies amount received with check_tx_key
  tx_key_negative   same tx key against another address proves 0
  out_proof         sender OutProofV2 valid; tampered message refused
  in_proof          recipient InProofV2 valid without the tx key
  reserve_proof     recipient proves >= amount without revealing spend key
  ownership_sig     address ownership signature (self-hosted address check)
  view_only         view-key wallet sees the payment and cannot spend
  lock_window       received funds stay locked for 10 blocks

What it does NOT qualify: XMR<->BTC/LTC atomic swaps, Mainnet, fees, or any
CASP use. See docs/asset-exchange/XMR_REGTEST_PROOFS_2026-12-15.md.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.request
from pathlib import Path

ATOMIC = 10 ** 12
AMOUNT = 1 * ATOMIC


class Fail(Exception):
    pass


def require(ok: bool, msg: str) -> None:
    if not ok:
        raise Fail(msg)


def rpc(port: int, method: str, params: dict | None = None, *, allow_error: bool = False):
    body = json.dumps({"jsonrpc": "2.0", "id": "0", "method": method, "params": params or {}}).encode()
    req = urllib.request.Request(f"http://127.0.0.1:{port}/json_rpc", data=body,
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read())
    if "error" in data:
        if allow_error:
            return {"__error__": data["error"]}
        raise Fail(f"{method}: {data['error']}")
    return data["result"]



def pool_size(port: int) -> int:
    req = urllib.request.Request(f"http://127.0.0.1:{port}/get_transaction_pool_hashes", data=b"{}",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return len(json.loads(resp.read()).get("tx_hashes") or [])


def main() -> int:
    d = int(os.environ.get("MONEROD_RPC_PORT", "18081"))
    wa = int(os.environ.get("WALLET_A_PORT", "18083"))
    wb = int(os.environ.get("WALLET_B_PORT", "18084"))
    wc = int(os.environ.get("WALLET_C_PORT", "18085"))
    evidence = Path(os.environ.get("XMR_EVIDENCE", "xmr-native.jsonl"))
    log = evidence.open("w")
    results: dict[str, str] = {}

    def record(name: str, **data) -> None:
        results[name] = "PASS"
        log.write(json.dumps({"scenario": name, "status": "PASS", **data}) + "\n")
        log.flush()
        print(f"XMR_NATIVE PASS {name}")

    def mine(n: int, address: str) -> int:
        res = rpc(d, "generateblocks", {"amount_of_blocks": n, "wallet_address": address})
        return res["height"]

    def height() -> int:
        return rpc(d, "get_block_count")["count"]

    try:
        info = rpc(d, "get_info")
        require(info.get("nettype") in ("fakechain", "regtest") and not info.get("mainnet")
                and not info.get("testnet") and not info.get("stagenet"),
                f"regtest (fakechain) required, got {info.get('nettype')}")
        require(info["outgoing_connections_count"] == 0 and info["incoming_connections_count"] == 0,
                "no peers allowed")
        version = rpc(d, "get_version")
        record("provenance", nettype=info["nettype"], daemonVersion=version["version"],
               release=version.get("release"), offline=info.get("offline"))

        for port, name in ((wa, "alice"), (wb, "bob")):
            rpc(port, "create_wallet", {"filename": name, "password": "", "language": "English"})
        addr_a = rpc(wa, "get_address")["address"]
        # Unrelated third address (Carol) for negative proofs; wallet C is reused below
        # for the view-only wallet. The sender's change output goes to addr_a, so a tx key
        # legitimately proves an amount to addr_a: negative checks must use Carol.
        rpc(wc, "create_wallet", {"filename": "carol", "password": "", "language": "English"})
        addr_c = rpc(wc, "get_address")["address"]
        rpc(wc, "close_wallet")
        addr_b = rpc(wb, "get_address")["address"]

        mine(120, addr_a)  # coinbase unlocks after 60 blocks; leaves decoys for ring 16
        rpc(wa, "refresh")
        bal = rpc(wa, "get_balance")
        require(bal["unlocked_balance"] > AMOUNT, "miner wallet has no unlocked funds")

        tx = rpc(wa, "transfer", {"destinations": [{"amount": AMOUNT, "address": addr_b}],
                                  "get_tx_key": True, "priority": 0})
        txid, tx_key = tx["tx_hash"], tx["tx_key"]
        tx_height = mine(1, addr_a)
        record("fund", txid=txid, amountAtomic=AMOUNT, feeAtomic=tx["fee"], height=tx_height)

        # lock window: funds visible but locked for 10 blocks
        rpc(wb, "refresh")
        b = rpc(wb, "get_balance")
        require(b["balance"] == AMOUNT and b["unlocked_balance"] == 0,
                f"expected locked receipt, got {b}")
        mine(10, addr_a)
        rpc(wb, "refresh")
        b2 = rpc(wb, "get_balance")
        require(b2["unlocked_balance"] == AMOUNT, f"funds not unlocked after 10 blocks: {b2}")
        record("lock_window", lockedBalanceAfter1=b["balance"], unlockedAfter11=b2["unlocked_balance"])

        # tx key proof checked by a third party (wallet A only holds public data here)
        chk = rpc(wa, "check_tx_key", {"txid": txid, "tx_key": tx_key, "address": addr_b})
        require(chk["received"] == AMOUNT and not chk["in_pool"] and chk["confirmations"] >= 10,
                f"check_tx_key mismatch: {chk}")
        record("tx_key_proof", received=chk["received"], confirmations=chk["confirmations"])

        neg = rpc(wa, "check_tx_key", {"txid": txid, "tx_key": tx_key, "address": addr_c})
        require(neg["received"] == 0, "tx key proved a payment to the wrong address")
        record("tx_key_negative", receivedByUnrelatedAddress=neg["received"])

        msg = "gpubnb-xmr-proof-v1:" + txid
        outp = rpc(wa, "get_tx_proof", {"txid": txid, "address": addr_b, "message": msg})["signature"]
        require(outp.startswith("OutProofV2"), "OutProofV2 expected")
        ok = rpc(wb, "check_tx_proof", {"txid": txid, "address": addr_b, "message": msg, "signature": outp})
        require(ok["good"] and ok["received"] == AMOUNT, f"out proof invalid: {ok}")
        bad = rpc(wb, "check_tx_proof", {"txid": txid, "address": addr_b, "message": msg + "x",
                                         "signature": outp}, allow_error=True)
        require("__error__" in bad or not bad.get("good"), "tampered message accepted")
        record("out_proof", prefix=outp[:10], tamperedMessageRefused=True)

        inp = rpc(wb, "get_tx_proof", {"txid": txid, "address": addr_b, "message": msg})["signature"]
        require(inp.startswith("InProofV2"), "InProofV2 expected")
        ok = rpc(wa, "check_tx_proof", {"txid": txid, "address": addr_b, "message": msg, "signature": inp})
        require(ok["good"] and ok["received"] == AMOUNT, f"in proof invalid: {ok}")
        record("in_proof", prefix=inp[:9])

        rp = rpc(wb, "get_reserve_proof", {"all": False, "account_index": 0, "amount": AMOUNT,
                                           "message": msg})["signature"]
        ok = rpc(wa, "check_reserve_proof", {"address": addr_b, "message": msg, "signature": rp})
        require(ok["good"] and ok["total"] >= AMOUNT and ok["spent"] == 0, f"reserve proof invalid: {ok}")
        bad = rpc(wa, "check_reserve_proof", {"address": addr_c, "message": msg, "signature": rp},
                  allow_error=True)
        require("__error__" in bad or not bad.get("good"), "reserve proof valid for another address")
        record("reserve_proof", total=ok["total"], spent=ok["spent"], otherAddressRefused=True)

        challenge = "gpubnb-self-hosted-address-check:" + str(int(time.time()))
        sig = rpc(wb, "sign", {"data": challenge})["signature"]
        v = rpc(wa, "verify", {"data": challenge, "address": addr_b, "signature": sig})
        require(v["good"], "ownership signature invalid")
        v2 = rpc(wa, "verify", {"data": challenge, "address": addr_c, "signature": sig})
        require(not v2["good"], "ownership signature valid for another address")
        record("ownership_sig", sigPrefix=sig[:6], otherAddressRefused=True)

        view = rpc(wb, "query_key", {"key_type": "view_key"})["key"]
        rpc(wc, "generate_from_keys", {"restore_height": 0, "filename": "bob-view", "address": addr_b,
                                       "viewkey": view, "password": ""})
        rpc(wc, "refresh")
        incoming = rpc(wc, "incoming_transfers", {"transfer_type": "all"}).get("transfers", [])
        require(any(t["tx_hash"] == txid and t["amount"] == AMOUNT for t in incoming),
                "view-only wallet does not see the payment")
        # A view-only wallet can only prepare an UNSIGNED transaction set (cold-signing
        # model). It must not sign nor relay; the spend key holder (Bob) signs.
        pool_before = pool_size(d)
        prep = rpc(wc, "transfer", {"destinations": [{"amount": ATOMIC // 10, "address": addr_c}]},
                   allow_error=True)
        if "__error__" in prep:
            record("view_only", seesPayment=True, prepareRefused=prep["__error__"].get("message", "")[:160])
        else:
            require(prep.get("unsigned_txset") and not prep.get("tx_blob"),
                    f"view-only wallet produced a signed transaction: {sorted(prep)}")
            selfsign = rpc(wc, "sign_transfer", {"unsigned_txset": prep["unsigned_txset"]}, allow_error=True)
            require("__error__" in selfsign, "view-only wallet signed its own unsigned set")
            pool_after = pool_size(d)
            require(pool_after == pool_before, "view-only wallet relayed a transaction")
            signed = rpc(wb, "sign_transfer", {"unsigned_txset": prep["unsigned_txset"]})
            sub = rpc(wc, "submit_transfer", {"tx_data_hex": signed["signed_txset"]})
            mine(1, addr_a)
            rpc(wa, "refresh")
            cold_txid = sub["tx_hash_list"][0]
            record("view_only", seesPayment=True, unsignedOnly=True,
                   selfSignRefused=selfsign["__error__"].get("message", "")[:160],
                   relayedByViewOnly=False, coldSignedBySpendKeyHolder=cold_txid)
    finally:
        log.write(json.dumps({"scenario": "summary", "results": results, "realFunds": False,
                              "mainnet": False, "swapQualified": False, "qualified": False}) + "\n")
        log.close()
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as exc:
        print(f"XMR_NATIVE FAIL {exc}", file=sys.stderr)
        sys.exit(1)
