"""What a guardian and a wallet prove to each other. TEST MODE, coins without value.

  package   signed by the key of the party in the swap (vault.py, `guard-proof`): the other party knows the number and
            the terms of the swap, and the way to the guardian, but cannot replace the package by a useless one
  receipt   signed by the guardian, for one swap, one exact package and one question (a random number chosen by the
            wallet). It says how the package is doing NOW:
              unknown   not kept here, or unreadable
              received  written down, but not looked after at this moment: just arrived, guardian just started, no
                        recent view of both chains, or no coins for the network fee
              active    both chains were read for this very package less than FRESH seconds ago
              over      the swap is finished

Ed25519 and ECDSA come from the `cryptography` library; nothing is invented here but the text that is signed."""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, utils
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

from common import CHAINS, PROFILE, Fail, require, write_json

FRESH = 60 if PROFILE == "lab" else 300  # seconds
NAME = re.compile(r"[0-9a-f]{32}-(alice|bob)")
NONCE = re.compile(r"[0-9a-f]{32}")


def oldest(chain: str) -> int:
    """Age of the last block after which a view of a public network is not the present any more."""
    return max(600, 6 * CHAINS[chain]["seconds"])


def _text(value) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":")).encode()


def digest(package: dict) -> str:
    return hashlib.sha256(_text(package)).hexdigest()


def proof_digest(name: str, number: int, package: str) -> bytes:
    """What the key of the party signs. The label keeps it apart from every transaction."""
    require(NAME.fullmatch(name) is not None and type(number) is int and 0 < number < 2**53
            and re.fullmatch(r"[0-9a-f]{64}", package) is not None, "bad guardian proof")
    return hashlib.sha256(f"gpubnb-guard-package-v1\n{name}\n{number}\n{package}".encode()).digest()


class Keeper:
    """The guardian's side: who may write a package, and what is said about it. Shared by watch.py and nodes.py."""

    def __init__(self, root: Path):
        path = root / "identity.json"
        if not path.exists():
            write_json(path, os.urandom(32).hex())  # whole or not at all: half a key would stop the guardian for good
        self.key = ed25519.Ed25519PrivateKey.from_private_bytes(bytes.fromhex(json.loads(path.read_text())))
        self.public = self.key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw).hex()
        (root / "guardian.pub").write_text(self.public)
        self.seen, self.lock = {}, threading.Lock()  # name -> (package, when both chains were last read, why not)

    @staticmethod
    def admit(name: str, folder: Path, r: dict) -> None:
        """Only the party itself gives or replaces its package, and never by an older one."""
        package, number = r["package"], r.get("number")
        party = package.get("party")
        require(NAME.fullmatch(name) is not None and name.endswith(f"-{party}"), "bad name")
        want = proof_digest(name, number, digest(package))
        try:
            key = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256K1(), bytes.fromhex(package["terms"][party]))
            key.verify(bytes.fromhex(r["proof"]), want, ec.ECDSA(utils.Prehashed(hashes.SHA256())))
        except (InvalidSignature, KeyError, TypeError, ValueError) as error:
            raise Fail("this package is not signed by its owner") from error
        path = folder / "number.json"
        require(not path.exists() or number >= json.loads(path.read_text()), "an older package")

    @staticmethod
    def admitted(folder: Path, number: int) -> None:
        write_json(folder / "number.json", number)

    def looked(self, name: str, package: dict, problem: str | None, *, invalidate: bool = False) -> None:
        """After each round of the guardian on this package."""
        with self.lock:
            # A confirmed adverse outcome invalidates even a recent healthy receipt.
            terms = package.get("terms", {})
            protected = {terms.get("long"), terms.get("short")} == {"dogecoin", "litecoin"}
            # For DOGE/LTC, do not extend a healthy receipt through a known
            # failure. The wallet may be just about to broadcast its funding.
            before = None if invalidate or (protected and problem is not None) else self.seen.get(name)
            at = time.monotonic() if problem is None else before[1] if before and before[0] == digest(package) else None
            self.seen[name] = (digest(package), at, problem)

    def receipt(self, name: str, folder: Path, nonce: str) -> dict:
        require(NAME.fullmatch(name) is not None and NONCE.fullmatch(nonce or "") is not None, "bad question")
        kept = None
        try:
            kept = digest(json.loads((folder / "package.json").read_text()))
        except (OSError, ValueError):
            pass
        with self.lock:
            package, at, problem = self.seen.get(name, (None, None, None))
        age = int(time.monotonic() - at) if at is not None and package == kept else None
        if kept is None:
            status = "unknown"
        elif (folder / "over").exists():
            status = "over"
        else:
            status = "active" if age is not None and age <= FRESH else "received"
        body = {"version": 1, "guardian": self.public, "name": name, "package": kept, "status": status, "age": age,
                "problem": problem, "nonce": nonce, "profile": PROFILE}
        return {"body": body, "sig": self.key.sign(b"gpubnb-guard-receipt-v1\n" + _text(body)).hex()}


class Guard:
    """The wallet's side: one guardian, reached by ask(request), known by its public key."""

    def __init__(self, ask, public: str | None, place: str):
        self.ask, self.public, self.place = ask, public, place

    def _read(self, answer, name: str, nonce: str) -> dict:
        try:
            receipt = answer["receipt"]
            body = receipt["body"]
            ed25519.Ed25519PublicKey.from_public_bytes(bytes.fromhex(self.public)).verify(
                bytes.fromhex(receipt["sig"]), b"gpubnb-guard-receipt-v1\n" + _text(body))
        except (InvalidSignature, KeyError, TypeError, ValueError) as error:
            raise Fail("this answer is not from the guardian of the link code") from error
        require(body["guardian"] == self.public and body["name"] == name and body["nonce"] == nonce
                and body["profile"] == PROFILE and body["version"] == 1, "the guardian answered another question")
        return body

    def _question(self, request: dict) -> dict:
        require(self.public is not None, "the guardian has no known identity: a new link code is needed")
        nonce, began = secrets.token_hex(16), time.monotonic()
        body = self._read(self.ask(request | {"nonce": nonce}), request["id"], nonce)
        return body | {"took": time.monotonic() - began}

    def give(self, name: str, package: dict, number: int, proof: str) -> dict:
        body = self._question({"op": "guard", "id": name, "package": package, "number": number, "proof": proof})
        require(body["package"] == digest(package) and body["status"] != "unknown", "the guardian kept another package")
        return body

    def state(self, name: str, package: str) -> tuple[str, str | None]:
        """("active" | "received" | "over" | "unknown", why) for exactly this package, now."""
        status, why, _ = self.observation(name, package)
        return status, why

    def observation(self, name: str, package: str) -> tuple[str, str | None, float]:
        """Keep the original freshness deadline, even when the UI polls later."""
        began = time.monotonic()
        body = self._question({"op": "guard-state", "id": name})
        if body["package"] != package:
            return "unknown", "it does not have this package", 0.0
        if body["status"] != "active":
            return body["status"], body["problem"], 0.0
        age = body["age"]
        if type(age) is not int or age < 0 or age + body["took"] >= FRESH:
            return "received", "its last look at the chains is too old", 0.0
        return "active", body["problem"], began + FRESH - age
