"""Solana HTLC leg: instructions for ../account-chains/solana, in legacy messages (pure functions).

No node, no network, no private key. `network` in a lock description is the genesis hash of the cluster (base 58),
`lock` a unix time in seconds and `amount` lamports.
"""
from __future__ import annotations

import hashlib
import struct
from pathlib import Path

from account_terms import parse

PROGRAM_FILE = Path(__file__).resolve().parent.parent / "account-chains" / "solana" / "gpubnb_sol_htlc.so"
ALPHABET = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SYSTEM = bytes(32)
SEED = b"gpubnb-htlc-v1"
SIZE = 161
LOCKED, CLAIMED, REFUNDED = 1, 2, 3
UNITS = 60_000          # compute units asked for; the price of a unit is the fee ladder
BASE_FEE = 5_000        # lamports per signature
ED25519_P = 2**255 - 19
ED25519_D = -121665 * pow(121666, -1, ED25519_P) % ED25519_P


def b58(raw: bytes) -> str:
    n, text = int.from_bytes(raw, "big"), ""
    while n:
        n, r = divmod(n, 58)
        text = ALPHABET[r] + text
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + text


def unb58(text: str, size: int = 32) -> bytes:
    n = 0
    for c in text:
        n = n * 58 + ALPHABET.index(c)
    raw = n.to_bytes(size, "big")
    if b58(raw) != text:
        raise ValueError("invalid base 58 text")
    return raw


COMPUTE = unb58("ComputeBudget111111111111111111111111111111")
CLOCK = unb58("SysvarC1ock11111111111111111111111111111111")
LOADER = unb58("BPFLoaderUpgradeab1e11111111111111111111111")


def on_curve(raw: bytes) -> bool:
    y = int.from_bytes(raw, "little") & (1 << 255) - 1
    u, v = (y * y - 1) % ED25519_P, (ED25519_D * y * y + 1) % ED25519_P
    x2 = u * pow(v, -1, ED25519_P) % ED25519_P  # v is never 0: -1/d is not a square
    return x2 == 0 or pow(x2, (ED25519_P - 1) // 2, ED25519_P) == 1


def program_address(seeds: list[bytes], program: bytes) -> bytes:
    for bump in range(255, -1, -1):
        found = hashlib.sha256(b"".join(seeds) + bytes([bump]) + program + b"ProgramDerivedAddress").digest()
        if not on_curve(found):
            return found
    raise ValueError("no address")


def swap_account(lock: dict) -> bytes:
    return program_address([SEED, bytes.fromhex(lock["hash"]), bytes.fromhex(lock["claimer"]),
                            bytes.fromhex(lock["refunder"]), struct.pack("<Q", lock["amount"]),
                            struct.pack("<q", lock["lock"])], bytes.fromhex(lock["contract"]))


def compact(n: int) -> bytes:
    out = b""
    while n > 0x7F:
        out, n = out + bytes([n & 0x7F | 0x80]), n >> 7
    return out + bytes([n])


def message(payer: bytes, instructions: list[tuple[bytes, list[tuple[bytes, bool]], bytes]], blockhash: bytes) -> bytes:
    """Legacy message with a single signer, the payer. instructions: (program, [(account, writable)], data)."""
    writable, readonly = [payer], []
    for _, accounts, _ in instructions:
        writable += [a for a, w in accounts if w and a not in writable]
    for program, accounts, _ in instructions:
        for a in [a for a, _ in accounts] + [program]:
            if a not in writable and a not in readonly:
                readonly.append(a)
    keys = writable + readonly
    out = bytes([1, 0, len(readonly)]) + compact(len(keys)) + b"".join(keys) + blockhash + compact(len(instructions))
    for program, accounts, data in instructions:
        out += bytes([keys.index(program)]) + compact(len(accounts)) + bytes(keys.index(a) for a, _ in accounts)
        out += compact(len(data)) + data
    return out


def build(raw_lock: bytes, action: str, payer: bytes, blockhash: bytes, price: int, preimage: bytes = b"") -> bytes:
    """Message to sign. price: micro-lamports per compute unit."""
    lock = parse(raw_lock)
    if lock["chain"] != "solana":
        raise ValueError("not a Solana lock")
    program, account = bytes.fromhex(lock["contract"]), swap_account(lock)
    claimer, refunder = bytes.fromhex(lock["claimer"]), bytes.fromhex(lock["refunder"])
    if action == "lock":
        if payer != refunder:
            raise ValueError("only the refunder can lock")
        data = b"\0" + bytes.fromhex(lock["hash"]) + claimer + struct.pack("<Qq", lock["amount"], lock["lock"])
        call = (program, [(refunder, True), (account, True), (SYSTEM, False)], data)
    elif action == "claim":
        if len(preimage) != 32 or hashlib.sha256(preimage).hexdigest() != lock["hash"]:
            raise ValueError("wrong preimage")
        call = (program, [(account, True), (claimer, True)], b"\1" + preimage)
    elif action == "refund":
        call = (program, [(account, True), (refunder, True)], b"\2")
    else:
        raise ValueError("unknown action")
    return message(payer, [(COMPUTE, [], b"\2" + struct.pack("<I", UNITS)),
                           (COMPUTE, [], b"\3" + struct.pack("<Q", price)), call], blockhash)


def paid_by_another(raw_lock: bytes, payer: bytes, blockhash: bytes, price: int) -> bytes:
    """Message with two signers: another wallet, which gives the amount and pays the fee, and the refunder, which makes the
    deposit. Both happen or neither does. A second one is refused by the program, transfer included."""
    lock = parse(raw_lock)
    if lock["chain"] != "solana" or len(payer) != 32 or not on_curve(payer):
        raise ValueError("not a Solana lock, or not a wallet")
    program, account, refunder = bytes.fromhex(lock["contract"]), swap_account(lock), bytes.fromhex(lock["refunder"])
    if payer in (refunder, account, SYSTEM, program, COMPUTE):
        raise ValueError("the payer must be another wallet")
    keys = [payer, refunder, account, COMPUTE, SYSTEM, program]
    data = b"\0" + bytes.fromhex(lock["hash"] + lock["claimer"]) + struct.pack("<Qq", lock["amount"], lock["lock"])
    calls = [(3, [], b"\2" + struct.pack("<I", UNITS)), (3, [], b"\3" + struct.pack("<Q", price)),
             (4, [0, 1], struct.pack("<IQ", 2, lock["amount"])), (5, [1, 2, 4], data)]
    return bytes([2, 0, 3, len(keys)]) + b"".join(keys) + blockhash + bytes([len(calls)]) + b"".join(
        bytes([program_at, len(accounts), *accounts, len(body)]) + body for program_at, accounts, body in calls)


def fee(price: int) -> int:
    return BASE_FEE + -(-price * UNITS // 1_000_000)


def read_state(raw_lock: bytes, data: bytes) -> dict:
    """Content of the swap account, checked against every term."""
    lock = parse(raw_lock)
    terms = bytes.fromhex(lock["hash"] + lock["claimer"] + lock["refunder"]) + struct.pack(
        "<Qq", lock["amount"], lock["lock"])
    if len(data) != SIZE or data[0] not in (LOCKED, CLAIMED, REFUNDED) or data[1:113] != terms:
        raise ValueError("swap account does not match the terms")
    locked, closed = struct.unpack("<qq", data[113:129])
    return {"status": data[0], "lockedAt": locked, "closedAt": closed, "preimage": data[129:161]}
