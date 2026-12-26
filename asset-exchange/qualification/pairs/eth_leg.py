"""Ethereum HTLC leg: calls to the unmodified Boltz EtherSwap contract, in EIP-1559 transactions (pure functions).

No node, no network, no private key: signatures come from the external signer. The contract, its licence and its
origin are in ../account-chains/ethereum. `network` in a lock description is the decimal chain id.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from account_terms import parse
from native_regtest import decode_der
from taproot import G, N, P, _add, _mul

ARTIFACT = Path(__file__).resolve().parent.parent / "account-chains" / "ethereum" / "EtherSwap.json"
# Limits, not prices: unused gas is not paid. Osaka uses at most 48,028. The Amsterdam rules, active on Sepolia before
# Mainnet, charge far more for new storage and new accounts: the first limits (120,000) would have made a claim fail.
GAS = {"lock": 400_000, "claim": 400_000, "refund": 400_000}
LOCK, CLAIM, REFUND = "0899146b", "cd413efa", "36504721"  # lock(h,claimer,t); claim and refund name every party


def keccak(data: bytes) -> bytes:
    return hashlib.new("KECCAK-256", data).digest()  # OpenSSL 3.2 or later


LOCKUP_EVENT = keccak(b"Lockup(bytes32,uint256,address,address,uint256)").hex()
CLAIM_EVENT = keccak(b"Claim(bytes32,bytes32)").hex()
REFUND_EVENT = keccak(b"Refund(bytes32)").hex()


def _word(value) -> bytes:
    raw = value.to_bytes(32, "big") if isinstance(value, int) else bytes.fromhex(value)
    return raw.rjust(32, b"\0")


def rlp(item) -> bytes:
    if isinstance(item, int):
        item = item.to_bytes((item.bit_length() + 7) // 8, "big")
    if isinstance(item, bytes):
        if len(item) == 1 and item[0] < 0x80:
            return item
        head, body = 0x80, item
    else:
        head, body = 0xC0, b"".join(rlp(x) for x in item)
    if len(body) < 56:
        return bytes([head + len(body)]) + body
    size = len(body).to_bytes((len(body).bit_length() + 7) // 8, "big")
    return bytes([head + 55 + len(size)]) + size + body


def point(public: bytes) -> tuple[int, int]:
    x = int.from_bytes(public[1:], "big")
    y = pow((pow(x, 3, P) + 7) % P, (P + 1) // 4, P)
    if len(public) != 33 or public[0] not in (2, 3) or x >= P or y * y % P != (pow(x, 3, P) + 7) % P:
        raise ValueError("not a compressed public key")
    return x, y if y % 2 == public[0] % 2 else P - y


def address(public: bytes) -> str:
    x, y = point(public)
    return keccak(x.to_bytes(32, "big") + y.to_bytes(32, "big"))[12:].hex()


def call_data(lock: dict, action: str, preimage: bytes = b"") -> bytes:
    if action == "lock":
        return bytes.fromhex(LOCK) + _word(lock["hash"]) + _word(lock["claimer"]) + _word(lock["lock"])
    if action == "claim" and hashlib.sha256(preimage).hexdigest() != lock["hash"]:
        raise ValueError("wrong preimage")
    if action not in ("claim", "refund"):
        raise ValueError("unknown action")
    first = preimage.hex() if action == "claim" else lock["hash"]
    return bytes.fromhex(CLAIM if action == "claim" else REFUND) + b"".join(
        _word(x) for x in (first, lock["amount"], lock["claimer"], lock["refunder"], lock["lock"]))


def deposit_data(raw_lock: bytes) -> bytes:
    """Call that lets any other account make the deposit: it is refunded to the refunder of the lock, never to the payer."""
    lock = parse(raw_lock)
    return keccak(b"lock(bytes32,address,address,uint256)")[:4] + b"".join(_word(lock[k]) for k in ("hash", "claimer", "refunder", "lock"))


def swap_id(lock: dict) -> bytes:
    """Key of the swap in the public mapping `swaps` of the contract (hashValues)."""
    return keccak(b"".join(_word(lock[k]) for k in ("hash", "amount", "claimer", "refunder", "lock")))


def fields(raw_lock: bytes, action: str, nonce: int, max_fee: int, preimage: bytes = b"") -> list:
    """Unsigned EIP-1559 transaction. max_fee is per gas; the block producer may get up to a tenth of it."""
    lock = parse(raw_lock)
    if lock["chain"] != "ethereum":
        raise ValueError("not an Ethereum lock")
    return [int(lock["network"]), nonce, max(1, max_fee // 10), max_fee, GAS[action], bytes.fromhex(lock["contract"]),
            lock["amount"] if action == "lock" else 0, call_data(lock, action, preimage), []]


def digest(tx: list) -> bytes:
    return keccak(b"\x02" + rlp(tx))


def signed(tx: list, der: bytes, public: bytes) -> tuple[str, bytes]:
    """(transaction hash, raw transaction) from the DER signature of the signer (low S already enforced there)."""
    r, s = decode_der(der)
    z, own = int.from_bytes(digest(tx), "big"), point(public)
    w = pow(s, -1, N)
    found = _add(_mul(G, z * w % N), _mul(own, r * w % N))
    if found is None or found[0] % N != r or s > N // 2:
        raise ValueError("signature does not match")
    raw = b"\x02" + rlp([*tx, found[1] & 1 if found[0] < N else 2 | found[1] & 1, r, s])
    return "0x" + keccak(raw).hex(), raw


def artifact() -> dict:
    return json.loads(ARTIFACT.read_text())


def runtime_matches(code: bytes) -> bool:
    """The deployed code is ours, apart from the domain separator written by the constructor."""
    known = artifact()
    want = bytearray(bytes.fromhex(known["runtime"]))
    if len(code) != len(want):
        return False
    got = bytearray(code)
    for start in known["immutables"]:
        got[start:start + 32] = want[start:start + 32] = bytes(32)
    return got == want


def read_events(raw_lock: bytes, logs: list[dict], call_of, open_at_tip: bool) -> tuple[dict, dict]:
    """(outputs, spends) of this exact swap, from the contract's logs that carry its secret hash.

    Lockup logs name every term. Claim and Refund logs only carry the secret hash, and anybody may lock one wei with
    the same hash and refund it: such a log says nothing about our swap. The call that produced it is checked, and
    failing that the state of the contract. call_of(transaction hash) -> (destination, call data).
    """
    lock = parse(raw_lock)
    outputs, spends, current, doubtful = {}, {}, None, []
    for log in sorted(logs, key=lambda x: (int(x["blockNumber"], 16), int(x["logIndex"], 16))):
        topics, data = [t[2:] for t in log["topics"]], bytes.fromhex(log["data"][2:])
        height, here = int(log["blockNumber"], 16), (log["transactionHash"], int(log["logIndex"], 16))
        if log.get("removed") or log["address"][2:].lower() != lock["contract"] or topics[1] != lock["hash"]:
            continue
        if topics[0] == LOCKUP_EVENT:
            if topics[2:] == [_word(lock["claimer"]).hex(), _word(lock["refunder"]).hex()] \
                    and data == _word(lock["amount"]) + _word(lock["lock"]):
                current, doubtful = here, []
                outputs[here] = {"value": lock["amount"], "height": height}
        elif current and topics[0] in (CLAIM_EVENT, REFUND_EVENT):
            preimage = data if topics[0] == CLAIM_EVENT else b""
            to, sent = call_of(log["transactionHash"])
            spend = {"txid": log["transactionHash"], "height": height, "pushes": [preimage] if preimage else []}
            ours = call_data(lock, "claim", preimage) if preimage else call_data(lock, "refund")
            if (to or "").lower() == "0x" + lock["contract"] and bytes.fromhex(sent[2:]) == ours:
                spends[current], current = spend, None
            else:
                doubtful.append(spend)
    if current and doubtful and not open_at_tip:  # closed through another call (batch, router): prefer a secret
        spends[current] = next((s for s in doubtful if s["pushes"]), doubtful[-1])
    return outputs, spends
