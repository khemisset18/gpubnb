"""The seed on disk, closed by the user's password: scrypt (RFC 7914) then AES-256-GCM, both from standard libraries.

Without the password the file is useless, and nobody can reset it: only the backup code opens the wallet again."""
from __future__ import annotations

import hashlib
import os
import unicodedata

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from lab_nodes import Fail, require

COST = {"n": 2**17, "r": 8, "p": 1}  # 128 MiB and about half a second for each password tried
MINIMUM = 10


def check_password(password) -> None:
    require(isinstance(password, str) and MINIMUM <= len(password) <= 200 and len(set(password)) >= 5, "password too weak")


def _key(password: str, salt: bytes, cost: dict) -> bytes:
    text = unicodedata.normalize("NFKC", password).encode()  # the same accents typed on another keyboard
    return hashlib.scrypt(text, salt=salt, **cost, maxmem=2**28, dklen=32)


def _label(cost: dict) -> bytes:
    return f"gpubnb-exchange-seed-v1:{cost['n']}:{cost['r']}:{cost['p']}".encode()


def close(seed: bytes, password: str) -> dict:
    check_password(password)
    salt, nonce = os.urandom(16), os.urandom(12)
    box = AESGCM(_key(password, salt, COST)).encrypt(nonce, seed, _label(COST))
    return {"version": 1, "scrypt": COST, "salt": salt.hex(), "nonce": nonce.hex(), "box": box.hex()}


def open_box(box: dict, password) -> bytes:
    require(isinstance(box, dict) and box.get("version") == 1 and box.get("scrypt") == COST, "unknown wallet file")
    require(isinstance(password, str) and 0 < len(password) <= 200, "wrong password")
    try:
        seed = AESGCM(_key(password, bytes.fromhex(box["salt"]), COST)).decrypt(
            bytes.fromhex(box["nonce"]), bytes.fromhex(box["box"]), _label(COST))
    except InvalidTag as error:
        raise Fail("wrong password") from error
    require(len(seed) == 32, "unknown wallet file")
    return seed
