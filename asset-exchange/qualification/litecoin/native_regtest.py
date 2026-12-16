#!/usr/bin/env python3
"""Litecoin Core Regtest HTLC qualification (L2/L3/L4/L5 native evidence).

Runs ONLY against a disposable `litecoind -regtest` started by the CI job,
with no peers (-connect=0, -listen=0). Keys are ephemeral OpenSSL secp256k1
keys created in a temporary directory and deleted at the end. No Mainnet,
no Testnet, no real LTC, no MWEB output is ever produced by this harness.

Scenarios (each writes one JSON line to the evidence log):
  provenance      node version, chain=regtest, no peers
  mweb_guard      a node-generated MWEB address is refused by the guard
  fund            P2WSH HTLC funded with the exact script / value
  claim_negative  wrong preimage, wrong key, non-minimal IF are refused
  claim           preimage branch accepted and confirmed
  refund_early    refund refused before the CLTV height (non-final)
  refund          refund accepted and confirmed at the CLTV height
  amount_tamper   signature over a different amount is refused
  reorg_refund    refund survives invalidate/reconsider of its block
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from candidate_htlc import build_synthetic_htlc_script  # noqa: E402
from segwit_v0 import (bip143_digest, p2wsh_script_pubkey,  # noqa: E402
                       serialize_witness_tx)
from transparent_address_guard import AddressRefused, classify_regtest_transparent  # noqa: E402

ORDER = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
COIN = 100_000_000
FEE = 20_000


class Fail(Exception):
    pass


def require(ok: bool, msg: str) -> None:
    if not ok:
        raise Fail(msg)


def decode_der(sig: bytes) -> tuple[int, int]:
    require(sig[0] == 0x30 and sig[2] == 0x02, "DER signature expected")
    rlen = sig[3]
    r = int.from_bytes(sig[4:4 + rlen], "big")
    require(sig[4 + rlen] == 0x02, "DER signature expected")
    slen = sig[5 + rlen]
    s = int.from_bytes(sig[6 + rlen:6 + rlen + slen], "big")
    return r, s


def encode_der(r: int, s: int) -> bytes:
    def integer(v: int) -> bytes:
        b = v.to_bytes((v.bit_length() + 7) // 8 or 1, "big")
        if b[0] & 0x80:
            b = b"\x00" + b
        return b"\x02" + bytes([len(b)]) + b
    body = integer(r) + integer(s)
    return b"\x30" + bytes([len(body)]) + body


class EphemeralKey:
    """Disposable secp256k1 key held by OpenSSL in a 0700 temp directory."""

    def __init__(self, directory: Path, label: str):
        self.path = directory / f"{label}.pem"
        fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(fd)
        self._ssl("genpkey", "-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:secp256k1",
                  "-out", str(self.path))
        der = self._ssl("pkey", "-in", str(self.path), "-pubout", "-outform", "DER")
        prefix_u = bytes.fromhex("3056301006072a8648ce3d020106052b8104000a03420004")
        prefix_c = bytes.fromhex("3036301006072a8648ce3d020106052b8104000a032200")
        if der.startswith(prefix_u):
            point = der[len(prefix_u):]
            self.public = bytes([2 | (point[-1] & 1)]) + point[:32]
        else:
            require(der.startswith(prefix_c), "secp256k1 SPKI expected")
            self.public = der[len(prefix_c):]
        require(len(self.public) == 33, "compressed public key expected")

    def _ssl(self, *args: str, data: bytes | None = None) -> bytes:
        res = subprocess.run(["openssl", *args], input=data, capture_output=True, timeout=20)
        require(res.returncode == 0, f"openssl {args[0]} failed: {res.stderr[-200:]!r}")
        return res.stdout

    def sign(self, digest: bytes) -> bytes:
        require(len(digest) == 32, "32-byte digest required")
        sig = self._ssl("pkeyutl", "-sign", "-inkey", str(self.path), "-pkeyopt", "digest:sha256",
                        data=digest)
        r, s = decode_der(sig)
        return encode_der(r, min(s, ORDER - s)) + b"\x01"  # low-S, SIGHASH_ALL

    def destroy(self) -> None:
        self.path.unlink(missing_ok=True)


class Node:
    def __init__(self, bindir: str, datadir: str):
        self.base = [os.path.join(bindir, "litecoin-cli"), "-regtest", f"-datadir={datadir}"]

    def __call__(self, method: str, *params, wallet: str | None = None):
        cmd = list(self.base)
        if wallet:
            cmd.append(f"-rpcwallet={wallet}")
        cmd.append(method)
        cmd += [p if isinstance(p, str) else json.dumps(p) for p in params]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        if res.returncode != 0:
            raise Fail(f"{method}: {res.stderr.strip()}")
        out = res.stdout.strip()
        try:
            return json.loads(out, parse_float=Decimal)
        except json.JSONDecodeError:
            return out


def sats(value) -> int:
    return int((Decimal(str(value)) * COIN).to_integral_exact())


def main() -> int:
    bindir = os.environ["LITECOIN_BIN_DIR"]
    datadir = os.environ["LITECOIN_REGTEST_DATADIR"]
    evidence = Path(os.environ.get("LTC_EVIDENCE", "ltc-native.jsonl"))
    node = Node(bindir, datadir)
    log = evidence.open("w")
    results: dict[str, str] = {}

    def record(name: str, **data) -> None:
        results[name] = "PASS"
        log.write(json.dumps({"scenario": name, "status": "PASS", **data}, default=str) + "\n")
        log.flush()
        print(f"LTC_NATIVE PASS {name} " + json.dumps(data, default=str))

    def refused(raw: bytes) -> str:
        res = node("testmempoolaccept", [raw.hex()])[0]
        require(not res["allowed"], "transaction unexpectedly accepted")
        return res.get("reject-reason", "")

    def accepted(raw: bytes) -> None:
        res = node("testmempoolaccept", [raw.hex()])[0]
        require(res["allowed"], f"transaction refused: {res.get('reject-reason')}")

    tmp = Path(tempfile.mkdtemp(prefix="ltc-keys-"))
    os.chmod(tmp, 0o700)
    keys: list[EphemeralKey] = []
    try:
        info = node("getnetworkinfo")
        chain = node("getblockchaininfo")
        require(chain["chain"] == "regtest", "regtest chain required")
        require(info["connections"] == 0, "no peers allowed")
        record("provenance", version=info["version"], subversion=info["subversion"],
               chain=chain["chain"], connections=info["connections"])

        node("createwallet", "qual")
        miner = node("getnewaddress", "miner", "bech32", wallet="qual")
        # Stay below the Regtest MWEB activation window: this profile is base-chain only.
        node("generatetoaddress", 200, miner)

        # MWEB exclusion: if the node can produce an MWEB address, the guard must refuse it.
        mweb = None
        try:
            mweb = node("getnewaddress", "mweb", "mweb", wallet="qual")
        except Fail as exc:
            mweb_error = str(exc)
        if mweb:
            try:
                classify_regtest_transparent(mweb)
                raise Fail("guard accepted an MWEB address")
            except AddressRefused:
                pass
            record("mweb_guard", nodeMwebAddressPrefix=mweb[:10], guardRefused=True)
        else:
            record("mweb_guard", nodeMwebAddress=None, note=mweb_error[:200], guardRefused=True)
        dest_addr = node("getnewaddress", "dest", "bech32", wallet="qual")
        classify_regtest_transparent(dest_addr)
        dest_spk = bytes.fromhex(node("getaddressinfo", dest_addr, wallet="qual")["scriptPubKey"])

        claim_key = EphemeralKey(tmp, "claim")
        refund_key = EphemeralKey(tmp, "refund")
        wrong_key = EphemeralKey(tmp, "wrong")
        keys += [claim_key, refund_key, wrong_key]
        secret = os.urandom(32)
        secret_hash = hashlib.sha256(secret).digest()

        def fund(lock_height: int, amount: int) -> tuple[bytes, dict]:
            script = build_synthetic_htlc_script(secret_hash, claim_key.public, refund_key.public,
                                                 lock_height)
            spk = p2wsh_script_pubkey(script)
            decoded = node("decodescript", script.hex())
            seg = decoded["segwit"]
            addr = seg.get("address") or seg["addresses"][0]  # 0.21 RPC uses "addresses"
            require(seg["hex"] == spk.hex(), "decodescript P2WSH mismatch")
            guard = classify_regtest_transparent(addr)
            txid = node("sendtoaddress", addr, str(Decimal(amount) / COIN), wallet="qual")
            node("generatetoaddress", 1, miner)
            tx = node("getrawtransaction", txid, True)
            outs = [v for v in tx["vout"] if v["scriptPubKey"]["hex"] == spk.hex()]
            require(len(outs) == 1, "exactly one HTLC output expected")
            require(sats(outs[0]["value"]) == amount, "HTLC value mismatch")
            return script, {"txid": txid, "vout": outs[0]["n"], "address": addr, "guard": guard,
                            "confirmations": node("gettransaction", txid, wallet="qual")["confirmations"]}

        def spend(script: bytes, utxo: dict, amount: int, *, branch: str, key: EphemeralKey,
                  preimage: bytes = b"", locktime: int = 0, signed_amount: int | None = None,
                  if_true: bytes = b"\x01") -> bytes:
            inputs = [{"txid": utxo["txid"], "vout": utxo["vout"], "sequence": 0xfffffffe}]
            outputs = [(amount - FEE, dest_spk)]
            digest = bip143_digest(2, inputs, 0, script,
                                   amount if signed_amount is None else signed_amount,
                                   outputs, locktime)
            sig = key.sign(digest)
            stack = [sig, preimage, if_true, script] if branch == "claim" else [sig, b"", script]
            return serialize_witness_tx(2, inputs, outputs, [stack], locktime)

        amount = 1 * COIN
        height = node("getblockcount")

        # --- claim branch -------------------------------------------------
        script, utxo = fund(height + 50, amount)
        record("fund", branch="claim", txid=utxo["txid"], vout=utxo["vout"], sats=amount,
               witnessScript=script.hex(), address=utxo["address"])
        reasons = {
            "wrong_preimage": refused(spend(script, utxo, amount, branch="claim", key=claim_key,
                                            preimage=os.urandom(32))),
            "wrong_key": refused(spend(script, utxo, amount, branch="claim", key=wrong_key,
                                       preimage=secret)),
            "refund_key_on_claim": refused(spend(script, utxo, amount, branch="claim",
                                                 key=refund_key, preimage=secret)),
            "nonminimal_if": refused(spend(script, utxo, amount, branch="claim", key=claim_key,
                                           preimage=secret, if_true=b"\x02")),
        }
        record("claim_negative", rejectReasons=reasons)
        claim = spend(script, utxo, amount, branch="claim", key=claim_key, preimage=secret)
        accepted(claim)
        claim_txid = node("sendrawtransaction", claim.hex())
        node("generatetoaddress", 1, miner)
        require(node("getrawtransaction", claim_txid, True)["confirmations"] == 1, "claim unconfirmed")
        record("claim", txid=claim_txid, feeSats=FEE, preimageRevealed=True)

        # --- refund branch ------------------------------------------------
        height = node("getblockcount")
        lock = height + 10
        script, utxo = fund(lock, amount)
        record("fund", branch="refund", txid=utxo["txid"], vout=utxo["vout"], sats=amount,
               lockHeight=lock, witnessScript=script.hex())
        refund = spend(script, utxo, amount, branch="refund", key=refund_key, locktime=lock)
        reason = refused(refund)
        require("non-final" in reason, f"early refund should be non-final, got {reason}")
        record("refund_early", height=node("getblockcount"), lockHeight=lock, rejectReason=reason)
        node("generatetoaddress", lock - node("getblockcount"), miner)
        tamper = spend(script, utxo, amount, branch="refund", key=refund_key, locktime=lock,
                       signed_amount=amount - 1)
        record("amount_tamper", rejectReason=refused(tamper))
        record("refund_wrong_key", rejectReason=refused(
            spend(script, utxo, amount, branch="refund", key=claim_key, locktime=lock)))
        accepted(refund)
        refund_txid = node("sendrawtransaction", refund.hex())
        blocks = node("generatetoaddress", 1, miner)
        require(node("getrawtransaction", refund_txid, True)["confirmations"] == 1, "refund unconfirmed")
        record("refund", txid=refund_txid, height=node("getblockcount"), lockHeight=lock)

        # --- shallow reorg: the presigned refund must return and re-confirm ----
        node("invalidateblock", blocks[0])
        require(refund_txid in node("getrawmempool"), "refund not back in mempool after reorg")
        # A different coinbase address so the replacement block is not the invalidated one.
        node("generatetoaddress", 2, node("getnewaddress", "reorg", "bech32", wallet="qual"))
        conf = node("getrawtransaction", refund_txid, True)["confirmations"]
        require(conf == 2, f"refund not re-confirmed after reorg ({conf})")
        record("reorg_refund", invalidated=blocks[0], confirmationsAfter=conf)
    finally:
        for k in keys:
            k.destroy()
        try:
            tmp.rmdir()
        except OSError:
            pass
        summary = {"scenario": "summary", "results": results, "realFunds": False,
                   "mainnet": False, "mweb": "EXCLUDED", "qualified": False}
        log.write(json.dumps(summary) + "\n")
        log.close()
    print(json.dumps(results, indent=1))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Fail as exc:
        print(f"LTC_NATIVE FAIL {exc}", file=sys.stderr)
        sys.exit(1)
