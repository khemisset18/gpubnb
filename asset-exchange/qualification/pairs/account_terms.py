"""Description of one HTLC on an account chain (Ethereum, Solana): pure functions.

The engine handles the lock of a UTXO chain as script bytes. Here the same role is played by a canonical JSON text
that names every term, including the contract. Any difference gives another lock, which nobody will look at.
"""
from __future__ import annotations

import json
import re

ACCOUNT_CHAINS = ("ethereum", "solana")
SIZES = {"ethereum": 20, "solana": 32}  # address length, contract included
FIELDS = {"chain", "network", "contract", "hash", "claimer", "refunder", "amount", "lock"}


def describe(**terms) -> bytes:
    raw = json.dumps(terms, sort_keys=True, separators=(",", ":")).encode()
    parse(raw)
    return raw


def parse(raw: bytes) -> dict:
    """Strict: refuses anything describe() would not produce."""
    t = json.loads(raw)
    if not isinstance(t, dict) or set(t) != FIELDS or t["chain"] not in ACCOUNT_CHAINS:
        raise ValueError("not a lock of an account chain")
    if json.dumps(t, sort_keys=True, separators=(",", ":")).encode() != raw:
        raise ValueError("lock description is not canonical")
    size = 2 * SIZES[t["chain"]]
    for name, length in (("contract", size), ("claimer", size), ("refunder", size), ("hash", 64)):
        if not isinstance(t[name], str) or not re.fullmatch(f"[0-9a-f]{{{length}}}", t[name]):
            raise ValueError(f"invalid {name}")
        if not int(t[name], 16):
            raise ValueError(f"null {name}")
    if t["claimer"] == t["refunder"]:
        raise ValueError("claimer and refunder must differ")
    for name in ("amount", "lock"):
        if type(t[name]) is not int or not 0 < t[name] < (2**63 if t["chain"] == "solana" else 2**128):
            raise ValueError(f"invalid {name}")
    if not isinstance(t["network"], str) or not re.fullmatch(r"[0-9A-Za-z]{1,64}", t["network"]):
        raise ValueError("invalid network")
    return t
