"""What differs between the coins swapped directly against Monero: keys, signatures, contracts and time-locks.

The protocol is the published one for a scripted chain against Monero (Hoenisch and del Pino 2021, Gugger 2020), in the
shape BasicSwap gives it: a 2-of-2 lock, a refund signed in advance, then recover (both) or punish (Bob alone).

zcash  ECDSA adaptor signatures and cross-curve proof from the libsecp256k1 fork used by BasicSwap (coincurve
       ecdsaotves, dleag): nothing is reimplemented here. Two differences with BasicSwap's Bitcoin side:
       - Zcash does not enforce relative locks, so both delays are absolute heights (nLockTime, CHECKLOCKTIMEVERIFY);
       - a signature is bound to one network upgrade (ZIP 244), so terms name the branch, and no money moves when an
         upgrade is scheduled before the swap can be over.
       A V5 txid commits to no signature: the refund signed in advance keeps pointing to the lock.
pearl  Taproot and BIP 340. No proven library offers this adaptor signature: schnorr_adaptor.py is our own, NOT AUDITED.

Laboratory only.
"""
from __future__ import annotations

import legs
import schnorr_adaptor as sa
import taproot
from coincurve.ecdsaotves import (ecdsaotves_dec_sig, ecdsaotves_enc_sign, ecdsaotves_enc_verify,
                                  ecdsaotves_rec_enc_key)
from coincurve.keys import PrivateKey, PublicKey
from lab_nodes import require
from prl_xmr_lab import Deal as PearlDeal, FEE as PEARL_FEE

ALL = b"\x01"  # SIGHASH_ALL
NOT_FINAL = 0xFFFFFFFE  # lets nLockTime apply; no replacement


def number(n: int) -> bytes:
    """Minimal push of a height."""
    require(n > 16, "height out of range")
    raw = n.to_bytes(5, "little").rstrip(b"\0")
    return legs.push(raw + (b"\0" if raw[-1] & 0x80 else b""))


def two_of_two(a: bytes, b: bytes) -> bytes:
    return b"\x52" + legs.push(a) + legs.push(b) + b"\x52\xae"


class Pearl:
    chain, unit, fee, absolute = "pearl", "PRL", PEARL_FEE, False

    @staticmethod
    def key(secret: int) -> bytes:
        return sa.xonly(secret)

    @staticmethod
    def check_key(key: bytes) -> None:
        require(len(key) == 32, "key size")
        taproot.lift_x(key)

    @staticmethod
    def check_pay(spk: bytes) -> None:
        require(len(spk) == 34 and spk[:2] == b"\x51\x20", "payment script")
        taproot.lift_x(spk[2:])

    @staticmethod
    def new_pay(secret: int) -> bytes:
        return b"\x51\x20" + sa.xonly(secret)

    @staticmethod
    def sign(secret: int, message: bytes) -> bytes:
        return taproot.schnorr_sign(secret, message, PrivateKey().secret)

    @staticmethod
    def verify(key: bytes, message: bytes, signature: bytes) -> bool:
        return taproot.schnorr_verify(key, message, signature)

    encrypt_sign, encrypt_verify = staticmethod(sa.encrypt_sign), staticmethod(sa.encrypt_verify)

    @staticmethod
    def complete(encrypted: bytes, share: bytes) -> bytes:
        return sa.complete(encrypted, int.from_bytes(share, "big"))

    @staticmethod
    def reveal(encrypted: bytes, signature: bytes, encryption: bytes) -> bytes:
        return sa.reveal(encrypted, signature[:64], encryption).to_bytes(32, "big")

    @staticmethod
    def lock_spk(alice: bytes, bob: bytes, terms: dict) -> bytes:
        return sa.lock_contract(alice, bob, terms["t1"]).spk

    @staticmethod
    def deal(alice, bob, funding, pay_alice, pay_bob, terms):
        return PearlDeal(alice, bob, funding, pay_alice, pay_bob, terms["t1"], terms["t2"], terms["amount"])

    @staticmethod
    def signature(witness: list[bytes], party: str) -> bytes:
        return witness[1 if party == "alice" else 0]  # the first signature checked is the last pushed

    @staticmethod
    def exposure_problem(node, terms: dict) -> str | None:
        return None


class ZcashDeal:
    """The four Zcash transactions, computed from public data only: both parties get the same bytes."""

    def __init__(self, alice, bob, funding, pay_alice, pay_bob, terms):
        first = terms["start"] + terms["t1"]
        second, amount, fee, self.branch = first + terms["t2"], terms["amount"], Zcash.fee, terms["branch"]
        both = two_of_two(alice, bob)
        end = b"\x63" + both + b"\x67" + number(second) + b"\xb1\x75" + legs.push(bob) + b"\xac\x68"
        self.lock, self.refund = Script(both), Script(end)
        self.txs = {}
        self._add("claim", funding, amount, self.lock, 0, b"", pay_bob)
        self._add("refund", funding, amount, self.lock, first, b"", self.refund.spk)
        point = (self.txid("refund"), 0)
        self._add("recover", point, amount - fee, self.refund, 0, b"\x51", pay_alice)
        self._add("punish", point, amount - fee, self.refund, second, b"\x00", pay_bob)

    def _add(self, name, point, value, contract, locktime, selector, spk):
        self.txs[name] = ([{"txid": point[0], "vout": point[1], "sequence": NOT_FINAL}], value, contract, locktime,
                          selector, [(value - Zcash.fee, spk)])

    def digest(self, name) -> bytes:
        inputs, value, contract, locktime, _, outputs = self.txs[name]
        return legs.zip244_sighash(self.branch, inputs, 0, [(value, contract.spk)], outputs, locktime)

    def txid(self, name) -> str:
        inputs, _, _, locktime, _, outputs = self.txs[name]
        return legs.v5_txid(self.branch, inputs, outputs, locktime)

    def raw(self, name, *signatures) -> bytes:
        inputs, _, contract, locktime, selector, outputs = self.txs[name]
        dummy = b"" if name == "punish" else b"\x00"  # CHECKMULTISIG takes one element too many
        script_sig = dummy + b"".join(legs.push(s + ALL) for s in signatures) + selector + legs.push(contract.script)
        return legs.serialize_v5(self.branch, inputs, [script_sig], outputs, locktime)


class Script:
    def __init__(self, script: bytes):
        self.script, self.spk = script, legs.p2sh_spk(script)


class Zcash:
    chain, unit, fee, absolute = "zcash", "ZEC", 40_000, True

    @staticmethod
    def key(secret: int) -> bytes:
        return PrivateKey(secret.to_bytes(32, "big")).public_key.format()

    @staticmethod
    def check_key(key: bytes) -> None:
        require(len(key) == 33, "key size")
        PublicKey(key)

    @staticmethod
    def check_pay(spk: bytes) -> None:
        require(len(spk) == 25 and spk[:3] == b"\x76\xa9\x14" and spk[23:] == b"\x88\xac", "payment script")

    @classmethod
    def new_pay(cls, secret: int) -> bytes:
        return legs.p2pkh_spk(cls.key(secret))

    @staticmethod
    def sign(secret: int, message: bytes) -> bytes:
        return PrivateKey(secret.to_bytes(32, "big")).sign(message, hasher=None)

    @staticmethod
    def verify(key: bytes, message: bytes, signature: bytes) -> bool:
        try:
            return PublicKey(key).verify(signature, message, hasher=None)
        except Exception:  # coincurve raises a bare Exception on a signature it cannot parse
            return False

    @staticmethod
    def encrypt_sign(secret: int, message: bytes, encryption: bytes) -> bytes:
        return ecdsaotves_enc_sign(secret.to_bytes(32, "big"), encryption, message)

    @staticmethod
    def encrypt_verify(key: bytes, message: bytes, encryption: bytes, encrypted: bytes) -> bool:
        return len(encrypted) == 196 and ecdsaotves_enc_verify(key, encryption, message, encrypted)

    @staticmethod
    def complete(encrypted: bytes, share: bytes) -> bytes:
        return ecdsaotves_dec_sig(share, encrypted)

    @staticmethod
    def reveal(encrypted: bytes, signature: bytes, encryption: bytes) -> bytes:
        require(signature[-1:] == ALL, "signature type")
        share = ecdsaotves_rec_enc_key(encryption, encrypted, signature[:-1])
        require(PrivateKey(share).public_key.format() == encryption, "revealed value does not match")
        return share

    @staticmethod
    def lock_spk(alice: bytes, bob: bytes, terms: dict) -> bytes:
        return legs.p2sh_spk(two_of_two(alice, bob))

    @staticmethod
    def deal(alice, bob, funding, pay_alice, pay_bob, terms):
        return ZcashDeal(alice, bob, funding, pay_alice, pay_bob, terms)

    @staticmethod
    def signature(witness: list[bytes], party: str) -> bytes:
        return witness[0 if party == "alice" else 1]  # key order of the 2-of-2

    @staticmethod
    def exposure_problem(node, terms: dict) -> str | None:
        """The refund is signed for one network upgrade: refuse to start when another one could come before the end."""
        info = node.rpc("getblockchaininfo")
        if int(info["consensus"]["nextblock"], 16) != terms["branch"]:
            return "the terms name another network upgrade"
        end = terms["start"] + terms["t1"] + terms["t2"] + UPGRADE_MARGIN
        if any(node.height() < u["activationheight"] <= end for u in info["upgrades"].values()):
            return "a network upgrade is scheduled before the end of this swap"
        return None


UPGRADE_MARGIN = 100  # blocks after the last delay, for recover or punish to be mined
SUITES = {"PRL/XMR": Pearl, "ZEC/XMR": Zcash}
