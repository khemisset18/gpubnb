"""BIP 340 adaptor signatures and the Taproot contracts of a PRL/XMR swap (laboratory).

An encrypted signature is made for a point T = t*G. It proves that a valid BIP 340 signature exists, but only
the holder of t can complete it, and the completed signature reveals t to whoever holds the encrypted one:

  R = k*G + T, e = H(R.x | P.x | m), n = +1 if R has an even y, else -1
  encrypted  (R, s')      s' = n*k + e*d        checked by  s'*G == n*(R - T) + e*P
  completed  (R.x, s)     s  = s' + n*t
  revealed   t = n*(s - s')

Two single-signer keys are used in the script, no MuSig: each signature stands alone.
Pure Python, not constant-time, NOT AUDITED: for laboratory keys only.
"""
from __future__ import annotations

import os

import taproot
from segwit_v0 import with_len
from taproot import G, N, NUMS, P, _add, _mul, lift_x, tagged


def point(public: bytes):
    """33-byte compressed point -> affine point on the curve."""
    if len(public) != 33 or public[0] not in (2, 3):
        raise ValueError("compressed point expected")
    x, y = lift_x(public[1:])
    return x, y if public[0] == 2 else P - y


def compress(p) -> bytes:
    if p is None:
        raise ValueError("point at infinity")
    return bytes([2 | p[1] & 1]) + p[0].to_bytes(32, "big")


def _neg(p):
    return p[0], P - p[1]


def xonly(secret: int) -> bytes:
    return compress(_mul(G, secret))[1:]


def _challenge(r_x: bytes, public: bytes, message: bytes) -> int:
    return int.from_bytes(tagged("BIP0340/challenge", r_x + public + message), "big") % N


def encrypt_sign(secret: int, message: bytes, encryption: bytes) -> bytes:
    """65 bytes: R (33) and s' (32)."""
    if not 0 < secret < N or len(message) != 32:
        raise ValueError("invalid key or message")
    t_point, own = point(encryption), _mul(G, secret)
    d = secret if own[1] % 2 == 0 else N - secret
    public = own[0].to_bytes(32, "big")
    # The nonce depends on the encryption point too: one nonce must never serve two different challenges.
    k = int.from_bytes(tagged("GPUbnb/adaptor/nonce", d.to_bytes(32, "big") + public + encryption + message
                              + os.urandom(32)), "big") % N
    r = _add(_mul(G, k), t_point)
    raw = compress(r)
    sign = 1 if r[1] % 2 == 0 else -1
    out = raw + ((sign * k + _challenge(raw[1:], public, message) * d) % N).to_bytes(32, "big")
    if not k or not encrypt_verify(public, message, encryption, out):
        raise ValueError("encrypted signature self-check failed")
    return out


def encrypt_verify(public: bytes, message: bytes, encryption: bytes, encrypted: bytes) -> bool:
    try:
        r, t_point, key = point(encrypted[:33]), point(encryption), lift_x(public)
    except ValueError:
        return False
    s = int.from_bytes(encrypted[33:], "big")
    if len(encrypted) != 65 or not 0 < s < N:
        return False
    nonce = _add(r, _neg(t_point))
    if nonce is None:
        return False
    if r[1] % 2:
        nonce = _neg(nonce)
    return _mul(G, s) == _add(nonce, _mul(key, _challenge(encrypted[1:33], public, message)))


def complete(encrypted: bytes, t: int) -> bytes:
    s, sign = int.from_bytes(encrypted[33:], "big"), 1 if encrypted[0] == 2 else -1
    return encrypted[1:33] + ((s + sign * t) % N).to_bytes(32, "big")


def reveal(encrypted: bytes, signature: bytes, encryption: bytes) -> int:
    """The secret t, from the encrypted signature and the completed one seen on chain."""
    if signature[:32] != encrypted[1:33]:
        raise ValueError("this signature does not come from this encrypted signature")
    sign = 1 if encrypted[0] == 2 else -1
    t = sign * (int.from_bytes(signature[32:64], "big") - int.from_bytes(encrypted[33:], "big")) % N
    if not t or compress(_mul(G, t)) != encryption:
        raise ValueError("revealed value does not match the encryption point")
    return t


# --- contracts ------------------------------------------------------------------------------------------------
def _blocks(n: int) -> bytes:
    if not 17 <= n <= 0xFFFF:  # a block count, minimal push; 1..16 would need OP_n
        raise ValueError("relative lock out of range")
    raw = n.to_bytes(3, "little").rstrip(b"\0")
    raw += b"\0" if raw[-1] & 0x80 else b""
    return with_len(raw)


def both(a: bytes, b: bytes) -> bytes:
    return b"\x20" + a + b"\xad\x20" + b + b"\xac"  # <a> CHECKSIGVERIFY <b> CHECKSIG


def after(n: int, script: bytes) -> bytes:
    return _blocks(n) + b"\xb2\x75" + script  # n CHECKSEQUENCEVERIFY DROP


class Contract:
    """Taproot output with two leaves and no usable key path (NUMS internal key)."""

    def __init__(self, **leaves: bytes):
        if len(leaves) != 2:
            raise ValueError("two leaves expected")
        self.leaves = leaves
        a, b = (taproot.leaf_hash(s) for s in leaves.values())
        tweak = int.from_bytes(tagged("TapTweak", NUMS + tagged("TapBranch", min(a, b) + max(a, b))), "big")
        self.key = _add(lift_x(NUMS), _mul(G, tweak))
        self.spk = b"\x51\x20" + self.key[0].to_bytes(32, "big")

    def witness(self, leaf: str, *signatures: bytes) -> list[bytes]:
        """Signatures in script order; the first one checked goes last on the stack."""
        (other,) = (s for name, s in self.leaves.items() if name != leaf)
        control = bytes([0xC0 | self.key[1] & 1]) + NUMS + taproot.leaf_hash(other)
        return [*(s + b"\x01" for s in reversed(signatures)), self.leaves[leaf], control]


def lock_contract(alice: bytes, bob: bytes, refund_after: int) -> Contract:
    return Contract(claim=both(alice, bob), refund=after(refund_after, both(alice, bob)))


def refund_contract(alice: bytes, bob: bytes, punish_after: int) -> Contract:
    return Contract(recover=both(alice, bob), punish=after(punish_after, b"\x20" + bob + b"\xac"))
