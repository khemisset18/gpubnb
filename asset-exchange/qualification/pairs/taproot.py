"""Pearl (PRL) HTLC leg: Taproot script paths, BIP 340/341/342 (Regtest/Simnet laboratory).

Pearl has no SegWit v0 and no P2SH, so the shared HTLC template cannot be used as a script. It is used as the
description of the contract, and turned into two Taproot leaves with the same rules:

  claim   SIZE 32 EQUALVERIFY SHA256 <hash> EQUALVERIFY <claim key> CHECKSIG
  refund  <height> CHECKLOCKTIMEVERIFY DROP <refund key> CHECKSIG

The internal key is the NUMS point of BIP 341: nobody can use the key path. Pure Python, not constant-time:
for laboratory keys only. Checked against the BIP 340 vectors and by Pearl's own consensus code.
"""
from __future__ import annotations

import hashlib
import os
import re
import struct

from candidate_htlc import _height_push, inspect_synthetic_htlc_script
from segwit_v0 import compact, outpoint, serialize_outputs, with_len

P = 2**256 - 2**32 - 977
N = 0xFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFFEBAAEDCE6AF48A03BBFD25E8CD0364141
G = (0x79BE667EF9DCBBAC55A06295CE870B07029BFCDB2DCE28D959F2815B16F81798,
     0x483ADA7726A3C4655DA4FBFC0E1108A8FD17B448A68554199C47D08FFB10D4B8)
NUMS = bytes.fromhex("50929b74c1a04954b78b4b6035e97a5e078a5a0f28ec96d547bfee9ace803ac0")
SIGHASH_ALL = 0x01


def tagged(tag: str, data: bytes) -> bytes:
    t = hashlib.sha256(tag.encode()).digest()
    return hashlib.sha256(t + t + data).digest()


def _add(a, b):
    if a is None or b is None:
        return a or b
    if a[0] == b[0]:
        if a[1] != b[1]:
            return None
        m = 3 * a[0] * a[0] * pow(2 * a[1], -1, P) % P
    else:
        m = (b[1] - a[1]) * pow(b[0] - a[0], -1, P) % P
    x = (m * m - a[0] - b[0]) % P
    return x, (m * (a[0] - x) - a[1]) % P


def _mul(point, k: int):
    out = None
    while k:
        if k & 1:
            out = _add(out, point)
        point, k = _add(point, point), k >> 1
    return out


def lift_x(raw: bytes):
    x = int.from_bytes(raw, "big")
    y = pow((pow(x, 3, P) + 7) % P, (P + 1) // 4, P)
    if x >= P or y * y % P != (pow(x, 3, P) + 7) % P:
        raise ValueError("not an x-only public key")
    return x, y if y % 2 == 0 else P - y


def schnorr_sign(secret: int, message: bytes, aux: bytes) -> bytes:
    if not 0 < secret < N:
        raise ValueError("invalid secret key")
    point = _mul(G, secret)
    d = secret if point[1] % 2 == 0 else N - secret
    px = point[0].to_bytes(32, "big")
    t = (d ^ int.from_bytes(tagged("BIP0340/aux", aux), "big")).to_bytes(32, "big")
    k = int.from_bytes(tagged("BIP0340/nonce", t + px + message), "big") % N
    r = _mul(G, k)
    k = k if r[1] % 2 == 0 else N - k
    rx = r[0].to_bytes(32, "big")
    e = int.from_bytes(tagged("BIP0340/challenge", rx + px + message), "big") % N
    sig = rx + ((k + e * d) % N).to_bytes(32, "big")
    if not schnorr_verify(px, message, sig):
        raise ValueError("signature self-check failed")
    return sig


def schnorr_verify(public: bytes, message: bytes, sig: bytes) -> bool:
    r, s = int.from_bytes(sig[:32], "big"), int.from_bytes(sig[32:], "big")
    if len(sig) != 64 or r >= P or s >= N:
        return False
    e = int.from_bytes(tagged("BIP0340/challenge", sig[:32] + public + message), "big") % N
    point = _add(_mul(G, s), _mul(lift_x(public), N - e))
    return point is not None and point[1] % 2 == 0 and point[0] == r


def sign_with_key(key, digest: bytes) -> bytes:
    """BIP 340 signature by a laboratory key file (EphemeralKey or FileKey), with its hash type. A key that is not a
    file (app/agent/vault.py) signs by itself."""
    if hasattr(key, "schnorr"):
        return key.schnorr(digest) + bytes([SIGHASH_ALL])
    text = key._ssl("pkey", "-in", str(key.path), "-text", "-noout").decode()
    secret = int(re.search(r"priv:\s*((?:[0-9a-f]{2}:?\s*)+)", text)[1].replace(":", "").replace("\n", "")
                 .replace(" ", ""), 16)
    return schnorr_sign(secret, digest, os.urandom(32)) + bytes([SIGHASH_ALL])


def leaves(template: bytes) -> dict[str, bytes]:
    terms = inspect_synthetic_htlc_script(template)
    claim, refund = (bytes.fromhex(terms[k])[1:] for k in ("redeemPubkeyHex", "refundPubkeyHex"))
    # The template is fixed, so its hash is always at the same place: IF SIZE 32 EQUALVERIFY SHA256 <32 bytes>
    if template[:7] != bytes.fromhex("6382012088a820"):
        raise ValueError("unexpected HTLC template")
    return {"claim": bytes.fromhex("82012088a820") + template[7:39] + b"\x88\x20" + claim + b"\xac",
            "refund": _height_push(terms["refundHeight"]) + b"\xb1\x75\x20" + refund + b"\xac"}


def leaf_hash(script: bytes) -> bytes:
    return tagged("TapLeaf", b"\xc0" + with_len(script))


def _output_key(template: bytes):
    a, b = (leaf_hash(s) for s in leaves(template).values())
    tweak = int.from_bytes(tagged("TapTweak", NUMS + tagged("TapBranch", min(a, b) + max(a, b))), "big")
    return _add(lift_x(NUMS), _mul(G, tweak))


def lock_spk(template: bytes) -> bytes:
    return b"\x51\x20" + _output_key(template)[0].to_bytes(32, "big")


def witness(template: bytes, branch: str, sig: bytes, preimage: bytes) -> list[bytes]:
    own, other = leaves(template)[branch], leaves(template)["refund" if branch == "claim" else "claim"]
    control = bytes([0xC0 | _output_key(template)[1] & 1]) + NUMS + leaf_hash(other)
    return [sig, *([preimage] if branch == "claim" else []), own, control]


def digest(inputs, index: int, spent, outputs, locktime: int, leaf: bytes | None = None, version: int = 2) -> bytes:
    """BIP 341 SIGHASH_ALL digest; with `leaf`, the BIP 342 script-path extension. spent: [(value, spk)]."""
    if len(spent) != len(inputs):
        raise ValueError("one spent output per input")
    sha = lambda data: hashlib.sha256(data).digest()  # noqa: E731
    message = (bytes([0, SIGHASH_ALL]) + struct.pack("<iI", version, locktime)
               + sha(b"".join(outpoint(i["txid"], i["vout"]) for i in inputs))
               + sha(b"".join(struct.pack("<q", v) for v, _ in spent))
               + sha(b"".join(with_len(s) for _, s in spent))
               + sha(b"".join(struct.pack("<I", i["sequence"]) for i in inputs))
               + sha(serialize_outputs(outputs))
               + bytes([2 if leaf else 0]) + struct.pack("<I", index))
    if leaf:
        message += leaf_hash(leaf) + b"\x00" + b"\xff" * 4
    return tagged("TapSighash", message)


def txid(inputs, outputs, locktime: int, version: int = 2) -> str:
    raw = struct.pack("<i", version) + compact(len(inputs))
    for i in inputs:
        raw += outpoint(i["txid"], i["vout"]) + b"\x00" + struct.pack("<I", i["sequence"])
    raw += compact(len(outputs)) + serialize_outputs(outputs) + struct.pack("<I", locktime)
    return hashlib.sha256(hashlib.sha256(raw).digest()).digest()[::-1].hex()


def address(spk: bytes, prefix: str) -> str:
    """Bech32m address of a witness v1 output (BIP 350). Laboratory prefixes only."""
    if prefix not in ("rprl", "tprl") or len(spk) != 34 or spk[:2] != b"\x51\x20":
        raise ValueError("Regtest/Simnet witness v1 output expected")
    bits = "".join(f"{b:08b}" for b in spk[2:]) + "0000"
    data = [1] + [int(bits[i:i + 5], 2) for i in range(0, 260, 5)]
    values = [ord(c) >> 5 for c in prefix] + [0] + [ord(c) & 31 for c in prefix] + data + [0] * 6
    check = 1
    for v in values:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ v
        for i, g in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= g if top >> i & 1 else 0
    check ^= 0x2BC830A3
    data += [check >> 5 * (5 - i) & 31 for i in range(6)]
    return prefix + "1" + "".join("qpzry9x8gf2tvdw0s3jn54khce6mua7l"[d] for d in data)
