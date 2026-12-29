#!/usr/bin/env python3
"""The vault: the only program that holds the user's keys. TEST MODE, coins without value.

    vault.py <directory>          answers on <directory>/vault.sock and, for each swap, on <directory>/swaps/<id>.sock

Without the password it signs five things and nothing else, so that even a hijacked wallet or web page cannot send coins
to a stranger:

  deposit   the lock of a swap opened here, for the exact script and amount of its terms; change comes back
  claim and refund of that swap, towards the user's own address (policy of signer_service.py)
  gas       from the user's Ethereum or Solana account to the user's own account of one swap, and `sweep` back
  child     from one of the user's coins to the user, to speed up a payment
  guard-proof  not a payment: "this package for the guardian comes from me" (watching.py)

With the password, it pays an address that the user typed. Each of these orders has a number, given by the page when the
user confirms. The network, address, amount and dearest fee belong to that number, and the signed payment is written down
here before anybody else sees it: the same number asked again gives the same payment, never a second one.

Two things bring a wallet back on another computer: the backup code, which is that seed, on paper; and backup.json, which
says what the keys are used for at this moment (terms of the swaps, orders, addresses). That file is closed by a key made
from the seed (AES-256-GCM), written again at each change, and useless without the code. Without it the coins of the
wallet come back, but not those of a swap that was running, except through the guardians.

All keys come from one 32-byte seed (HKDF, RFC 5869): the backup code is that seed. The seed never leaves this process,
except through `backup`, which asks for the password again. On disk it is closed by that password (lockbox.py). The keys
of an open vault are only in the memory of this process: no file, not even in /dev/shm, and no other program is given
one. The process leaves no core dump and the system refuses that others read its memory (main). After every start the
vault is locked: until the password is typed it signs nothing, only the guardian works.
What this does not stop: a program already running as this Unix user can ask on the socket what the wallet may ask, wait
for the password on the page, or replace these files. Only a separate device with its own screen would (not done).
"""
from __future__ import annotations

import ctypes
import hashlib
import hmac
import json
import os
import re
import resource
import shutil
import signal
import struct
import sys
import threading
import time
from pathlib import Path

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec, ed25519, utils
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from common import (CHAIN_ID, CHAINS, GAS, GAS_PRICE, REAL, Fail, alone, leave_with_parent, network_id, require, serve,  # noqa: E402
                    write_json)

import destination  # noqa: E402
import lockbox  # noqa: E402
import eth_leg  # noqa: E402
import legs  # noqa: E402
import signer_service  # noqa: E402
import sol_leg  # noqa: E402
import taproot  # noqa: E402
from account_terms import ACCOUNT_CHAINS  # noqa: E402
from doge_leg import legacy_sighash, serialize_legacy_tx  # noqa: E402
from segwit_v0 import bip143_digest, dsha, serialize_witness_tx  # noqa: E402
from native_regtest import encode_der  # noqa: E402
from swap_engine import check_terms, scripts  # noqa: E402
from watching import proof_digest  # noqa: E402

UTXO = ("bitcoin", "litecoin", "dogecoin", "zcash", "bitcoin-cash", "pearl")
RATE = {"bitcoin": 2, "litecoin": 10, "dogecoin": 1_000, "bitcoin-cash": 2, "pearl": 2}  # atomic units per byte
if REAL:
    RATE["bitcoin"] = 3
MAX_INPUTS = 60
GWEI = 10**9
ID = re.compile(r"[0-9a-f]{32}")


def hkdf(seed: bytes, label: str, size: int) -> bytes:
    key, out, block = hmac.new(b"gpubnb-exchange-test-v1", seed, hashlib.sha256).digest(), b"", b""
    while len(out) < size:
        block = hmac.new(key, block + label.encode() + bytes([len(out) // 32 + 1]), hashlib.sha256).digest()
        out += block
    return out[:size]


KINDS = ("swaps", "payouts", "orders")  # what the vault writes down, one file each
BACKUP, BACKUP_LABEL = "backup.json", b"gpubnb-exchange-backup-v1"


class CoinKey:
    """secp256k1 key held in this process. Signs with the `cryptography` library (OpenSSL), except the Schnorr form that
    Pearl needs, which that library does not offer: taproot.py, checked against the vectors of BIP 340."""

    def __init__(self, secret: int):
        self._secret, self._key = secret, ec.derive_private_key(secret, ec.SECP256K1())
        self.public = self._key.public_key().public_bytes(Encoding.X962, PublicFormat.CompressedPoint)

    def sign(self, digest: bytes) -> bytes:
        require(len(digest) == 32, "32-byte digest required")
        r, s = utils.decode_dss_signature(self._key.sign(digest, ec.ECDSA(utils.Prehashed(hashes.SHA256()))))
        return encode_der(r, min(s, taproot.N - s)) + b"\x01"  # low S, SIGHASH_ALL

    def schnorr(self, digest: bytes) -> bytes:
        return taproot.schnorr_sign(self._secret, digest, os.urandom(32))

    def __repr__(self):
        return f"CoinKey({self.public.hex()})"


class AccountKey:
    """Ed25519 key of a Solana account, held in this process."""

    def __init__(self, secret: bytes):
        self._key = ed25519.Ed25519PrivateKey.from_private_bytes(secret)
        self.public = self._key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)

    def sign(self, message: bytes) -> bytes:
        return self._key.sign(message)

    def __repr__(self):
        return f"AccountKey({self.public.hex()})"


DUST = {c: 10_000_000 if c == "dogecoin" else 2_000 for c in UTXO}  # smallest output worth making


def own_spk(chain: str, public: bytes) -> bytes:
    if chain in ("bitcoin", "litecoin"):
        return b"\0\x14" + legs.hash160(public)
    return b"\x51\x20" + public[1:] if chain == "pearl" else legs.p2pkh_spk(public)


def network_fee(chain: str, inputs: int, outputs: int) -> int:
    if chain == "zcash":  # ZIP 317, four times the minimum: the most a block template takes into account
        return 4 * 5_000 * max(2, inputs, outputs + 1)
    return RATE[chain] * (150 * inputs + 45 * outputs + 20)


def legacy_output(raw: bytes, vout: int) -> int:
    """Value of one output of a legacy transaction. Dogecoin signatures do not cover the amounts spent: a lying node
    could make the user burn a coin as a fee. So the previous transaction itself is asked for, and checked."""
    at = 4

    def number():
        nonlocal at
        n = raw[at]
        size = {0xFD: 2, 0xFE: 4, 0xFF: 8}.get(n, 0)
        at += 1 + size
        return int.from_bytes(raw[at - size:at], "little") if size else n
    for _ in range(number()):
        at += 36
        size = number()  # not `at += number()`: number() moves `at` itself
        at += size + 4
    for n in range(number()):
        value = struct.unpack("<q", raw[at:at + 8])[0]
        at += 8
        size = number()
        at += size
        if n == vout:
            return value
    raise Fail("no such output")


def memory_directory(root: Path) -> Path:
    """Where earlier versions put the keys of an open vault. Nothing is written there any more; what a killed one left
    behind is still found and removed."""
    return Path("/dev/shm") / f"gpubnb-{os.getuid()}-{hashlib.sha256(str(root.resolve()).encode()).hexdigest()[:16]}"


def forget_keys(root: Path) -> None:
    path = memory_directory(root)
    if path.is_symlink() or path.exists():
        require(not path.is_symlink() and path.is_dir() and path.stat().st_uid == os.getuid(), f"{path} is not ours")
        shutil.rmtree(path)


class Locked:
    """What answers on vault.sock: nothing but the password until the vault is open."""

    def __init__(self, root: Path):
        self.root, self.path, self.vault, self.busy = root, root / "seed", None, threading.Lock()
        self.wrong, self.until = 0, 0.0  # wrong passwords in a row; nothing is tried before that moment
        forget_keys(root)

    def _stored(self):
        return json.loads(self.path.read_text()) if self.path.exists() else None

    def state(self) -> str:
        if self.vault:
            return "ready"
        stored = self._stored()
        # A seed in clear is a wallet of the first test version: it must get a password before it is used again.
        return "new" if stored is None else "unprotected" if isinstance(stored, str) else "locked"

    def _open(self, seed: bytes) -> dict:
        vault = Vault(self.root, seed)
        self.vault = vault
        return {"state": "ready"}

    def _seed(self, password) -> bytes:
        """After five wrong passwords, each new try costs twice the time of the one before, up to a minute."""
        require(time.monotonic() >= self.until, "too many wrong passwords: wait a little")
        try:
            seed = lockbox.open_box(self._stored(), password)
        except Fail as error:
            if "wrong password" in str(error):
                self.wrong += 1
                self.until = time.monotonic() + (min(60, 2 ** (self.wrong - 4)) if self.wrong >= 5 else 0)
            raise
        self.wrong = 0
        return seed

    def create(self, password: str, code: str | None = None, file: str | None = None) -> dict:
        state = self.state()
        require(state in ("new", "unprotected"), "this wallet already exists")
        require(state == "new" or not code, "this wallet already exists")
        seed = read_code(code) if code else os.urandom(32) if state == "new" else bytes.fromhex(self._stored())
        require(not file or code, "backup code: needed to open the backup file")
        kept = open_backup(seed, file) if file else None  # before anything is written: a wrong file changes nothing
        write_json(self.path, lockbox.close(seed, password))
        shutil.rmtree(self.root / "keys", ignore_errors=True)  # keys in clear of the first test version
        if kept:
            put_back(self.root, kept)
        return self._open(seed)

    def answer(self, r: dict):
        op = r["op"]
        if op == "status":
            return {"state": self.state()}
        if op in ("create", "unlock", "backup", "password", "send", "payout"):
            with self.busy:  # one password at a time: 128 MiB each
                if op == "create":
                    return self.create(r["password"], r.get("code"), r.get("file"))
                require(self.state() in ("locked", "ready"), "this wallet has no password yet")
                seed = self._seed(r["password"])
                if op == "send":  # the only payment to somebody else: never without the password
                    require(self.vault is not None, "the vault is locked")
                    return self.vault.order(r)
                if op == "payout":  # or this one, agreed before the swap: see Vault.forward
                    require(self.vault is not None, "the vault is locked")
                    return self.vault.payout(r["id"], r["chain"], r["to"], bool(r.get("back")))
                if op == "backup":
                    return write_code(seed)
                if op == "password":
                    write_json(self.path, lockbox.close(seed, r["new"]))
                    return {"state": self.state()}
                return self._open(seed) if self.vault is None else {"state": "ready"}
        require(self.vault is not None, "the vault is locked")
        return self.vault.answer(r)


class Vault:
    def __init__(self, root: Path, seed: bytes):
        self.root, self.seed, self.keys, self.lock, self.forwarding = root, seed, {}, threading.Lock(), threading.Lock()
        self.saving, self.name = threading.Lock(), hashlib.sha256(hkdf(seed, "wallet-name", 32)).hexdigest()[:8]
        for name in KINDS:
            (root / name).mkdir(mode=0o700, exist_ok=True)
        forget_keys(root)
        self.damaged = []
        for kind in KINDS:
            for path in sorted((root / kind).glob("*.json")):
                try:
                    require(isinstance(json.loads(path.read_text()), dict), "not a record")
                    if kind == "swaps":
                        self._listen(path.stem)
                except (Fail, KeyError, OSError, TypeError, ValueError):  # one bad file must not close all the others
                    self.damaged.append(f"{kind}/{path.name}")
                    path.replace(path.with_name(path.name + ".damaged"))
        self.damaged += [f"{p.parent.name}/{p.name}" for k in KINDS for p in (root / k).glob("*.damaged") if f"{k}/{p.stem}" not in self.damaged]
        self.keep_backup()

    # --- backup ------------------------------------------------------------------------------
    def _records(self) -> dict:
        return {k: {p.stem: json.loads(p.read_text()) for p in sorted((self.root / k).glob("*.json"))}
                for k in KINDS}

    def check_backup(self, text: str) -> dict:
        """Read only. Compare authenticated records, never return the decrypted data."""
        require(isinstance(text, str) and 0 < len(text) <= 3 * 1024 * 1024, "backup file: unreadable")
        kept = open_backup(self.seed, text)
        with self.saving:
            live = self._records()
            return {"matches": kept == live and not self.damaged,
                    "damaged": bool(self.damaged),
                    "counts": {kind: len(kept[kind]) for kind in KINDS}}

    def keep_backup(self) -> None:
        """After every change, and also in GPUBNB_BACKUP_DIR: a copy on the same disk does not survive the disk."""
        with self.saving:
            box = close_backup(self.seed, self._records())
            write_json(self.root / BACKUP, box)
            elsewhere = os.environ.get("GPUBNB_BACKUP_DIR")
            if elsewhere:
                try:
                    write_json(Path(elsewhere) / f"gpubnb-echange-{self.name}.sauvegarde", box)
                except OSError as error:  # a stick that was taken away must not stop a payment
                    print(f"no copy of the backup in {elsewhere}: {error}", flush=True)

    # --- keys --------------------------------------------------------------------------------
    def key(self, label: str) -> CoinKey:
        """secp256k1 key of this label: wallet-<chain>, or swap-<id>."""
        with self.lock:
            if label not in self.keys:
                self.keys[label] = CoinKey(int.from_bytes(hkdf(self.seed, "secp256k1:" + label, 48), "big") % (taproot.N - 1) + 1)
            return self.keys[label]

    def solana(self, label: str) -> AccountKey:
        with self.lock:
            if "s:" + label not in self.keys:
                self.keys["s:" + label] = AccountKey(hkdf(self.seed, "ed25519:" + label, 32))
            return self.keys["s:" + label]

    def accounts(self, label: str) -> dict:
        return {"ethereum": eth_leg.address(self.key(label).public), "solana": self.solana(label).public.hex()}

    # --- swaps -------------------------------------------------------------------------------
    def opened(self, swap: str) -> dict:
        require(ID.fullmatch(swap) is not None, "bad swap id")
        path = self.root / "swaps" / f"{swap}.json"
        require(path.exists(), "this swap is not open in the vault")
        return json.loads(path.read_text())

    def open(self, swap: str, role: str, terms: dict) -> dict:
        """The user agreed to these terms: from now on, and for this swap only, its deposit may be signed."""
        require(ID.fullmatch(swap) is not None and role in ("alice", "bob"), "bad swap id or role")
        check_terms(terms)
        key = self.key("swap-" + swap)
        require(terms[role] == key.public.hex(), "these terms are not for this vault")
        used = {terms["long"], terms["short"]} & set(ACCOUNT_CHAINS)
        own = self.accounts("swap-" + swap)
        require(all(terms["accounts"][role][c] == own[c] for c in used), "these terms pay another account")
        path = self.root / "swaps" / f"{swap}.json"
        record = {"role": role, "terms": terms}
        if path.exists():
            require(json.loads(path.read_text()) == record, "this swap is already open with other terms")
            return self.socket(swap)
        write_json(path, record)
        self.keep_backup()
        self._listen(swap)
        return self.socket(swap)

    def socket(self, swap: str) -> dict:
        terms = self.opened(swap)["terms"]
        return {"socket": str(self.root / "swaps" / f"{swap}.sock"),
                "destinations": {leg: "" if terms[leg] in ACCOUNT_CHAINS else self.spk(terms[leg]).hex()
                                 for leg in ("long", "short")}}

    def spk(self, chain: str) -> bytes:
        return own_spk(chain, self.key("wallet-" + chain).public)

    def _listen(self, swap: str) -> None:
        record = self.opened(swap)
        terms, policy = record["terms"], {}
        for leg in ("long", "short"):
            chain = terms[leg]
            policy[chain] = {"maxFee": CHAINS[chain]["fees"][-1]} | (
                {"network": terms["contracts"][chain]["network"], "contract": terms["contracts"][chain]["address"],
                 "maxLock": terms[leg + "Amount"]} if chain in ACCOUNT_CHAINS else {"allowed": [self.spk(chain).hex()]})
        signer_service.check_policy(policy)
        key, solana = self.key("swap-" + swap), self.solana("swap-" + swap)
        own = scripts(terms)["long" if record["role"] == "alice" else "short"]

        def reply(request):
            if request.get("op") == "sign_account" and request.get("action") in ("lock", "lock-from") and request["lock"] != own.hex():
                return {"refused": "not the deposit of this swap"}
            return signer_service.answer(request, key, policy, solana)
        # The engine's own client expects the bare answer of signer_service, not the envelope of common.serve().
        threading.Thread(target=_signer_socket, args=(self.root / "swaps" / f"{swap}.sock", reply), daemon=True).start()

    # --- payments ----------------------------------------------------------------------------
    def _sign(self, chain: str, coins: list[dict], outputs: list, branch: int | None) -> tuple[str, bytes]:
        """Spend coins of the wallet address. The caller of this method decided where they go."""
        key, spk = self.key("wallet-" + chain), self.spk(chain)
        inputs = [{"txid": c["txid"], "vout": c["vout"], "sequence": 0xFFFFFFFE} for c in coins]
        code, numbers = legs.p2pkh_spk(key.public), range(len(coins))
        if chain in ("bitcoin", "litecoin"):
            stacks = [[key.sign(bip143_digest(2, inputs, i, code, coins[i]["value"], outputs, 0)), key.public]
                      for i in numbers]
            return taproot.txid(inputs, outputs, 0), serialize_witness_tx(2, inputs, outputs, stacks, 0)
        spent = [(c["value"], spk) for c in coins]
        if chain == "pearl":
            stacks = [[taproot.sign_with_key(key, taproot.digest(inputs, i, spent, outputs, 0))] for i in numbers]
            return taproot.txid(inputs, outputs, 0), serialize_witness_tx(2, inputs, outputs, stacks, 0)
        if chain == "zcash":
            sigs = [key.sign(legs.zip244_sighash(branch, inputs, i, spent, outputs, 0)) for i in numbers]
            return (legs.v5_txid(branch, inputs, outputs, 0), legs.serialize_v5(
                branch, inputs, [legs.push(s) + legs.push(key.public) for s in sigs], outputs, 0))
        if chain == "dogecoin":
            for c in coins:
                raw = bytes.fromhex(c["raw"])
                require(dsha(raw)[::-1].hex() == c["txid"] and legacy_output(raw, c["vout"]) == c["value"],
                        "dogecoin: the node lies about the value of a coin")
            sigs, version = [key.sign(legacy_sighash(1, inputs, i, code, outputs, 0)) for i in numbers], 1
        else:
            sigs, version = [key.sign(legs.forkid_digest(2, inputs, i, code, coins[i]["value"], outputs, 0))[:-1] + b"\x41"
                             for i in numbers], 2
        raw = serialize_legacy_tx(version, inputs, [legs.push(s) + legs.push(key.public) for s in sigs], outputs, 0)
        return dsha(raw)[::-1].hex(), raw

    def deposit(self, swap: str, coins: list[dict], branch: int | None = None) -> dict:
        from lab_nodes import Node  # pylint: disable=import-outside-toplevel
        record = self.opened(swap)
        terms, leg = record["terms"], "long" if record["role"] == "alice" else "short"
        chain, amount = terms[leg], terms[leg + "Amount"]
        require(chain in UTXO and 0 < len(coins) <= MAX_INPUTS, "not a coin chain, or too many coins")
        blank = object.__new__(Node)
        blank.chain, blank.cfg = chain, CHAINS[chain]
        outputs = [(amount, Node.lock_spk(blank, scripts(terms)[leg]))]
        fee = network_fee(chain, len(coins), 2)
        change = sum(c["value"] for c in coins) - amount - fee
        require(change >= 0, f"{chain}: not enough coins")
        if change >= DUST[chain]:
            outputs.append((change, self.spk(chain)))
        txid, raw = self._sign(chain, coins, outputs, branch)
        return {"txid": txid, "raw": raw.hex()}

    def _order(self, number) -> Path:
        require(isinstance(number, str) and ID.fullmatch(number) is not None, "bad order number")
        return self.root / "orders" / f"{number}.json"

    def order_of(self, number: str) -> dict | None:
        path = self._order(number)
        return json.loads(path.read_text()) if path.exists() else None

    def order(self, r: dict) -> dict:
        """One confirmation of the user, one payment. Written down before the answer leaves."""
        with self.forwarding:
            chain, known = r["chain"], self.order_of(r["order"])
            asked = {"network": r["network"], "chain": chain, "to": str(r["to"]).strip(), "amount": str(int(r["amount"])),
                     "maxFee": str(int(r["fee"]))}
            if known:
                require(all(known[k] == v for k, v in asked.items()), "this order number was used for another payment")
                return known
            require(asked["network"] == network_id(chain), "this order is for another network")
            done = self.send(r)
            require(int(done["fee"]) <= int(asked["maxFee"]), "the network fee has changed: check again")
            # Same account, same amount, same moment: that would be the very same transaction, paid once and shown twice.
            for path in (self.root / "orders").glob("*.json"):
                require(json.loads(path.read_text())["txid"] != done["txid"], "same payment signed a moment ago: wait a little")
            known = {**asked, **done, "order": r["order"], "at": int(time.time()), "nonce": r.get("nonce"),
                     "blockhash": r.get("blockhash"), "points": [f"{c['txid']}:{c['vout']}" for c in r.get("coins") or []]}
            write_json(self._order(r["order"]), known)
            self.keep_backup()
            return known

    def send(self, r: dict) -> dict:
        """The user sends their coins to an address they typed. This program reads the address by itself. `fee` in the
        answer is the most that this very payment can cost, not what the wallet said."""
        chain, value = r["chain"], int(r["amount"])
        to = destination.parse(chain, r["to"])
        require(value > 0, "nothing to send")
        if chain in ACCOUNT_CHAINS:
            require(to.hex() != self.accounts("wallet-main")[chain], "this is the address of this wallet")
            units = 300_000 if r.get("new") else 21_000
            return self._pay(chain, "wallet-main", to, value, nonce=r.get("nonce"), blockhash=r.get("blockhash"),
                             units=units) | {"fee": str(units * GAS_PRICE if chain == "ethereum" else sol_leg.BASE_FEE)}
        coins = r["coins"]
        require(chain in UTXO and 0 < len(coins) <= MAX_INPUTS, "not a coin chain, or too many coins")
        require(to != self.spk(chain), "this is the address of this wallet")
        change = sum(c["value"] for c in coins) - value - network_fee(chain, len(coins), 2)
        require(change >= 0, f"{chain}: not enough coins")
        require(value >= DUST[chain], f"{chain}: amount too small for the network")
        outputs = [(value, to)] + ([(change, self.spk(chain))] if change >= DUST[chain] else [])
        txid, raw = self._sign(chain, coins, outputs, r.get("branch"))
        return {"txid": txid, "raw": raw.hex(), "fee": str(sum(c["value"] for c in coins) - sum(v for v, _ in outputs))}

    # What a swap brings can go on to an address of the user, typed with the password before the swap starts.
    def _payout(self, swap: str) -> Path:
        require(ID.fullmatch(swap) is not None, "bad swap id")
        return self.root / "payouts" / f"{swap}.json"

    def payout_of(self, swap: str, back: bool = False) -> dict | None:
        """Where what the swap brings goes, or (back) where the deposit goes if it is refunded."""
        path = self._payout(swap)
        kept = json.loads(path.read_text()) if path.exists() else {}
        return kept.get("back") if back else {k: v for k, v in kept.items() if k != "back"} or None

    def _keep_payout(self, swap: str, order: dict, back: bool) -> None:
        kept = self.payout_of(swap, not back)
        first, second = (kept, order) if back else (order, kept)
        write_json(self._payout(swap), (first or {}) | ({"back": second} if second else {}))
        self.keep_backup()

    def payout(self, swap: str, chain: str, to: str | None, back: bool = False) -> dict:
        path = self._payout(swap)
        require(not (self.root / "swaps" / f"{swap}.json").exists(), "too late: this swap has started")
        if to is None:
            path.unlink(missing_ok=True)
            return {}
        own = self.accounts("wallet-main")[chain] if chain in ACCOUNT_CHAINS else self.spk(chain).hex()
        require(destination.parse(chain, to).hex() != own, "this is the address of this wallet")
        self._keep_payout(swap, {"chain": chain, "to": to.strip()}, back)
        return {}

    def forward(self, r: dict) -> dict:
        """Signed once, to that address only, and never for more than the swap brought, or gave back. Asked again: the same payment."""
        with self.forwarding:
            back = bool(r.get("back"))
            order, record = self.payout_of(r["id"], back), self.opened(r["id"])
            require(order is not None, "no address was given for this swap")
            if "raw" not in order:
                terms, leg = record["terms"], "short" if (record["role"] == "alice") != back else "long"
                require(terms[leg] == order["chain"] and 0 < int(r["amount"]) <= terms[leg + "Amount"], "more than this swap brought")
                order |= self.send({**r, "chain": order["chain"], "to": order["to"]})
                order |= {"amount": r["amount"], "points": [f"{c['txid']}:{c['vout']}" for c in r.get("coins", [])]}
                self._keep_payout(r["id"], order, back)
            return order

    def child(self, chain: str, coin: dict, fee: int) -> dict:
        require(chain in UTXO and 0 < fee <= CHAINS[chain]["fees"][-1] and coin["value"] > 2 * fee, "fee refused")
        txid, raw = self._sign(chain, [coin], [(coin["value"] - fee, self.spk(chain))], None)
        return {"txid": txid, "raw": raw.hex()}

    def transfer(self, chain: str, source: str, target: str, value: int, *, nonce=None, blockhash=None, units=21_000,
                 price=None) -> dict:
        """Between two accounts of this vault."""
        return self._pay(chain, source, bytes.fromhex(self.accounts(target)[chain]), value, nonce=nonce,
                         blockhash=blockhash, units=units, price=price)

    def _pay(self, chain, source, to, value, *, nonce, blockhash, units, price=None) -> dict:
        """price (Ethereum): paid in full for each unit, so that what is left can be known in advance."""
        require(value > 0 and (price is None or GWEI <= price <= GAS_PRICE), "nothing to send, or price refused")
        if chain == "ethereum":
            key = self.key(source)
            tx = [CHAIN_ID, nonce, price or GWEI, price or GAS_PRICE, units, to, value, b"", []]
            txid, raw = eth_leg.signed(tx, key.sign(eth_leg.digest(tx))[:-1], key.public)
            return {"txid": txid, "raw": raw.hex()}
        key = self.solana(source)
        text = sol_leg.message(key.public, [(sol_leg.SYSTEM, [(key.public, True), (to, True)],
                                             struct.pack("<IQ", 2, value))], bytes.fromhex(blockhash))
        sig = key.sign(text)
        return {"txid": sol_leg.b58(sig), "raw": (b"\1" + sig + text).hex()}

    def gas(self, swap: str, chain: str, outside: bool = False, **options) -> dict:
        """What one swap needs on its own account: the fees, and the deposit if this party sells that coin and does not pay it from
        another wallet."""
        record = self.opened(swap)
        terms = record["terms"]
        require(chain in ACCOUNT_CHAINS and chain in (terms["long"], terms["short"]), "chain not used by this swap")
        leg = "long" if record["role"] == "alice" else "short"
        value = GAS[chain] + (terms[leg + "Amount"] if terms[leg] == chain and not outside else 0)
        # The account of the swap is new. Under the Amsterdam rules, active on Sepolia before Mainnet, creating it costs
        # 207,391 units: with the usual 21,000 the payment fails. A limit, not a price: unused gas is not paid.
        options |= {"units": 300_000} if chain == "ethereum" else {}
        return self.transfer(chain, "wallet-main", "swap-" + swap, value, **options) | {"value": str(value)}

    def answer(self, r: dict):
        op = r["op"]
        if op == "wallet":
            return {"spk": {c: self.spk(c).hex() for c in UTXO}, "accounts": self.accounts("wallet-main")}
        if op == "swap-key":
            require(ID.fullmatch(r["id"]) is not None, "bad swap id")
            return {"public": self.key("swap-" + r["id"]).public.hex(), "accounts": self.accounts("swap-" + r["id"])}
        if op == "open":
            return self.open(r["id"], r["role"], r["terms"])
        if op == "opened":  # the wallet makes its own files again from this when they are lost or damaged
            return [{"id": p.stem, "at": int(p.stat().st_mtime), **json.loads(p.read_text())} for p in sorted((self.root / "swaps").glob("*.json"))]
        if op == "damaged":
            return self.damaged
        if op == "check-backup":
            return self.check_backup(r.get("file"))
        if op == "backup-file":  # closed: it says nothing without the code
            return {"name": f"gpubnb-echange-{self.name}.sauvegarde", "text": (self.root / BACKUP).read_text()}
        if op == "deposit":
            return self.deposit(r["id"], r["coins"], r.get("branch"))
        if op == "no-payout":
            return self.payout(r["id"], "", None)
        if op == "payout-of":
            order = self.payout_of(r["id"], bool(r.get("back")))
            return order and {k: order[k] for k in ("chain", "to")}
        if op == "forward":
            return self.forward(r)
        if op == "order-of":  # signed already, for the address the user typed: nothing new can come out of it
            return self.order_of(r["order"])
        if op == "orders":
            return [json.loads(p.read_text()) for p in sorted((self.root / "orders").glob("*.json"))]
        if op == "guard-proof":
            role = self.opened(r["id"])["role"]
            return self.key("swap-" + r["id"]).sign(proof_digest(f"{r['id']}-{role}", r["number"], r["package"]))[:-1].hex()
        if op == "child":
            return self.child(r["chain"], r["coin"], r["fee"])
        if op == "gas":
            return self.gas(r["id"], r["chain"], r.get("outside") is True, nonce=r.get("nonce"), blockhash=r.get("blockhash"))
        if op == "sweep":
            require(ID.fullmatch(r["id"]) is not None, "bad swap id")
            return self.transfer(r["chain"], "swap-" + r["id"], "wallet-main", int(r["value"]), nonce=r.get("nonce"),
                                 blockhash=r.get("blockhash"), price=r.get("price"))
        if op == "secret":  # the preimage of a swap started here: also recoverable from the seed
            require(ID.fullmatch(r["id"]) is not None, "bad swap id")
            return hkdf(self.seed, "preimage:" + r["id"], 32).hex()
        raise Fail("operation not allowed")


def close_backup(seed: bytes, kept: dict) -> dict:
    nonce = os.urandom(12)
    box = AESGCM(hkdf(seed, "backup-file", 32)).encrypt(nonce, json.dumps(kept).encode(), BACKUP_LABEL)
    return {"version": 1, "nonce": nonce.hex(), "box": box.hex()}


def open_backup(seed: bytes, text: str) -> dict:
    """Checked down to the last name before anything is written."""
    try:
        box = json.loads(text)
        require(box["version"] == 1, "backup file: unknown version")
        kept = json.loads(AESGCM(hkdf(seed, "backup-file", 32)).decrypt(bytes.fromhex(box["nonce"]), bytes.fromhex(box["box"]), BACKUP_LABEL))
        require(set(kept) == set(KINDS) and all(ID.fullmatch(n) and isinstance(r, dict) for k in KINDS for n, r in kept[k].items()),
                "backup file: unreadable")
        return kept
    except InvalidTag as error:
        raise Fail("backup file: made by another wallet, or damaged") from error
    except (AttributeError, KeyError, TypeError, ValueError) as error:
        raise Fail("backup file: unreadable") from error


def put_back(root: Path, kept: dict) -> None:
    for kind in KINDS:
        (root / kind).mkdir(mode=0o700, exist_ok=True)
        for name, record in kept[kind].items():
            write_json(root / kind / f"{name}.json", record)


def write_code(seed: bytes) -> str:
    text = seed.hex() + hashlib.sha256(seed).hexdigest()[:8]
    return " ".join(text[i:i + 6] for i in range(0, len(text), 6))


def read_code(words: str) -> bytes:
    text = "".join(words.split()).lower()
    require(re.fullmatch(r"[0-9a-f]{72}", text) is not None, "backup code: 72 characters 0-9 a-f expected")
    seed = bytes.fromhex(text[:64])
    require(hashlib.sha256(seed).hexdigest()[:8] == text[64:], "backup code: typing error")
    return seed


def _signer_socket(path: Path, reply) -> None:
    import socket  # pylint: disable=import-outside-toplevel
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        path.chmod(0o600)
        server.listen(8)
        while True:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(5)
                try:
                    if struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))[1] != os.getuid():
                        continue
                    try:
                        out = reply(json.loads(conn.makefile("rb").readline(signer_service.MAX_REQUEST)))
                    except (ValueError, KeyError, AttributeError, TypeError):
                        out = {"refused": "unreadable request"}
                    conn.sendall(json.dumps(out).encode() + b"\n")
                except OSError:
                    continue


def close_memory() -> None:
    """No core dump, and no other program of this user may read this process (ptrace, /proc/<pid>/mem)."""
    resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    require(ctypes.CDLL(None, use_errno=True).prctl(4, 0, 0, 0, 0) == 0, "PR_SET_DUMPABLE refused")


def main():
    os.umask(0o077)
    close_memory()
    root = Path(sys.argv[1])
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(root.stat().st_mode & 0o077 == 0, "the vault directory must be private")
    held = alone(root / "vault.lock")  # noqa: F841  before Locked(), which removes the keys that a dead vault left
    # A thread waits for the order to stop. An ordinary handler can miss it: a signal that lands just before the main
    # thread goes to sleep in accept() is only looked at after the next request, and the keys stay open until then.
    ends = {signal.SIGTERM, signal.SIGINT, signal.SIGHUP}
    signal.pthread_sigmask(signal.SIG_BLOCK, ends)
    locked = Locked(root)

    def leave():
        signal.sigwait(ends)
        try:
            forget_keys(root)
        finally:
            os._exit(0)  # pylint: disable=protected-access
    threading.Thread(target=leave, daemon=True).start()
    leave_with_parent()
    print("ready", flush=True)
    serve(root / "vault.sock", locked.answer)


if __name__ == "__main__":
    main()
