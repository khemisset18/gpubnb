"""Where the user wants to send coins. An address that is not surely right is refused: a payment cannot be undone.

    parse(chain, text) -> output script of a coin chain, or account of Ethereum (20 bytes) or Solana (32 bytes)

Public test networks: the address of that network only, checksum included. Laboratory: the script or account in
hexadecimal, as the page shows it, since these private networks have no address of their own."""
from __future__ import annotations

import re

from common import PROFILE, require

import eth_leg
import sol_leg

LETTERS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
KEY, SCRIPT = r"76a914[0-9a-f]{40}88ac", r"a914[0-9a-f]{40}87"
SEGWIT = r"0014[0-9a-f]{40}|0020[0-9a-f]{64}|5120[0-9a-f]{64}"
LAB = {"bitcoin": SEGWIT, "litecoin": SEGWIT, "pearl": r"5120[0-9a-f]{64}", "dogecoin": f"{KEY}|{SCRIPT}",
       "zcash": f"{KEY}|{SCRIPT}", "bitcoin-cash": f"{KEY}|{SCRIPT}", "ethereum": r"[0-9a-f]{40}", "solana": r"[0-9a-f]{64}"}


def _checksum(prefix: str, data: list[int]) -> int:
    check = 1
    for v in [ord(c) >> 5 for c in prefix] + [0] + [ord(c) & 31 for c in prefix] + data:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ v
        for i, g in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= g if top >> i & 1 else 0
    return check


def segwit(text: str, prefix: str) -> bytes:
    """BIP 173 and BIP 350."""
    require(text in (text.lower(), text.upper()) and len(text) <= 90, "bad address")
    text = text.lower()
    require(text.startswith(prefix + "1"), "bad address: not of this network")
    body = text[len(prefix) + 1:]
    require(len(body) > 7 and all(c in LETTERS for c in body), "bad address")
    data = [LETTERS.index(c) for c in body]
    version = data[0]
    require(version in (0, 1) and _checksum(prefix, data) == (1 if version == 0 else 0x2BC830A3), "bad address: typing error")
    bits = "".join(f"{d:05b}" for d in data[1:-6])
    size = len(bits) // 8
    require(size in ((20, 32) if version == 0 else (32,)) and len(bits) - 8 * size < 5 and "1" not in bits[8 * size:], "bad address")
    return bytes([0x51 if version else 0, size]) + int(bits[:8 * size], 2).to_bytes(size, "big")


def ethereum(text: str) -> bytes:
    require(re.fullmatch(r"0x[0-9a-fA-F]{40}", text) is not None, "bad address")
    raw = text[2:]
    if raw not in (raw.lower(), raw.upper()):  # EIP-55: capitals are the checksum
        marks = eth_leg.keccak(raw.lower().encode()).hex()
        require(all(c.isdigit() or c.isupper() == (int(m, 16) > 7) for c, m in zip(raw, marks)), "bad address: typing error")
    return bytes.fromhex(raw)


def solana(text: str) -> bytes:
    require(re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}", text) is not None, "bad address")
    try:
        return sol_leg.unb58(text)
    except (ValueError, OverflowError):
        require(False, "bad address")
        raise


def parse(chain: str, text: str) -> bytes:
    require(chain in LAB and isinstance(text, str), "bad address")
    text = text.strip()
    if PROFILE == "lab":
        require(re.fullmatch(LAB[chain], text) is not None, "bad address")
        out = bytes.fromhex(text)
    else:
        require(chain in ("bitcoin", "ethereum", "solana"), "bad address")
        out = segwit(text, "tb") if chain == "bitcoin" else ethereum(text) if chain == "ethereum" else solana(text)
    if chain == "ethereum":
        require(int.from_bytes(out, "big") > 0xFFFF, "bad address: nobody owns it")
    if chain == "solana":  # a program account has no key: what it receives may be lost
        require(any(out) and sol_leg.on_curve(out), "bad address: nobody owns it")
    return out
