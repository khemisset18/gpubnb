#!/usr/bin/env python3
"""External HTLC signer: keys live in this process only (Regtest laboratory).

The swap harness never sees a private key. It sends the full spend (script,
amount, outputs, locktime, branch); the signer recomputes the digest itself
(BIP143 for Litecoin/Bitcoin P2WSH, legacy for Dogecoin P2SH, ZIP 244 for Zcash
transparent P2SH, FORKID for Bitcoin Cash P2SH, BIP341 for Pearl) and signs only if its own policy
holds:

  * the spend has exactly one input: with more, the fee computed from the HTLC
    amount alone would not be the fee really paid;
  * the signer's own key is the key of the requested branch;
  * every output pays a scriptPubKey the operator allowed at start-up;
  * the fee stays under the operator's cap;
  * a refund is signed only with nLockTime >= the script's CLTV height,
    and a claim only with the hash-lock branch.

JSON lines on stdin/stdout:
  {"op":"pubkey"}                      -> {"pubkey": hex}
  {"op":"allow","spk": hex}            -> {"ok": true}       (operator, setup only)
  {"op":"seal"}                        -> {"ok": true}       (no more allow after this)
  {"op":"sign", "sighash":"bip143"|"legacy"|"zip244"|"forkid"|"bip341", "script": hex, "amount": int,
   "inputs":[{txid,vout,sequence}], "outputs":[[value, spk_hex]],
   "locktime": int, "branch": "claim"|"refund"}
                                       -> {"sig": hex} or {"refused": reason}
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "litecoin"))

from native_regtest import EphemeralKey  # noqa: E402
from segwit_v0 import bip143_digest  # noqa: E402
from doge_leg import legacy_sighash  # noqa: E402
from candidate_htlc import inspect_synthetic_htlc_script  # noqa: E402
from legs import forkid_digest, p2sh_spk, zip244_sighash  # noqa: E402
import taproot  # noqa: E402


def main() -> int:
    max_fee = int(sys.argv[1])
    workdir = Path(tempfile.mkdtemp(prefix="ext-signer-"))
    os.chmod(workdir, 0o700)
    key = EphemeralKey(workdir, "key")
    allowed: set[str] = set()
    sealed = False
    try:
        for line in sys.stdin:
            req = json.loads(line)
            op = req.get("op")
            if op == "pubkey":
                out = {"pubkey": key.public.hex()}
            elif op == "allow" and not sealed:
                allowed.add(req["spk"])
                out = {"ok": True}
            elif op == "seal":
                sealed = True
                out = {"ok": True}
            elif op == "sign":
                out = sign(req, key, allowed, max_fee)
            elif op == "quit":
                break
            else:
                out = {"refused": f"operation not allowed: {op}"}
            print(json.dumps(out), flush=True)
    finally:
        key.destroy()
        try:
            workdir.rmdir()
        except OSError:
            pass
    return 0


def sign(req, key, allowed, max_fee) -> dict:
    script = bytes.fromhex(req["script"])
    outputs = [(int(v), bytes.fromhex(s)) for v, s in req["outputs"]]
    amount, locktime, branch = int(req["amount"]), int(req["locktime"]), req["branch"]
    fee = amount - sum(v for v, _ in outputs)
    if not outputs or any(spk.hex() not in allowed for _, spk in outputs):
        return {"refused": "output pays a scriptPubKey the operator did not allow"}
    if fee < 0 or fee > max_fee:
        return {"refused": f"fee {fee} outside [0, {max_fee}]"}
    try:
        terms = inspect_synthetic_htlc_script(script)
    except Exception as error:  # ScriptRefused or a malformed template
        return {"refused": f"script is not the agreed HTLC template: {error}"}
    if branch not in ("claim", "refund"):
        return {"refused": "unknown branch"}
    if len(req["inputs"]) != 1:
        return {"refused": "exactly one input expected"}
    if branch == "refund" and locktime < terms["refundHeight"]:
        return {"refused": f"refund locktime {locktime} below script height {terms['refundHeight']}"}
    if terms["redeemPubkeyHex" if branch == "claim" else "refundPubkeyHex"] != key.public.hex():
        return {"refused": f"this signer does not hold the {branch} key of the script"}
    hashtype = b"\x01"
    if req["sighash"] == "bip341":
        digest = taproot.digest(req["inputs"], 0, [(amount, taproot.lock_spk(script))], outputs, locktime,
                                taproot.leaves(script)[branch])
        return {"sig": taproot.sign_with_key(key, digest).hex()}
    if req["sighash"] == "bip143":
        digest = bip143_digest(2, req["inputs"], 0, script, amount, outputs, locktime)
    elif req["sighash"] == "legacy":
        digest = legacy_sighash(1, req["inputs"], 0, script, outputs, locktime)
    elif req["sighash"] == "zip244":
        digest = zip244_sighash(int(req["consensusBranch"]), req["inputs"], 0, [(amount, p2sh_spk(script))],
                                outputs, locktime)
    elif req["sighash"] == "forkid":
        digest, hashtype = forkid_digest(2, req["inputs"], 0, script, amount, outputs, locktime), b"\x41"
    else:
        return {"refused": "unknown sighash"}
    return {"sig": (key.sign(digest)[:-1] + hashtype).hex()}


if __name__ == "__main__":
    sys.exit(main())


class ExternalKey:
    """Harness-side client: holds no secret, only a pipe to the signer."""

    def __init__(self, max_fee: int):
        import subprocess
        self.p = subprocess.Popen([sys.executable, "-I", str(Path(__file__).resolve()), str(max_fee)],
                                  stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)
        self.public = bytes.fromhex(self._ask({"op": "pubkey"})["pubkey"])

    def _ask(self, req: dict) -> dict:
        self.p.stdin.write(json.dumps(req) + "\n")
        self.p.stdin.flush()
        return json.loads(self.p.stdout.readline())

    def allow(self, spk: bytes):
        self._ask({"op": "allow", "spk": spk.hex()})

    def seal(self):
        self._ask({"op": "seal"})

    def try_sign(self, **req) -> dict:
        req["outputs"] = [[v, s.hex()] for v, s in req["outputs"]]
        req["script"] = req["script"].hex()
        return self._ask({"op": "sign", **req})

    def sign_spend(self, **req) -> bytes:
        from native_regtest import Fail
        res = self.try_sign(**req)
        if "sig" not in res:
            raise Fail(f"external signer refused: {res.get('refused')}")
        return bytes.fromhex(res["sig"])

    def destroy(self):
        if self.p.poll() is None:
            self.p.stdin.write(json.dumps({"op": "quit"}) + "\n")
            self.p.stdin.flush()
            self.p.wait(timeout=10)
