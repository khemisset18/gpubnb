"""Minimal SegWit v0 (BIP143/BIP144) transaction serialisation for the
Litecoin Regtest HTLC qualification harness.

Pure functions only: no key, no node, no network. Used by native_regtest.py,
which runs exclusively against a disposable Litecoin Core Regtest node.
Litecoin's base chain uses the same SegWit v0 serialisation and BIP143
signature digest as Bitcoin; MWEB data is never produced here.
"""
from __future__ import annotations

import hashlib
import struct

SIGHASH_ALL = 1


def dsha(raw: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(raw).digest()).digest()


def compact(n: int) -> bytes:
    if n < 0xFD:
        return bytes([n])
    if n <= 0xFFFF:
        return b"\xfd" + struct.pack("<H", n)
    if n <= 0xFFFFFFFF:
        return b"\xfe" + struct.pack("<I", n)
    return b"\xff" + struct.pack("<Q", n)


def with_len(raw: bytes) -> bytes:
    return compact(len(raw)) + raw


def outpoint(txid_hex: str, vout: int) -> bytes:
    txid = bytes.fromhex(txid_hex)
    if len(txid) != 32:
        raise ValueError("txid must be 32 bytes")
    return txid[::-1] + struct.pack("<I", vout)


def serialize_outputs(outputs: list[tuple[int, bytes]]) -> bytes:
    out = b""
    for value, spk in outputs:
        if not 0 <= value <= 84_000_000 * 100_000_000:
            raise ValueError("output value out of range")
        out += struct.pack("<q", value) + with_len(spk)
    return out


def bip143_digest(version: int, inputs: list[dict], index: int, script_code: bytes,
                  amount: int, outputs: list[tuple[int, bytes]], locktime: int,
                  hashtype: int = SIGHASH_ALL) -> bytes:
    """BIP143 digest for SIGHASH_ALL. inputs: [{txid, vout, sequence}]."""
    if hashtype != SIGHASH_ALL:
        raise ValueError("only SIGHASH_ALL is qualified")
    prevouts = b"".join(outpoint(i["txid"], i["vout"]) for i in inputs)
    sequences = b"".join(struct.pack("<I", i["sequence"]) for i in inputs)
    this = inputs[index]
    preimage = (
        struct.pack("<i", version)
        + dsha(prevouts)
        + dsha(sequences)
        + outpoint(this["txid"], this["vout"])
        + with_len(script_code)
        + struct.pack("<q", amount)
        + struct.pack("<I", this["sequence"])
        + dsha(serialize_outputs(outputs))
        + struct.pack("<I", locktime)
        + struct.pack("<I", hashtype)
    )
    return dsha(preimage)


def serialize_witness_tx(version: int, inputs: list[dict], outputs: list[tuple[int, bytes]],
                         witnesses: list[list[bytes]], locktime: int) -> bytes:
    if len(witnesses) != len(inputs):
        raise ValueError("one witness stack per input")
    raw = struct.pack("<i", version) + b"\x00\x01" + compact(len(inputs))
    for i in inputs:
        raw += outpoint(i["txid"], i["vout"]) + b"\x00" + struct.pack("<I", i["sequence"])
    raw += compact(len(outputs)) + serialize_outputs(outputs)
    for stack in witnesses:
        raw += compact(len(stack)) + b"".join(with_len(item) for item in stack)
    return raw + struct.pack("<I", locktime)


def p2wsh_script_pubkey(witness_script: bytes) -> bytes:
    return b"\x00\x20" + hashlib.sha256(witness_script).digest()
