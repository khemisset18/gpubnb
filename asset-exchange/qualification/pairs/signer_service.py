#!/usr/bin/env python3
"""External signer interface, with a fake signer for tests (Regtest only).

Interface (what a hardware wallet, an air-gapped machine or this fake signer must offer):

    public                                   33-byte compressed public key
    sign_spend(chain, sighash, script, amount, inputs, outputs, locktime, branch[, consensusBranch])
                                             DER signature + hash type, or a refusal with a reason

The caller sends the whole spend, never a bare digest: the signer recomputes the digest and applies
external_signer.sign(), the policy already used by the pair harnesses. The private key never enters the
process that talks to the nodes, the order book or the API.

The fake signer is a separate process listening on a Unix socket. Its key and its policy live in its own
0700 directory. The policy (allowed destination and fee cap of each chain) is written once by the operator
before the first start; no socket request can change it. The socket only answers the same Unix user.
A killed signer restarts with the same key, like a hardware device that is unplugged and plugged back.

    signer_service.py init  <directory> <policy.json>    create the key and install the policy
    signer_service.py serve <directory>                  answer requests on <directory>/socket

This is NOT a hardware signer: the key is a file. It exists to prove that the engine needs no key.
"""
from __future__ import annotations

import json
import os
import socket
import struct
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

import eth_leg  # noqa: E402
import sol_leg  # noqa: E402
from account_terms import ACCOUNT_CHAINS, SIZES, parse  # noqa: E402
from external_signer import sign  # noqa: E402
from lab_nodes import CHAINS, EphemeralKey, Fail, FileKey, Unreachable, require  # noqa: E402

MAX_REQUEST = 64 * 1024


def check_policy(policy: dict) -> dict:
    require(isinstance(policy, dict) and policy, "empty signer policy")
    for chain, rule in policy.items():
        if chain in ACCOUNT_CHAINS:  # payments only go to and from the signer's own address, through one contract
            require(set(rule) == {"network", "contract", "maxLock", "maxFee"}, f"invalid signer policy for {chain}")
            require(all(isinstance(rule[k], int) and rule[k] > 0 for k in ("maxLock", "maxFee"))
                    and len(bytes.fromhex(rule["contract"])) == SIZES[chain], f"invalid rule: {chain}")
            continue
        require(chain in CHAINS and set(rule) == {"allowed", "maxFee"}, f"invalid signer policy for {chain}")
        require(isinstance(rule["maxFee"], int) and rule["maxFee"] > 0 and rule["allowed"], f"invalid rule: {chain}")
        for spk in rule["allowed"]:
            bytes.fromhex(spk)
    return policy


class SolanaKey:
    """Ed25519 key held by OpenSSL, next to the secp256k1 one."""

    def __init__(self, path: Path, create: bool = False):
        self.path = path
        if create:
            os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
            self._ssl("genpkey", "-algorithm", "ED25519", "-out", str(path))
        self.public = self._ssl("pkey", "-in", str(path), "-pubout", "-outform", "DER")[-32:]

    @staticmethod
    def _ssl(*args) -> bytes:
        done = subprocess.run(["openssl", *args], capture_output=True, timeout=20)
        require(done.returncode == 0, f"openssl {args[0]} failed")
        return done.stdout

    def sign(self, message: bytes) -> bytes:
        with tempfile.NamedTemporaryFile(dir=self.path.parent) as f:  # OpenSSL wants a file for Ed25519
            f.write(message)
            f.flush()
            sig = self._ssl("pkeyutl", "-sign", "-inkey", str(self.path), "-rawin", "-in", f.name)
        require(len(sig) == 64, "64-byte signature expected")
        return sig


def accounts(key, solana: SolanaKey | None) -> dict:
    return {"ethereum": eth_leg.address(key.public)} | ({"solana": solana.public.hex()} if solana else {})


def sign_account(request: dict, key, solana: SolanaKey | None, rule: dict) -> dict:
    """Rebuild the whole transaction from the terms and sign it, if it stays inside the policy."""
    chain, raw, action, price = request["chain"], bytes.fromhex(request["lock"]), request["action"], request["price"]
    lock, preimage = parse(raw), bytes.fromhex(request["preimage"])
    own = accounts(key, solana).get(chain)
    if lock["chain"] != chain or lock["network"] != rule["network"] or lock["contract"] != rule["contract"]:
        return {"refused": "network or contract not in the signer policy"}
    if action not in ("lock", "claim", "refund") and not (action == "lock-from" and chain == "solana"):
        return {"refused": "unknown action"}
    if own is None or lock["claimer" if action == "claim" else "refunder"] != own:
        return {"refused": f"this signer does not hold the {action} address"}
    if type(price) is not int or not 0 < price <= rule["maxFee"]:
        return {"refused": "fee outside the signer policy"}
    if action in ("lock", "lock-from") and lock["amount"] > rule["maxLock"]:
        return {"refused": "amount above the signer policy"}
    if chain == "ethereum":
        if type(request["nonce"]) is not int or request["nonce"] < 0:
            return {"refused": "invalid nonce"}
        return {"sig": key.sign(eth_leg.digest(eth_leg.fields(raw, action, request["nonce"], price, preimage)))[:-1].hex()}
    blockhash = bytes.fromhex(request["blockhash"])
    if len(blockhash) != 32:
        return {"refused": "invalid blockhash"}
    if action == "lock-from":  # the coins come from the wallet named here, which signs the same message
        return {"sig": solana.sign(sol_leg.paid_by_another(raw, bytes.fromhex(request["payer"]), blockhash, price)).hex()}
    return {"sig": solana.sign(sol_leg.build(raw, action, solana.public, blockhash, price, preimage)).hex()}


def init(directory: Path, policy: dict) -> bytes:
    directory.mkdir(mode=0o700)
    key = EphemeralKey(directory, "key")
    if "solana" in policy:
        SolanaKey(directory / "ed25519.pem", create=True)
    path = directory / "policy.json"
    path.write_text(json.dumps(check_policy(policy)))
    path.chmod(0o400)
    return key.public


def answer(request: dict, key, policy: dict, solana: SolanaKey | None = None) -> dict:
    if request.get("op") == "pubkey":
        return {"pubkey": key.public.hex(), "accounts": accounts(key, solana)}
    if request.get("op") == "sign_account":
        if request.get("chain") not in ACCOUNT_CHAINS or request["chain"] not in policy:
            return {"refused": "chain not in the signer policy"}
        try:
            return sign_account(request, key, solana, policy[request["chain"]])
        except (KeyError, TypeError, ValueError) as error:
            return {"refused": f"malformed request: {type(error).__name__}: {error}"}
    if request.get("op") != "sign":
        return {"refused": f"operation not allowed: {request.get('op')}"}
    rule = policy.get(request.get("chain"))
    if rule is None or request["chain"] in ACCOUNT_CHAINS:
        return {"refused": "chain not in the signer policy"}
    if request.get("sighash") != CHAINS[request["chain"]]["sighash"]:
        return {"refused": "digest type does not belong to this chain"}
    try:
        return sign(request, key, set(rule["allowed"]), rule["maxFee"])
    except (KeyError, TypeError, ValueError) as error:
        return {"refused": f"malformed request: {type(error).__name__}"}


def serve(directory: Path) -> None:
    require(directory.stat().st_mode & 0o077 == 0, "signer directory must be private")
    key, policy = FileKey(directory / "key.pem"), check_policy(json.loads((directory / "policy.json").read_text()))
    solana = SolanaKey(directory / "ed25519.pem") if "solana" in policy else None
    path = directory / "socket"
    path.unlink(missing_ok=True)
    with socket.socket(socket.AF_UNIX) as server:
        server.bind(str(path))
        path.chmod(0o600)
        server.listen(8)
        while True:
            conn, _ = server.accept()
            with conn:
                conn.settimeout(5)
                _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                if uid != os.getuid():
                    continue
                try:
                    raw = conn.makefile("rb").readline(MAX_REQUEST)
                    reply = answer(json.loads(raw), key, policy, solana)
                except (ValueError, AttributeError, OSError):
                    reply = {"refused": "unreadable request"}
                try:
                    conn.sendall(json.dumps(reply).encode() + b"\n")
                except OSError:
                    continue


class SignerClient:
    """What the swap engine holds: a socket path and a public key."""

    def __init__(self, socket_path, public: bytes | None = None):
        self.path = str(socket_path)
        self.public = public or bytes.fromhex(self.ask({"op": "pubkey"})["pubkey"])

    def ask(self, request: dict) -> dict:
        try:
            with socket.socket(socket.AF_UNIX) as s:
                s.settimeout(20)
                s.connect(self.path)
                s.sendall(json.dumps(request).encode() + b"\n")
                return json.loads(s.makefile("rb").readline())
        except (OSError, ValueError) as error:
            raise Unreachable(f"external signer unavailable: {error}") from error

    def accounts(self) -> dict:
        return self.ask({"op": "pubkey"})["accounts"]

    def sign_account(self, **request) -> bytes:
        """DER signature (Ethereum) or 64-byte Ed25519 signature (Solana) of one contract call."""
        request |= {"lock": request["lock"].hex(), "preimage": request["preimage"].hex()}
        reply = self.ask({"op": "sign_account", **request})
        if "sig" not in reply:
            raise Fail(f"external signer refused: {reply.get('refused')}")
        return bytes.fromhex(reply["sig"])

    def sign_spend(self, **request) -> bytes:
        request["script"] = request["script"].hex()
        request["outputs"] = [[v, s.hex()] for v, s in request["outputs"]]
        reply = self.ask({"op": "sign", **request})
        if "sig" not in reply:
            raise Fail(f"external signer refused: {reply.get('refused')}")
        return bytes.fromhex(reply["sig"])


class SignerProcess:
    """Laboratory control of a fake signer: start, kill -9, restart."""

    def __init__(self, directory: Path, policy: dict):
        self.directory, self.process = directory, None
        self.public = init(directory, policy)

    def start(self) -> "SignerProcess":
        (self.directory / "socket").unlink(missing_ok=True)
        self.process = subprocess.Popen([sys.executable, "-I", "-B", str(Path(__file__).resolve()), "serve",
                                         str(self.directory)], stdin=subprocess.DEVNULL)
        for _ in range(1500):  # a loaded computer may need seconds to start Python
            try:
                require(self.client().ask({"op": "pubkey"})["pubkey"] == self.public.hex(), "signer key changed")
                return self
            except Unreachable:
                require(self.process.poll() is None, "fake signer did not start")
                time.sleep(0.02)
        raise Fail("fake signer did not answer")

    def client(self) -> SignerClient:
        return SignerClient(self.directory / "socket", self.public)

    def kill9(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.kill()
            self.process.wait()

    def destroy(self) -> None:
        self.kill9()
        for name in ("key.pem", "ed25519.pem", "policy.json", "socket"):
            (self.directory / name).unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 4 and sys.argv[1] == "init":
        print(init(Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_text())).hex())
    elif len(sys.argv) == 3 and sys.argv[1] == "serve":
        serve(Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
