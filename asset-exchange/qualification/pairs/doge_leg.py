"""Dogecoin HTLC leg (legacy P2SH, pre-SegWit sighash) for cross-chain pairs.

Same method names as segwit_htlc_swap.Chain so the pair harnesses can drive a
Dogecoin Core 1.14.9 Regtest node the same way as Litecoin or Bitcoin Core.
Dogecoin has no SegWit: the txid of a spend is malleable before it confirms,
so the counter-party looks the claim up by the outpoint it spends, never by
the txid announced by the other side.
"""
from __future__ import annotations

import hashlib
import json
import subprocess
from decimal import Decimal

from native_regtest import Fail, require, sats
from segwit_v0 import compact, dsha, outpoint, serialize_outputs, with_len

COIN = 100_000_000
FEE = 1 * COIN  # 1 DOGE: well above the 1.14.9 relay minimum for a ~300-byte spend


def push(data: bytes) -> bytes:
    if len(data) == 0:
        return b"\x00"
    if len(data) < 0x4c:
        return bytes([len(data)]) + data
    if len(data) <= 0xff:
        return b"\x4c" + bytes([len(data)]) + data
    return b"\x4d" + len(data).to_bytes(2, "little") + data


def p2sh_script_pubkey(script: bytes) -> bytes:
    return b"\xa9\x14" + hashlib.new("ripemd160", hashlib.sha256(script).digest()).digest() + b"\x87"


def serialize_legacy_tx(version, inputs, script_sigs, outputs, locktime) -> bytes:
    out = version.to_bytes(4, "little") + compact(len(inputs))
    for txin, script_sig in zip(inputs, script_sigs):
        out += outpoint(txin["txid"], txin["vout"]) + with_len(script_sig) + txin["sequence"].to_bytes(4, "little")
    return out + compact(len(outputs)) + serialize_outputs(outputs) + locktime.to_bytes(4, "little")


def legacy_sighash(version, inputs, index, script_code, outputs, locktime, hashtype=1) -> bytes:
    require(hashtype == 1, "SIGHASH_ALL only")
    sigs = [script_code if i == index else b"" for i in range(len(inputs))]
    return dsha(serialize_legacy_tx(version, inputs, sigs, outputs, locktime) + hashtype.to_bytes(4, "little"))


class DogeChain:
    name = "dogecoin"

    def __init__(self, cli: str, datadir: str):
        self.base = [cli, "-regtest", f"-datadir={datadir}"]

    def __call__(self, method, *params):
        cmd = self.base + [method] + [p if isinstance(p, str) else json.dumps(p) for p in params]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            raise Fail(f"{method}: {res.stderr.strip()}")
        out = res.stdout.strip()
        try:
            return json.loads(out, parse_float=Decimal)
        except json.JSONDecodeError:
            return out

    def setup(self):
        info = self("getnetworkinfo")
        require(self("getblockchaininfo")["chain"] == "regtest", "dogecoin: regtest required")
        require(info["connections"] == 0, "dogecoin: no peers allowed")
        self.miner = self("getnewaddress")
        self("generatetoaddress", 150, self.miner)
        return info["subversion"]

    def mine(self, n=1):
        return self("generatetoaddress", n, self.miner)

    def height(self):
        return self("getblockcount")

    def new_spk(self):
        return bytes.fromhex(self("validateaddress", self("getnewaddress"))["scriptPubKey"])

    def lock(self, script: bytes, amount: int) -> dict:
        decoded = self("decodescript", script.hex())
        require(decoded["p2sh"] and "OP_CHECKLOCKTIMEVERIFY" in decoded["asm"], "P2SH HTLC expected")
        txid = self("sendtoaddress", decoded["p2sh"], str(Decimal(amount) / COIN))
        self.mine(1)
        return self.find_lock(txid, script, amount)

    def find_lock(self, txid: str, script: bytes, amount: int) -> dict:
        tx = self("getrawtransaction", txid, 1)
        spk = p2sh_script_pubkey(script).hex()
        outs = [v for v in tx["vout"] if v["scriptPubKey"]["hex"] == spk]
        require(len(outs) == 1, "exactly one lock output expected")
        return {"txid": txid, "vout": outs[0]["n"], "value": sats(outs[0]["value"]),
                "confirmations": tx.get("confirmations", 0)}

    def spend(self, script, utxo, dest_spk, key, *, branch, preimage=b"", locktime=0,
              fee=FEE, sequence=0xfffffffe):
        inputs = [{"txid": utxo["txid"], "vout": utxo["vout"], "sequence": sequence}]
        outputs = [(utxo["value"] - fee, dest_spk)]
        if hasattr(key, "sign_spend"):  # external signer: it recomputes the digest and applies its policy
            sig = key.sign_spend(sighash="legacy", script=script, amount=utxo["value"], inputs=inputs,
                                 outputs=outputs, locktime=locktime, branch=branch)
        else:
            sig = key.sign(legacy_sighash(1, inputs, 0, script, outputs, locktime))
        if branch == "claim":
            script_sig = push(sig) + push(preimage) + b"\x51" + push(script)
        else:
            script_sig = push(sig) + b"\x00" + push(script)
        return serialize_legacy_tx(1, inputs, [script_sig], outputs, locktime)

    def broadcast(self, raw: bytes) -> str:
        txid = self("sendrawtransaction", raw.hex())
        self.mine(1)
        require(self("getrawtransaction", txid, 1)["confirmations"] >= 1, "not confirmed")
        return txid

    def refused(self, raw: bytes) -> str:
        try:
            self("sendrawtransaction", raw.hex())
        except Fail as error:
            return str(error)[:200]
        raise Fail("dogecoin: unexpectedly accepted")

    def extract_preimage(self, lock: dict, script: bytes, secret_hash: bytes) -> bytes:
        """Find the confirmed spend of the lock outpoint (txid-agnostic) and read its preimage."""
        require(self("gettxout", lock["txid"], lock["vout"]) in (None, ""), "lock outpoint still unspent")
        tip = self.height()
        for height in range(tip, max(tip - 20, 0), -1):
            block = self("getblock", self("getblockhash", height), True)
            for txid in block["tx"]:
                tx = self("getrawtransaction", txid, 1)
                for vin in tx["vin"]:
                    if vin.get("txid") == lock["txid"] and vin.get("vout") == lock["vout"]:
                        parts = vin["scriptSig"]["asm"].split()
                        for item in parts:
                            try:
                                pre = bytes.fromhex(item)
                            except ValueError:
                                continue
                            if len(pre) == 32 and hashlib.sha256(pre).digest() == secret_hash:
                                return pre
        raise Fail("preimage not found in a spend of the lock outpoint")
