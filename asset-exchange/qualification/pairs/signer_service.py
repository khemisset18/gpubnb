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
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

from external_signer import sign  # noqa: E402
from lab_nodes import CHAINS, EphemeralKey, Fail, FileKey, Unreachable, require  # noqa: E402

MAX_REQUEST = 64 * 1024


def check_policy(policy: dict) -> dict:
    require(isinstance(policy, dict) and policy, "empty signer policy")
    for chain, rule in policy.items():
        require(chain in CHAINS and set(rule) == {"allowed", "maxFee"}, f"invalid signer policy for {chain}")
        require(isinstance(rule["maxFee"], int) and rule["maxFee"] > 0 and rule["allowed"], f"invalid rule: {chain}")
        for spk in rule["allowed"]:
            bytes.fromhex(spk)
    return policy


def init(directory: Path, policy: dict) -> bytes:
    directory.mkdir(mode=0o700)
    key = EphemeralKey(directory, "key")
    path = directory / "policy.json"
    path.write_text(json.dumps(check_policy(policy)))
    path.chmod(0o400)
    return key.public


def answer(request: dict, key, policy: dict) -> dict:
    if request.get("op") == "pubkey":
        return {"pubkey": key.public.hex()}
    if request.get("op") != "sign":
        return {"refused": f"operation not allowed: {request.get('op')}"}
    rule = policy.get(request.get("chain"))
    if rule is None:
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
                    reply = answer(json.loads(raw), key, policy)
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
        for name in ("key.pem", "policy.json", "socket"):
            (self.directory / name).unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    if len(sys.argv) == 4 and sys.argv[1] == "init":
        print(init(Path(sys.argv[2]), json.loads(Path(sys.argv[3]).read_text())).hex())
    elif len(sys.argv) == 3 and sys.argv[1] == "serve":
        serve(Path(sys.argv[2]))
    else:
        sys.exit(__doc__)
