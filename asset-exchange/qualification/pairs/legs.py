"""Script-hash HTLC legs that do not use BIP143/P2WSH (Regtest laboratory, pure functions).

zcash         transparent P2SH, V5 transaction, ZIP 244 digests. Written from the ZIP, not from
              Zebra's code, so a node accepting our signature is an independent cross-check.
bitcoin-cash  P2SH, BIP143-style digest with SIGHASH_FORKID (0x41). Never P2WSH: BCH has no SegWit.

No key, node or network here. Both legs use the same HTLC template as LTC/BTC/DOGE
(candidate_htlc.py), which checks OP_SIZE 32 before hashing the secret.
"""
from __future__ import annotations

import hashlib
import struct

from segwit_v0 import compact, dsha, outpoint, serialize_outputs, with_len

SIGHASH_ALL = 0x01
SIGHASH_ALL_FORKID = 0x41
V5_HEADER = 0x80000005
V5_GROUP = 0x26A7270A


def push(data: bytes) -> bytes:
    if not data:
        return b"\x00"
    if len(data) < 0x4C:
        return bytes([len(data)]) + data
    if len(data) <= 0xFF:
        return b"\x4c" + bytes([len(data)]) + data
    return b"\x4d" + struct.pack("<H", len(data)) + data


def hash160(raw: bytes) -> bytes:
    return hashlib.new("ripemd160", hashlib.sha256(raw).digest()).digest()


def p2sh_spk(script: bytes) -> bytes:
    return b"\xa9\x14" + hash160(script) + b"\x87"


def p2pkh_spk(public: bytes) -> bytes:
    return b"\x76\xa9\x14" + hash160(public) + b"\x88\xac"


def htlc_script_sig(sig: bytes, script: bytes, branch: str, preimage: bytes = b"") -> bytes:
    if branch == "claim":
        return push(sig) + push(preimage) + b"\x51" + push(script)
    return push(sig) + b"\x00" + push(script)


# --- Zcash V5 (ZIP 225 encoding, ZIP 244 digests), transparent inputs and outputs only ---------

def _b2(person: bytes, data: bytes = b"") -> bytes:
    return hashlib.blake2b(data, digest_size=32, person=person).digest()


def _v5_digest(branch_id: int, transparent: bytes, locktime: int, expiry: int) -> bytes:
    header = _b2(b"ZTxIdHeadersHash", struct.pack("<IIIII", V5_HEADER, V5_GROUP, branch_id, locktime, expiry))
    return _b2(b"ZcashTxHash_" + struct.pack("<I", branch_id),
               header + transparent + _b2(b"ZTxIdSaplingHash") + _b2(b"ZTxIdOrchardHash"))


def _v5_parts(inputs, outputs):
    return (_b2(b"ZTxIdPrevoutHash", b"".join(outpoint(i["txid"], i["vout"]) for i in inputs)),
            _b2(b"ZTxIdSequencHash", b"".join(struct.pack("<I", i["sequence"]) for i in inputs)),
            _b2(b"ZTxIdOutputsHash", serialize_outputs(outputs)))


def zip244_sighash(branch_id: int, inputs, index: int, spent: list[tuple[int, bytes]], outputs,
                   locktime: int, expiry: int = 0) -> bytes:
    """SIGHASH_ALL digest. spent: [(value, scriptPubKey)] of every input, as ZIP 244 S.2 requires."""
    if len(spent) != len(inputs):
        raise ValueError("one spent output per input")
    prevouts, sequences, outs = _v5_parts(inputs, outputs)
    amounts = _b2(b"ZTxTrAmountsHash", b"".join(struct.pack("<q", v) for v, _ in spent))
    scripts = _b2(b"ZTxTrScriptsHash", b"".join(with_len(s) for _, s in spent))
    this, (value, spk) = inputs[index], spent[index]
    txin = _b2(b"Zcash___TxInHash", outpoint(this["txid"], this["vout"]) + struct.pack("<q", value)
               + with_len(spk) + struct.pack("<I", this["sequence"]))
    transparent = _b2(b"ZTxIdTranspaHash",
                      bytes([SIGHASH_ALL]) + prevouts + amounts + scripts + sequences + outs + txin)
    return _v5_digest(branch_id, transparent, locktime, expiry)


def v5_txid(branch_id: int, inputs, outputs, locktime: int, expiry: int = 0) -> str:
    """Display txid. It commits to no scriptSig, so a V5 txid cannot be malleated by a third party."""
    transparent = _b2(b"ZTxIdTranspaHash", b"".join(_v5_parts(inputs, outputs)))
    return _v5_digest(branch_id, transparent, locktime, expiry)[::-1].hex()


def serialize_v5(branch_id: int, inputs, script_sigs, outputs, locktime: int, expiry: int = 0) -> bytes:
    raw = struct.pack("<IIIII", V5_HEADER, V5_GROUP, branch_id, locktime, expiry) + compact(len(inputs))
    for i, sig in zip(inputs, script_sigs, strict=True):
        raw += outpoint(i["txid"], i["vout"]) + with_len(sig) + struct.pack("<I", i["sequence"])
    # no Sapling spends, no Sapling outputs, no Orchard actions
    return raw + compact(len(outputs)) + serialize_outputs(outputs) + b"\x00\x00\x00"


def parse_transparent_v5(raw: bytes) -> dict:
    """Strict parser for the transparent-only V5 transactions produced above."""
    pos = 0

    def take(n):
        nonlocal pos
        if pos + n > len(raw):
            raise ValueError("truncated V5 transaction")
        pos += n
        return raw[pos - n:pos]

    def size():
        n = take(1)[0]
        return n if n < 0xFD else int.from_bytes(take({0xFD: 2, 0xFE: 4, 0xFF: 8}[n]), "little")

    version, group, branch, locktime, expiry = struct.unpack("<IIIII", take(20))
    if (version, group) != (V5_HEADER, V5_GROUP):
        raise ValueError("not a V5 transaction")
    inputs, sigs, outputs = [], [], []
    for _ in range(size()):
        txid, vout = take(32)[::-1].hex(), struct.unpack("<I", take(4))[0]
        sigs.append(take(size()))
        inputs.append({"txid": txid, "vout": vout, "sequence": struct.unpack("<I", take(4))[0]})
    for _ in range(size()):
        value = struct.unpack("<q", take(8))[0]
        outputs.append((value, take(size())))
    if take(3) != b"\x00\x00\x00" or pos != len(raw):
        raise ValueError("shielded or trailing data refused")
    return {"branch": branch, "locktime": locktime, "expiry": expiry, "inputs": inputs,
            "scriptSigs": sigs, "outputs": outputs}


# --- Bitcoin Cash ------------------------------------------------------------------------------

def forkid_digest(version: int, inputs, index: int, script_code: bytes, amount: int, outputs,
                  locktime: int) -> bytes:
    this = inputs[index]
    return dsha(
        struct.pack("<i", version)
        + dsha(b"".join(outpoint(i["txid"], i["vout"]) for i in inputs))
        + dsha(b"".join(struct.pack("<I", i["sequence"]) for i in inputs))
        + outpoint(this["txid"], this["vout"]) + with_len(script_code) + struct.pack("<q", amount)
        + struct.pack("<I", this["sequence"]) + dsha(serialize_outputs(outputs))
        + struct.pack("<II", locktime, SIGHASH_ALL_FORKID))
