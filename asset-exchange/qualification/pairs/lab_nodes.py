"""Disposable Regtest nodes for the exchange qualification (loopback only, no real funds).

Every chain is driven through the same small interface, with two observers per chain running
different releases (or different implementations) whenever possible:

  bitcoin       Bitcoin Core            P2WSH / BIP143
  litecoin      Litecoin Core           P2WSH / BIP143 (no MWEB output)
  dogecoin      Dogecoin Core           P2SH / legacy sighash
  zcash         Zebra, zcashd           P2SH / V5 ZIP 244, transparent only
  bitcoin-cash  Bitcoin Cash Node       P2SH / FORKID
  pearl         pearld                  P2TR script paths / BIP 341, Simnet (private, simplified certificates)

require_isolation() refuses to start anything outside a network namespace that only has loopback.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import json
import os
import signal
import socket
import subprocess
import sys
import time
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "litecoin")]

import legs  # noqa: E402
from account_nodes import CLASSES  # noqa: E402
import taproot  # noqa: E402
from doge_leg import legacy_sighash, serialize_legacy_tx  # noqa: E402
from native_regtest import EphemeralKey, Fail, require  # noqa: E402
from segwit_v0 import bip143_digest, p2wsh_script_pubkey, serialize_witness_tx  # noqa: E402

COIN = 100_000_000
RBF = 0xFFFFFFFD
MWEB_HEIGHT = 432  # Litecoin Regtest

# fees: ladder, in atomic units, for one 250-330 byte spend. bump: how a stuck spend is sped up.
# minConf: confirmations of the other side's lock before acting on it. finalConf: of a spend before the swap is over.
# margin: blocks that must remain before Bob's refund when Alice reveals the secret, ten minutes at least. Counted in
# blocks alone, "3" was 30 minutes on Bitcoin and 75 seconds on Zcash. Our proposal, to be judged by the auditor:
#   bitcoin 20 min; litecoin 10 min, own miners (scrypt); dogecoin 6 min of merge-mined work; zcash 5 min of short
#   blocks; bitcoin-cash 3 blocks, because most SHA-256 miners work elsewhere; pearl 13 min, young and small network.
# Ethereum and Solana: their own finality decides (`final` in account_nodes.py), these numbers only add to it.
CHAINS = {
    "bitcoin": dict(seconds=600, minConf=2, finalConf=3, margin=3, sighash="bip143", bump="rbf", fees=[300, 20_000, 200_000], amount=COIN),
    "litecoin": dict(seconds=150, minConf=4, finalConf=6, margin=4, sighash="bip143", bump="cpfp", fees=[3_000, 20_000, 200_000], amount=4 * COIN),
    "dogecoin": dict(seconds=60, minConf=6, finalConf=10, margin=10, sighash="legacy", bump="rbf", fees=[1_000_000, COIN, 5 * COIN], amount=1000 * COIN),
    # ZIP 317: two logical actions = 10 000 zat. Block templates weight a transaction by its fee over
    # the conventional fee, capped at 4: above 40 000 zat nothing is gained. No replacement by fee.
    # ZIP 218: 25 s between blocks since NU7, not 75 s. Assuming 75 s made a ZEC time-lock expire three times
    # sooner than planned.
    "zcash": dict(seconds=25, minConf=12, finalConf=24, margin=24, sighash="zip244", bump="none", fees=[40_000], amount=1_000_000),
    # First seen wins on Bitcoin Cash Node (no RBF): the first version must already pay enough.
    "bitcoin-cash": dict(seconds=600, minConf=3, finalConf=6, margin=3, sighash="forkid", bump="none", fees=[10_000], amount=COIN),
    # Relay floor: 1 grain per vbyte. Replacement by fee is accepted by pearld unless --rejectreplacement.
    "pearl": dict(seconds=194, minConf=4, finalConf=8, margin=4, sighash="bip341", bump="rbf", fees=[400, 20_000, 200_000], amount=COIN // 10),
    # Account chains (account_nodes.py). fees: highest price of one unit of gas, in wei. A missed slot makes blocks
    # rarer, never faster. margin: ten minutes to get the claim into a block.
    "ethereum": dict(seconds=12, sighash="eip1559", bump="rbf", fees=[2 * 10**9, 20 * 10**9, 200 * 10**9],
                     amount=10**18, margin=50),
    # Time-locks in seconds of the cluster's clock. LABORATORY ONLY: that clock cannot be moved, so one of its seconds
    # stands for 150 on the other chain (60 against Ethereum, whose many blocks take time to build). On a public network one second is one second (public_swap.py).
    # fees: price of one compute unit, in millionths of a lamport.
    "solana": dict(seconds=int(os.environ.get("LAB_SOLANA_SECONDS", "150")), sighash="ed25519", bump="rbf", fees=[1_000, 100_000, 2_000_000], amount=10**9,
                   margin=3, slack=3, bumpAfter=4),
}
BINARIES = {"bitcoind": "bitcoin", "litecoind": "litecoin", "dogecoind": "dogecoin", "bchn": "bitcoin-cash",
            "zebrad": "zcash", "zcashd": "zcash", "pearld": "pearl"}
ZCASHD_BRANCHES = ("5ba81b19", "76b809bb", "2bb40e60", "f5b9230b", "e9ff75a6",  # Overwinter .. Canopy at 1
                   "c2d6d0b4", "c8e71055", "4dec4df0", "5437f330")              # NU5 .. NU6.2 at 2
ZEBRA_DEFAULT = {"NU5": 1, "NU7": 2}  # a nodes.json entry may override it, e.g. {"NU5": 1, "NU8": 3}


class RpcError(Fail):
    """The node answered and refused."""


class Unreachable(Fail):
    """The node did not answer."""


def require_isolation() -> None:
    links = json.loads(subprocess.check_output(["ip", "-j", "link", "show"], timeout=5))
    require([x["ifname"] for x in links] == ["lo"], "refusing to run outside a loopback-only network namespace")


last_port = 20_000 + os.getpid() * 37 % 50


def free_port() -> int:
    """Below the range the system hands to outgoing connections, or one of them could take it before the node does."""
    global last_port
    while True:
        last_port = last_port + 50 if last_port < 32_000 else 20_000  # a Solana validator takes the next 40
        with socket.socket() as probe:
            try:
                probe.bind(("127.0.0.1", last_port))
                return last_port
            except OSError:
                continue


def sha256_file(path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def atomic(value) -> int:
    return int(Decimal(str(value)) * COIN)


class Rpc:
    """JSON-RPC over loopback with cookie authentication; usable from any process."""

    def __init__(self, port: int, cookie: str):
        self.port, self.cookie = port, cookie

    def __call__(self, method, *params, timeout=180):
        try:
            credential = base64.b64encode(Path(self.cookie).read_bytes().strip()).decode()
            c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
            c.request("POST", "/", json.dumps({"jsonrpc": "1.0", "id": 1, "method": method, "params": params}),
                      {"Authorization": "Basic " + credential, "Content-Type": "application/json"})
            body = c.getresponse().read()
            c.close()
        except (OSError, http.client.HTTPException) as error:
            raise Unreachable(f"{method}: node unreachable ({error})") from error
        try:
            reply = json.loads(body, parse_float=Decimal)
        except json.JSONDecodeError:
            raise RpcError(f"{method}: {body[:200]!r}") from None
        if reply.get("error"):
            raise RpcError(f"{method}: {reply['error'].get('message')}")
        return reply["result"]


def pushes(vin: dict) -> list[bytes]:
    out = [bytes.fromhex(x) for x in vin.get("txinwitness", []) if x]
    raw = bytes.fromhex((vin.get("scriptSig") or {}).get("hex") or "")
    i = 0
    while i < len(raw):
        op = raw[i]
        i += 1
        if op == 0x4C and i < len(raw):
            n, i = raw[i], i + 1
        elif op == 0x4D and i + 1 < len(raw):
            n, i = raw[i] | raw[i + 1] << 8, i + 2
        elif 1 <= op <= 75:
            n = op
        else:
            continue
        out.append(raw[i:i + n])
        i += n
    return out


class Node:
    """One observer of one chain. `spec` is JSON-serialisable so that another process can attach."""

    def __init__(self, spec: dict):
        self.spec, self.chain, self.kind = spec, spec["chain"], spec["kind"]
        self.rpc = Rpc(spec["rpcPort"], spec["cookie"])
        self.cfg = CHAINS[self.chain]
        self.blocks: dict[str, list] = {}
        self.txs: dict[str, dict] = {}

    # --- views -------------------------------------------------------------------------------
    def height(self) -> int:
        return self.rpc("getblockcount")

    def block_hash(self, height: int) -> str:
        return self.rpc("getblockhash", height)

    def mempool(self) -> list[str]:
        return self.rpc("getrawmempool")

    def tx(self, txid: str) -> dict:
        return self.rpc("getrawtransaction", txid, 1)

    def known(self, txid: str) -> bool:
        """This node has the transaction, in a block or waiting."""
        try:
            self.tx(txid)
            return True
        except RpcError as error:
            if any(x in str(error).lower() for x in ("no such", "no information", "not found")):
                return False
            raise

    def block_txs(self, block_hash: str) -> list[dict]:
        if block_hash not in self.blocks:
            if self.kind in ("dogecoind", "zebrad", "pearld"):  # no decoded transactions in getblock
                ids = self.rpc("getblock", block_hash, 1)["tx"]
                self.blocks[block_hash] = [self.tx(t) for t in ids]
            else:
                self.blocks[block_hash] = self.rpc("getblock", block_hash, 2)["tx"]
        return self.blocks[block_hash]

    def scan(self, spk: bytes, since: int) -> dict:
        """Outputs paying spk and their spends, in blocks >= since and in the mempool."""
        outputs, spends, tip = {}, {}, self.height()
        want = spk.hex()
        pages = [(h, self.block_txs(self.block_hash(h))) for h in range(since, tip + 1)]
        pool = []
        for txid in self.mempool():
            try:
                if txid not in self.txs:
                    self.txs[txid] = self.tx(txid)
                pool.append(self.txs[txid])
            except RpcError:  # it left the mempool between the two calls
                continue
        pages.append((None, pool))
        for height, txs in pages:
            for tx in txs:
                for n, out in enumerate(tx["vout"]):
                    if out["scriptPubKey"]["hex"] == want:
                        outputs.setdefault((tx["txid"], n), {"value": atomic(out["value"]), "height": height})
        for height, txs in pages:  # second pass: mempool order is arbitrary
            for tx in txs:
                for vin in tx["vin"]:
                    point = (vin.get("txid"), vin.get("vout"))
                    if point in outputs:
                        spends.setdefault(point, {"txid": tx["txid"], "height": height, "pushes": pushes(vin)})
        return {"tip": tip, "tipHash": self.block_hash(tip), "outputs": outputs, "spends": spends}

    def next_branch(self) -> int:
        return int(self.rpc("getblockchaininfo")["consensus"]["nextblock"], 16)

    # --- building ----------------------------------------------------------------------------
    def lock_spk(self, script: bytes) -> bytes:
        if self.chain == "pearl":
            return taproot.lock_spk(script)
        return p2wsh_script_pubkey(script) if self.cfg["sighash"] == "bip143" else legs.p2sh_spk(script)

    def spend(self, script, point, value, dest, signer, *, branch, preimage=b"", locktime=0, fee=None,
              consensus_branch=None) -> bytes:
        fee = self.cfg["fees"][-1] if fee is None else fee
        kind = self.cfg["sighash"]
        sequence = RBF if self.cfg["bump"] == "rbf" else 0xFFFFFFFE
        inputs = [{"txid": point[0], "vout": point[1], "sequence": sequence}]
        outputs = [(value - fee, dest)]
        extra = {"consensusBranch": consensus_branch or self.next_branch()} if kind == "zip244" else {}
        sig = signer.sign_spend(chain=self.chain, sighash=kind, script=script, amount=value, inputs=inputs,
                                outputs=outputs, locktime=locktime, branch=branch, **extra)
        if kind == "bip143":
            stack = [sig, preimage, b"\x01", script] if branch == "claim" else [sig, b"", script]
            return serialize_witness_tx(2, inputs, outputs, [stack], locktime)
        if kind == "bip341":
            return serialize_witness_tx(2, inputs, outputs, [taproot.witness(script, branch, sig, preimage)], locktime)
        script_sig = legs.htlc_script_sig(sig, script, branch, preimage)
        if kind == "legacy":
            return serialize_legacy_tx(1, inputs, [script_sig], outputs, locktime)
        if kind == "forkid":
            return serialize_legacy_tx(2, inputs, [script_sig], outputs, locktime)
        return legs.serialize_v5(extra["consensusBranch"], inputs, [script_sig], outputs, locktime)

    def send(self, raw: bytes) -> str:
        return self.rpc("sendrawtransaction", raw.hex())

    def new_spk(self) -> bytes:
        if self.chain == "zcash":  # no wallet in Zebra: pay the laboratory miner key
            return legs.p2pkh_spk(bytes.fromhex(self.spec["minerPublic"]))
        if self.chain == "pearl":  # idem: key-path output of the laboratory miner key
            return b"\x51\x20" + bytes.fromhex(self.spec["minerPublic"])[1:]
        return bytes.fromhex(self.rpc("validateaddress", self.rpc("getnewaddress"))["scriptPubKey"])

    def funding(self, script: bytes, amount: int) -> tuple[str, bytes]:
        """Signed funding transaction, NOT broadcast: the caller journals it first."""
        if "minerKey" in self.spec:
            return self.coinbase_spend([(amount, self.lock_spk(script))])
        decoded = self.rpc("decodescript", script.hex())
        if self.cfg["sighash"] == "bip143":
            decoded = decoded["segwit"]
            require(decoded["hex"] == self.lock_spk(script).hex(), "P2WSH mismatch")
            address = decoded.get("address") or decoded["addresses"][0]
        else:
            address = decoded["p2sh"]
        raw = self.rpc("createrawtransaction", [], {address: str(Decimal(amount) / COIN)})
        raw = self.rpc("fundrawtransaction", raw, {"lockUnspents": True})["hex"]
        signed = self.rpc("signrawtransaction" if self.kind == "dogecoind" else "signrawtransactionwithwallet", raw)
        require(signed["complete"], f"{self.chain}: funding not signed")
        return self.rpc("decoderawtransaction", signed["hex"])["txid"], bytes.fromhex(signed["hex"])

    def coinbase_spend(self, outputs, fee: int | None = None) -> tuple[str, bytes]:
        """Zcash and Pearl: pay `outputs` from the next unused mature coinbase of the laboratory miner key."""
        key = FileKey(Path(self.spec["minerKey"]))
        miner, pearl = self.new_spk(), self.chain == "pearl"
        used = Path(self.spec["minerKey"] + ".used")
        start = int(used.read_text()) if used.exists() else 1
        for height in range(start, self.height() - 99):
            txid = self.rpc("getblock", self.block_hash(height), 1)["tx"][0]
            for n, out in enumerate(self.tx(txid)["vout"]):
                if out["scriptPubKey"]["hex"] != miner.hex() or self.rpc("gettxout", txid, n, True) is None:
                    continue
                value = atomic(out["value"])
                size = sum(9 + len(s) for _, s in outputs) + 34
                cost = fee or (20 * (size + 150) if pearl else 4 * 5_000 * max(2, -(-size // 34)))
                change = value - cost - sum(v for v, _ in outputs)
                require(change > 0, f"{self.chain}: coinbase too small for this payment")
                used.write_text(str(height + 1))
                inputs = [{"txid": txid, "vout": n, "sequence": 0xFFFFFFFE}]
                outs = [*outputs, (change, miner)]
                if pearl:
                    sig = taproot.sign_with_key(key, taproot.digest(inputs, 0, [(value, miner)], outs, 0))
                    return taproot.txid(inputs, outs, 0), serialize_witness_tx(2, inputs, outs, [[sig]], 0)
                branch = self.next_branch()
                sig = key.sign(legs.zip244_sighash(branch, inputs, 0, [(value, miner)], outs, 0))
                return (legs.v5_txid(branch, inputs, outs, 0),
                        legs.serialize_v5(branch, inputs, [legs.push(sig) + legs.push(key.public)], outs, 0))
        raise Fail(f"{self.chain}: no mature coinbase left")

    def cpfp(self, parent: str, fee: int) -> str:
        """Child spending output 0 of the parent (an address of this wallet), paying for both."""
        value = Decimal(str(self.tx(parent)["vout"][0]["value"])) - Decimal(fee) / COIN
        raw = self.rpc("createrawtransaction", [{"txid": parent, "vout": 0}],
                       {self.rpc("getnewaddress"): str(value)})
        signed = self.rpc("signrawtransactionwithwallet", raw)
        require(signed["complete"], f"{self.chain}: CPFP child not signed")
        return self.rpc("sendrawtransaction", signed["hex"])

    def mine(self, n: int = 1) -> list[str]:
        if self.kind not in ("zebrad", "zcashd", "pearld"):
            before = MWEB_HEIGHT - 1 - self.height() if self.kind == "litecoind" else -1
            if 0 <= before < n:
                # MWEB activates: Litecoin Core can only build that block with a first peg-in.
                out = self.rpc("generatetoaddress", before, self.rpc("getnewaddress")) if before else []
                self.rpc("sendtoaddress", self.rpc("getnewaddress", "", "mweb"), "1")
                return out + self.rpc("generatetoaddress", n - before, self.rpc("getnewaddress"))
            return self.rpc("generatetoaddress", n, self.rpc("getnewaddress"))
        out = []
        while len(out) < n:
            out += self.rpc("generate", min(n - len(out), 50))
        return out


def open_node(spec: dict):
    """The right observer for a chain, from its JSON description."""
    return CLASSES.get(spec["chain"], Node)(spec)


class FileKey(EphemeralKey):
    """Re-opens a Regtest key created earlier by EphemeralKey (it survives a process crash)."""

    def __init__(self, path: Path):  # pylint: disable=super-init-not-called
        self.path = Path(path)
        der = self._ssl("pkey", "-in", str(path), "-pubout", "-outform", "DER")
        point = der[-64:]
        require(der[-65] == 4, "uncompressed secp256k1 point expected")
        self.public = bytes([2 | (point[-1] & 1)]) + point[:32]


class DirectSigner:
    """In-process key for single-chain scenarios; the swap engine uses signer_service instead."""

    def __init__(self, key):
        self.key, self.public = key, key.public

    def sign_spend(self, *, sighash, script, amount, inputs, outputs, locktime, consensusBranch=None, **_):
        if sighash == "bip143":
            return self.key.sign(bip143_digest(2, inputs, 0, script, amount, outputs, locktime))
        if sighash == "bip341":
            return taproot.sign_with_key(self.key, taproot.digest(
                inputs, 0, [(amount, taproot.lock_spk(script))], outputs, locktime, taproot.leaves(script)[_["branch"]]))
        if sighash == "legacy":
            return self.key.sign(legacy_sighash(1, inputs, 0, script, outputs, locktime))
        if sighash == "forkid":
            return self.key.sign(legs.forkid_digest(2, inputs, 0, script, amount, outputs, locktime))[:-1] + b"\x41"
        return self.key.sign(legs.zip244_sighash(consensusBranch, inputs, 0, [(amount, legs.p2sh_spk(script))],
                                                 outputs, locktime))


class Daemon(Node):
    """A node process owned by the laboratory."""

    def __init__(self, kind: str, binary: str, root: Path, *, extra=(), miner_key: EphemeralKey | None = None,
                 activations: dict | None = None):
        self.binary, self.extra, self.dir = str(binary), list(extra), root
        root.mkdir(mode=0o700, parents=True)
        self.p2p, self.activations, self.process = free_port(), activations or ZEBRA_DEFAULT, None
        cookie = root / ".cookie" if kind in ("zebrad", "pearld") else root / "regtest" / ".cookie"
        spec = {"chain": BINARIES[kind], "kind": kind, "rpcPort": free_port(), "cookie": str(cookie)}
        if miner_key:
            spec |= {"minerKey": str(miner_key.path), "minerPublic": miner_key.public.hex()}
        version = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30).stdout
        spec["version"], spec["sha256"] = version.splitlines()[0].strip(), sha256_file(binary)
        super().__init__(spec)

    def _miner_address(self) -> str:
        raw = bytes.fromhex("1d25") + legs.hash160(bytes.fromhex(self.spec["minerPublic"]))  # "tm" prefix
        raw += hashlib.sha256(hashlib.sha256(raw).digest()).digest()[:4]
        n, text = int.from_bytes(raw, "big"), ""
        while n:
            n, r = divmod(n, 58)
            text = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz"[r] + text
        return text

    def _command(self) -> list[str]:
        if self.kind == "zebrad":
            heights = "\n".join(f'"{k}" = {v}' for k, v in self.activations.items())
            (self.dir / "zebrad.toml").write_text(f"""
[network]
network = "Regtest"
listen_addr = "127.0.0.1:{self.p2p}"
initial_mainnet_peers = []
initial_testnet_peers = []
cache_dir = false
[network.testnet_parameters.activation_heights]
{heights}
[state]
ephemeral = false
cache_dir = {json.dumps(str(self.dir / 'state'))}
[rpc]
listen_addr = "127.0.0.1:{self.spec['rpcPort']}"
cookie_dir = {json.dumps(str(self.dir))}
enable_cookie_auth = true
[mining]
miner_address = "{self._miner_address()}"
""")
            return [self.binary, "-c", str(self.dir / "zebrad.toml"), "start"]
        if self.kind == "pearld":
            if not (self.dir / ".cookie").exists():
                secret = os.urandom(32).hex()
                (self.dir / ".cookie").write_text("lab:" + secret)
                (self.dir / "node.conf").write_text(f"rpcuser=lab\nrpcpass={secret}\n")
            miner = taproot.address(self.new_spk(), "rprl")
            # --connect to a port nobody listens on: no other peer is ever tried
            return [self.binary, "--simnet", f"--configfile={self.dir / 'node.conf'}", f"--datadir={self.dir / 'data'}",
                    f"--logdir={self.dir / 'logs'}", f"--rpclisten=127.0.0.1:{self.spec['rpcPort']}", "--notls",
                    "--nolisten", "--noonion", "--nodnsseed", f"--connect=127.0.0.1:{self.p2p}", "--txindex",
                    f"--miningaddr={miner}", "--rejectnonstd", "--rpcmaxclients=50", *self.extra]
        cmd = [self.binary, "-regtest", "-server", f"-datadir={self.dir}", "-txindex=1", "-dnsseed=0",
               "-listen=1", f"-port={self.p2p}", f"-bind=127.0.0.1:{self.p2p}", "-listenonion=0",
               f"-rpcport={self.spec['rpcPort']}", "-rpcbind=127.0.0.1", "-rpcallowip=127.0.0.1", *self.extra]
        if self.kind in ("bitcoind", "litecoind", "bchn"):
            cmd.append("-fallbackfee=0.0001")
        if self.kind == "zcashd":
            (self.dir / "zcash.conf").touch()
            cmd += ["-i-am-aware-zcashd-will-be-replaced-by-zebrad-and-zallet-in-2025", "-showmetrics=0",
                    f"-mineraddress={self._miner_address()}", "-minetolocalwallet=0"]
            cmd += [f"-nuparams={b}:{1 if i < 5 else 2}" for i, b in enumerate(ZCASHD_BRANCHES)]
        return cmd

    def start(self, timeout=90) -> "Daemon":
        with open(self.dir / "console.log", "ab") as log:
            self.process = subprocess.Popen(self._command(), stdout=log, stderr=log, cwd=self.dir,
                                            env={"HOME": str(self.dir), "PATH": "/usr/bin:/bin", "LC_ALL": "C",
                                                 "RAYON_NUM_THREADS": "2"})
        deadline = time.monotonic() + timeout
        while True:
            try:
                self.rpc("getblockcount", timeout=5)
                break
            except Fail as error:
                if self.process.poll() is not None or time.monotonic() > deadline:
                    self.process.kill()
                    raise Fail(f"{self.kind} did not start: {error}\n"
                               + (self.dir / "console.log").read_text(errors="replace")[-1500:]) from None
                time.sleep(0.1)
        if self.kind in ("bitcoind", "litecoind", "bchn"):
            if "lab" not in self.rpc("listwallets"):
                try:
                    self.rpc("loadwallet", "lab")
                except RpcError:
                    self.rpc("createwallet", "lab")
            for other in self.rpc("listwallets"):
                if other != "lab":
                    self.rpc("unloadwallet", other)
        require(self.rpc("getblockchaininfo")["chain"] in ("regtest", "test", "simnet"), f"{self.kind}: Regtest required")
        return self

    def kill9(self) -> None:
        self.process.send_signal(signal.SIGKILL)
        self.process.wait()

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=40)
            except subprocess.TimeoutExpired:
                self.kill9()

    def connect(self, other: "Daemon") -> None:
        self.rpc("addnode", f"127.0.0.1:{other.p2p}", "onetry")


class Pair:
    """The observers of one chain kept in step, whatever their software: two shared by both parties, or four
    when each party runs its own (the first two belong to Alice, the last two to Bob)."""

    def __init__(self, *nodes: Daemon):
        self.first, self.second, self.nodes = nodes[0], nodes[1], list(nodes)
        self.p2p = not {"zebrad", "pearld"} & {n.kind for n in nodes}
        self.frozen: set[Daemon] = set()  # cut off from the others by a scenario

    def of(self, party: str) -> list[Daemon]:
        return self.nodes[:2] if party == "alice" else self.nodes[-2:]

    def up(self) -> list[Daemon]:
        return [n for n in self.nodes if n not in self.frozen and n.process.poll() is None]

    def link(self) -> None:
        if self.p2p and self.first in self.up():
            for n in self.up():
                if n is not self.first:
                    n.connect(self.first)

    def gossip(self) -> None:
        """Relay unconfirmed transactions now: Core waits several seconds, here a block takes no time."""
        nodes = self.up()
        pools = {n: set(n.mempool()) for n in nodes}
        for a in nodes:
            for txid in [t for t in a.mempool() if any(t not in pools[b] for b in nodes)]:
                for b in nodes:
                    if txid not in pools[b]:
                        try:
                            b.rpc("sendrawtransaction", a.rpc("getrawtransaction", txid, 0))
                            pools[b].add(txid)
                        except RpcError:
                            pass  # the caller checks what it needs; relay policy may differ

    def sync(self, timeout=60) -> None:
        """Bring all to the best tip. Zebra and Pearl get blocks through submitblock, not gossip."""
        nodes = self.up()
        if not self.p2p:
            a = max(nodes, key=lambda n: n.height())
            for b in nodes:
                fork = b.height()
                while a.block_hash(fork) != b.block_hash(fork):
                    fork -= 1
                for h in range(fork + 1, a.height() + 1):
                    reply = b.rpc("submitblock", a.rpc("getblock", a.block_hash(h), 0))
                    require(reply in (None, "duplicate", "inconclusive"),
                            f"{b.kind} refused a block of {a.kind}: {reply}")
            self.gossip()
        began = linked = time.monotonic()
        while len({n.rpc("getbestblockhash") for n in nodes}) > 1:
            now = time.monotonic()
            require(now < began + timeout, f"{self.first.chain}: observers did not converge: "
                                           f"{[(n.kind, n.height()) for n in nodes]}")
            if now > linked + 5:  # a suspended computer drops every connection, and nobody else reconnects them
                self.link()
                linked = now
            time.sleep(0.05)

    def mine(self, n=1, sync=True) -> list[str]:
        out = self.first.mine(n)
        if sync:
            self.sync()
        return out

    def stop(self) -> None:
        for n in self.nodes:
            n.stop()
