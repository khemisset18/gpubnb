"""Addresses, as other wallets write them. One that is not surely right is refused: a payment cannot be undone.

    parse(chain, text) -> output script of a coin chain, or account of Ethereum (20 bytes) or Solana (32 bytes)
    show(chain, raw)   -> the address of a script or account, given in hexadecimal

Only the addresses of the networks of this profile: a real one is refused on a test network, and the other way round. For Bitcoin and Litecoin, only the addresses that name
their network (tb1..., rltc1...): on test networks the older ones are written the same way for several coins."""
from __future__ import annotations

import hashlib
import re

from common import PROFILE, REAL, require

import eth_leg
import sol_leg

LETTERS = "qpzry9x8gf2tvdw0s3jn54khce6mua7l"
DIGITS = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"
SEGWIT = {"bitcoin": "bcrt", "litecoin": "rltc", "pearl": "rprl"} if PROFILE == "lab" else {"bitcoin": "tb"}
VERSIONS = {"pearl": (1,)}  # others: 0 and 1
BASE58 = {"dogecoin": (b"\x6f", b"\xc4"), "zcash": (b"\x1d\x25", b"\x1c\xba")} if PROFILE == "lab" else {}  # key, script
CASH = {"bitcoin-cash": "bchreg"} if PROFILE == "lab" else {}
if REAL:
    SEGWIT = {"bitcoin": "bc", "litecoin": "ltc", "pearl": "prl"}
    BASE58, CASH = {"dogecoin": (b"\x1e", b"\x16"), "zcash": (b"\x1c\xb8", b"\x1c\xbd")}, {"bitcoin-cash": "bitcoincash"}
ACCOUNTS = ("ethereum", "solana")
WRONG_NETWORK, TYPING = "bad address: not of this network", "bad address: typing error"


def _regroup(values, size: int, to: int, fill: bool) -> list[int]:
    """Bits taken by groups of one size, given back by groups of another."""
    bits = "".join(f"{v:0{size}b}" for v in values)
    rest = len(bits) % to
    if rest and fill:
        bits += "0" * (to - rest)
    elif rest:
        require(rest < size and "1" not in bits[-rest:], "bad address")
        bits = bits[:-rest]
    return [int(bits[i:i + to], 2) for i in range(0, len(bits), to)]


def _letters(text: str, separator: str) -> tuple[str, list[int]]:
    require(text in (text.lower(), text.upper()) and len(text) <= 90, "bad address")
    prefix, _, body = text.lower().rpartition(separator)
    require(len(body) > 8 and all(c in LETTERS for c in body), "bad address")
    return prefix, [LETTERS.index(c) for c in body]


def _segwit_check(prefix: str, data: list[int]) -> int:
    check = 1
    for v in [ord(c) >> 5 for c in prefix] + [0] + [ord(c) & 31 for c in prefix] + data:
        top = check >> 25
        check = (check & 0x1FFFFFF) << 5 ^ v
        for i, g in enumerate((0x3B6A57B2, 0x26508E6D, 0x1EA119FA, 0x3D4233DD, 0x2A1462B3)):
            check ^= g if top >> i & 1 else 0
    return check


def segwit(text: str, prefix: str, versions=(0, 1)) -> bytes:
    """BIP 173 and BIP 350."""
    found, data = _letters(text, "1")
    require(found == prefix, WRONG_NETWORK)
    version = data[0]
    require(_segwit_check(prefix, data) == (1 if version == 0 else 0x2BC830A3), TYPING)
    program = bytes(_regroup(data[1:-6], 5, 8, False))
    require(version in versions and len(program) in ((20, 32) if version == 0 else (32,)), "bad address")
    return bytes([0x51 if version else 0, len(program)]) + program


def segwit_address(spk: bytes, prefix: str) -> str:
    require(spk[:2] in (b"\0\x14", b"\0\x20", b"\x51\x20") and len(spk) == 2 + spk[1], "no address for this output")
    version = min(spk[0], 1)
    data = [version] + _regroup(spk[2:], 8, 5, True)
    check = _segwit_check(prefix, data + [0] * 6) ^ (0x2BC830A3 if version else 1)
    return prefix + "1" + "".join(LETTERS[d] for d in data + [check >> 5 * (5 - i) & 31 for i in range(6)])


def _cash_check(prefix: str, data: list[int]) -> int:
    check = 1
    for v in [ord(c) & 31 for c in prefix] + [0] + data:
        top = check >> 35
        check = (check & 0x07FFFFFFFF) << 5 ^ v
        for i, g in enumerate((0x98F2BC8E61, 0x79B76D99E2, 0xF33E5FB3C4, 0xAE2EABE2A8, 0x1E4F43E470)):
            check ^= g if top >> i & 1 else 0
    return check ^ 1


def cash(text: str, prefix: str) -> bytes:
    """CashAddr of Bitcoin Cash, for a key or a script. The network name may be left out, as wallets do."""
    found, data = _letters(text if ":" in text else (prefix.upper() if text.isupper() else prefix) + ":" + text, ":")
    require(found == prefix, WRONG_NETWORK)
    require(_cash_check(prefix, data) == 0, TYPING)
    body = bytes(_regroup(data[:-8], 5, 8, False))
    require(len(body) == 21 and body[0] in (0, 8), "bad address")
    return _script(body[1:], body[0] == 8)


def cash_address(spk: bytes, prefix: str) -> str:
    key, is_script = _payee(spk)
    data = _regroup(bytes([8 if is_script else 0]) + key, 8, 5, True)
    check = _cash_check(prefix, data + [0] * 8)
    return prefix + ":" + "".join(LETTERS[d] for d in data + [check >> 5 * (7 - i) & 31 for i in range(8)])


def _script(digest: bytes, is_script: bool) -> bytes:
    return b"\xa9\x14" + digest + b"\x87" if is_script else b"\x76\xa9\x14" + digest + b"\x88\xac"


def _payee(spk: bytes) -> tuple[bytes, bool]:
    for digest, is_script in ((spk[3:23], False), (spk[2:22], True)):
        if spk == _script(digest, is_script) and len(digest) == 20:
            return digest, is_script
    require(False, "no address for this output")
    raise AssertionError


def _twice(raw: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]


def base58(text: str, prefixes: tuple[bytes, bytes]) -> bytes:
    """Base58Check, for a key or a script."""
    require(re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{25,40}", text) is not None, "bad address")
    number = 0
    for c in text:
        number = number * 58 + DIGITS.index(c)
    size = len(prefixes[0]) + 24
    require(number >> 8 * size == 0, "bad address")
    raw = number.to_bytes(size, "big")
    require(base58_text(raw) == text and _twice(raw[:-4]) == raw[-4:], TYPING)
    require(raw[:-24] in prefixes, WRONG_NETWORK)
    return _script(raw[-24:-4], raw[:-24] == prefixes[1])


def base58_text(raw: bytes) -> str:
    number, out = int.from_bytes(raw, "big"), ""
    while number:
        number, digit = divmod(number, 58)
        out = DIGITS[digit] + out
    return "1" * (len(raw) - len(raw.lstrip(b"\0"))) + out


def base58_address(spk: bytes, prefixes: tuple[bytes, bytes]) -> str:
    digest, is_script = _payee(spk)
    raw = prefixes[is_script] + digest
    return base58_text(raw + _twice(raw))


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
    require(isinstance(text, str), "bad address")
    text = text.strip()
    if chain in SEGWIT:
        return segwit(text, SEGWIT[chain], VERSIONS.get(chain, (0, 1)))
    if chain in BASE58:
        return base58(text, BASE58[chain])
    if chain in CASH:
        return cash(text, CASH[chain])
    require(chain in ACCOUNTS, "bad address")
    if chain == "ethereum":
        out = ethereum(text)
        require(int.from_bytes(out, "big") > 0xFFFF, "bad address: nobody owns it")
    else:  # a program account has no key: what it receives may be lost
        out = solana(text)
        require(any(out) and sol_leg.on_curve(out), "bad address: nobody owns it")
    return out


def show(chain: str, raw: str) -> str:
    spk = bytes.fromhex(raw)
    if chain == "ethereum":
        digits, marks = raw.lower(), eth_leg.keccak(raw.lower().encode()).hex()
        return "0x" + "".join(c.upper() if int(m, 16) > 7 else c for c, m in zip(digits, marks))
    if chain == "solana":
        return sol_leg.b58(spk)
    if chain in SEGWIT:
        return segwit_address(spk, SEGWIT[chain])
    return cash_address(spk, CASH[chain]) if chain in CASH else base58_address(spk, BASE58[chain])
