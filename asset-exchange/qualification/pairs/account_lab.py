"""Private Ethereum and Solana networks for the qualification (loopback only, coins without value).

Ethereum: geth builds every block, reth (another implementation) checks it. The laboratory plays the part of the
consensus client through the Engine API, so it decides when blocks come, what is final, and can replace blocks.
Solana: the official test validator, alone, with two relays in front of it as observers. The relays can be cut,
frozen or made to lose transactions; they do NOT give two independent views of the chain.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import signal
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from lab_nodes import EphemeralKey, Fail, RpcError, free_port, require, sha256_file  # sets the path of the others
import eth_leg
import sol_leg
from account_nodes import EthNode, JsonRpc, SolNode
from signer_service import SolanaKey

FINAL_DEPTH = 64  # two epochs: what Ethereum needs at best to finalize a block
CHAIN_ID = 1337
MINER = "0x" + "11" * 20
GWEI = 10**9


def b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


class Process:
    """Start, stop and kill -9 of one owned program."""
    process = None

    def launch(self, command: list[str], directory: Path) -> None:
        with open(directory / "console.log", "ab") as log:
            self.process = subprocess.Popen(command, stdout=log, stderr=log, cwd=directory, env={
                "HOME": str(directory), "PATH": "/usr/bin:/bin", "LC_ALL": "C", "RAYON_NUM_THREADS": "2",
                "RUST_LOG": "error"})

    def wait_ready(self, probe, name: str, directory: Path, timeout=90) -> None:
        deadline = time.monotonic() + timeout
        while True:
            try:
                probe()
                return
            except Fail as error:
                if self.process.poll() is not None or time.monotonic() > deadline:
                    self.process.kill()
                    raise Fail(f"{name} did not start: {error}\n"
                               + (directory / "console.log").read_text(errors="replace")[-1500:]) from None
                time.sleep(0.1)

    def kill9(self) -> None:
        self.process.send_signal(signal.SIGKILL)
        self.process.wait()

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            try:
                self.process.wait(timeout=20)
            except subprocess.TimeoutExpired:
                self.kill9()


# --- Ethereum ----------------------------------------------------------------------------------

class EthDaemon(Process, EthNode):
    def __init__(self, kind: str, binary: str, root: Path, genesis: Path):
        root.mkdir(mode=0o700, parents=True)
        self.binary, self.dir, self.genesis_file = str(binary), root, genesis
        self.auth, self.secret = free_port(), os.urandom(32)
        (root / "jwt").write_text(self.secret.hex())
        version = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30).stdout
        super().__init__({"chain": "ethereum", "kind": kind, "rpcPort": free_port(),
                          "version": " ".join(version.split())[:60], "sha256": sha256_file(binary)})
        self.engine_rpc = JsonRpc({"rpcPort": self.auth})
        self.prepare()

    def prepare(self) -> None:
        if self.kind == "geth":
            done = subprocess.run([self.binary, "init", f"--datadir={self.dir / 'data'}", str(self.genesis_file)],
                                  capture_output=True, text=True, timeout=60)
            require(done.returncode == 0, f"geth init: {done.stderr[-500:]}")

    def rebuild(self) -> None:
        """kill -9 may leave a block without the state it produced: start from an empty disk again."""
        self.kill9()
        shutil.rmtree(self.dir / "data")
        self.prepare()
        self.start()

    def engine(self, method: str, *params):
        head = b64url(b'{"alg":"HS256","typ":"JWT"}') + "." + b64url(json.dumps({"iat": int(time.time())}).encode())
        token = head + "." + b64url(hmac.new(self.secret, head.encode(), hashlib.sha256).digest())
        return self.engine_rpc(method, *params, headers={"Authorization": "Bearer " + token})

    def start(self) -> "EthDaemon":
        port, data = str(self.spec["rpcPort"]), str(self.dir / "data")
        if self.kind == "geth":
            command = [self.binary, f"--datadir={data}", "--http", "--http.addr=127.0.0.1", f"--http.port={port}",
                       "--http.api=eth,net,web3,txpool,debug", "--authrpc.addr=127.0.0.1", f"--authrpc.port={self.auth}",
                       f"--authrpc.jwtsecret={self.dir / 'jwt'}", "--nodiscover", "--maxpeers=0", "--port=0",
                       "--ipcdisable", "--syncmode=full", "--gcmode=archive", "--txpool.nolocals", "--cache=64",
                       "--nat=none", f"--networkid={CHAIN_ID}", "--miner.gasprice=1"]
        else:
            command = [self.binary, "node", f"--chain={self.genesis_file}", f"--datadir={data}", "--http",
                       "--http.addr=127.0.0.1", f"--http.port={port}", "--http.api=eth,net,web3,txpool,debug",
                       "--authrpc.addr=127.0.0.1", f"--authrpc.port={self.auth}",
                       f"--authrpc.jwtsecret={self.dir / 'jwt'}", "--disable-discovery", "--max-outbound-peers=0",
                       "--max-inbound-peers=0", "--port=0", "--ipcdisable", "--nat=none", "--log.file.max-files=0",
                       "--txpool.disable-transactions-backup", "--txpool.minimum-priority-fee=0", "--color=never"]
        self.launch(command, self.dir)
        self.wait_ready(self.height, self.kind, self.dir)
        self.wait_ready(lambda: self.engine("engine_exchangeCapabilities", []), self.kind, self.dir)
        return self


class EthPair:
    """geth and reth kept in step. Same interface as lab_nodes.Pair."""
    p2p = False

    def __init__(self, config: list, root: Path):
        self.faucet = EphemeralKey(root, "faucet-ethereum")
        self.faucet_address = eth_leg.address(self.faucet.public)
        genesis = root / "ethereum-genesis.json"
        geth = next(path for kind, path in config if kind == "geth")
        spec = json.loads(subprocess.run([geth, "--dev", "dumpgenesis"], capture_output=True, text=True, check=True,
                                         timeout=60, env={"HOME": str(root), "PATH": "/usr/bin:/bin"}).stdout)
        # Rules of Osaka: the development genesis of geth also turns on forks that Mainnet does not have.
        keep = ("cancun", "prague", "osaka")
        spec["config"] = {k: v for k, v in spec["config"].items()
                          if not k.endswith("Time") or k in ("shanghaiTime", *(x + "Time" for x in keep))}
        spec["config"]["blobSchedule"] = {
            k: spec["config"]["blobSchedule"].get(k, spec["config"]["blobSchedule"]["prague"]) for k in keep}
        spec["config"]["chainId"] = CHAIN_ID
        spec["alloc"]["0x" + self.faucet_address] = {"balance": hex(10**30)}
        spec |= {"timestamp": hex(int(time.time()) - 10 * 86400), "gasLimit": hex(60_000_000),
                 "baseFeePerGas": hex(GWEI), "extraData": "0x"}
        genesis.write_text(json.dumps(spec))
        self.nodes = [EthDaemon(kind, path, root / f"ethereum{i}", genesis) for i, (kind, path) in enumerate(config)]
        self.first, self.second, self.frozen, self.nonce = self.nodes[0], self.nodes[1], set(), 0
        self.load = 0  # paid transactions burning 15 M gas put in every block: 2 keep the base fee, 4 raise it
        self.burner = None
        try:
            for node in self.nodes:
                node.start()
            block = self.first.block(0)
            require(self.second.block(0)["hash"] == block["hash"], "geth and reth disagree on the first block")
            self.chain = [{"hash": block["hash"], "time": int(block["timestamp"], 16), "payload": None}]
            self.contract = self.deploy()
        except BaseException:
            self.stop()
            raise
        self.network = str(CHAIN_ID)

    def of(self, _party: str) -> list[EthDaemon]:
        return self.nodes

    def up(self) -> list[EthDaemon]:
        return [n for n in self.nodes if n not in self.frozen and n.process.poll() is None]

    def link(self) -> None:
        pass  # no gossip between them: blocks and transactions are handed over by the laboratory

    # --- consensus client --------------------------------------------------------------------
    def _state(self, height: int) -> dict:
        return {"headBlockHash": self.chain[height]["hash"],
                "safeBlockHash": self.chain[max(0, height - FINAL_DEPTH // 2)]["hash"],
                "finalizedBlockHash": self.chain[max(0, height - FINAL_DEPTH)]["hash"]}

    def _offer(self, node: EthDaemon, height: int) -> dict:
        payload = self.chain[height]["payload"]
        return node.engine("engine_newPayloadV4", payload["executionPayload"], [], "0x" + "00" * 32,
                           payload["executionRequests"])

    def _give(self, node: EthDaemon, height: int) -> None:
        reply = self._offer(node, height)
        require(reply["status"] == "VALID", f"{node.kind} refused block {height}: {reply}")

    def _head(self, node: EthDaemon, height: int | None = None) -> None:
        reply = node.engine("engine_forkchoiceUpdatedV3", self._state(len(self.chain) - 1 if height is None else height),
                            None)
        require(reply["payloadStatus"]["status"] == "VALID", f"{node.kind} refused the head: {reply}")

    def sync(self) -> None:
        for node in self.up():
            tip = len(self.chain) - 1
            height = min(node.height(), tip)
            while height and node.block_hash(height) != self.chain[height]["hash"]:
                height -= 1
            if height < tip and self._offer(node, height + 1)["status"] == "SYNCING":
                node.rebuild()
                height = 0
            for h in range(height + 1, tip + 1):  # after kill -9 a node forgets its last blocks, or all of them
                self._give(node, h)
                if h % 64 == 0:  # geth takes at most 128 blocks above its head
                    self._head(node, h)
            if tip:
                self._head(node)
        self.gossip()

    def gossip(self) -> None:
        nodes = self.up()
        pools = {n: set(n.mempool()) for n in nodes}
        for a in nodes:
            for txid in pools[a]:
                for b in nodes:
                    if txid not in pools[b]:
                        try:
                            b.rpc("eth_sendRawTransaction", a.rpc("eth_getRawTransactionByHash", txid))
                        except RpcError:
                            pass

    def mine(self, n=1, sync=True, full=None) -> list[str]:
        """n blocks of 12 seconds. A pending transaction always gets into the first one."""
        del sync
        self.gossip()
        out = []
        for i in range(n):
            for _ in range(self.load):
                self._pay(bytes.fromhex(self.burner), 0, gas=15_000_000, price=60 * GWEI, tip=40 * GWEI)
            busy = bool(self.load) or i == 0 and any(self.first.mempool()) if full is None else full
            out.append(self._block(busy))
        return out

    def base_fee(self) -> int:
        return int(self.first.block("latest")["baseFeePerGas"], 16)

    def raise_base_fee(self, above: int) -> None:
        """Real congestion: full blocks until the base fee passes `above`, then blocks that keep it there."""
        if not self.burner:
            txid = self._pay(b"", 0, bytes.fromhex("635b6000566000526004601cf3"), 200_000)  # code: JUMPDEST 0 JUMP
            self.mine(1)
            self.burner = self.receipt(txid)["contractAddress"][2:]
        self.load = 4
        while self.base_fee() <= above:
            self.mine(1)
        self.load = 2

    def _block(self, busy: bool) -> str:
        now = self.chain[-1]["time"] + 12
        wait = 0.25  # geth first prepares an empty block, then a better one
        while True:
            reply = self.first.engine("engine_forkchoiceUpdatedV3", self._state(len(self.chain) - 1), {
                "timestamp": hex(now), "prevRandao": "0x" + os.urandom(32).hex(), "suggestedFeeRecipient": MINER,
                "withdrawals": [], "parentBeaconBlockRoot": "0x" + "00" * 32})
            require(reply.get("payloadId"), f"geth builds no block: {reply}")
            if busy:
                time.sleep(wait)
            payload = self.first.engine("engine_getPayloadV5", reply["payloadId"])
            if not self.load or int(payload["executionPayload"]["gasUsed"], 16) or wait > 8:
                break
            wait *= 2  # a busy computer: the block came out empty, and the base fee would fall instead of rising
        self.chain.append({"hash": payload["executionPayload"]["blockHash"], "time": now, "payload": payload})
        for node in self.up():
            self._give(node, len(self.chain) - 1)
            self._head(node)
        return self.chain[-1]["hash"]

    def reorg(self, txid: str) -> str:
        """Replace the block holding txid, and all that follow, by one other block without it."""
        height = int(self.first.rpc("eth_getTransactionReceipt", txid)["blockNumber"], 16)
        tip = len(self.chain) - 1
        require(height > tip - FINAL_DEPTH, "a finalized block cannot be replaced")
        gone = self.chain[height]["hash"]
        self.first.rpc("debug_setHead", hex(height - 1))
        del self.chain[height:]
        self.chain[-1]["time"] += 1  # another timestamp, hence another block
        # reth moves to the new branch by itself when it is told the new head
        self._block(False)
        require(self.second not in self.up() or self.second.block_hash(height) == self.chain[height]["hash"],
                "reth kept the old branch")
        require(self.first.block_hash(height) != gone, "the block was not replaced")
        return gone

    def restart_all(self) -> None:
        """kill -9 of both: same blocks, empty mempools."""
        for node in self.nodes:
            node.kill9()
        for node in self.nodes:
            node.start()
        self.sync()
        require(not any(n.mempool() for n in self.nodes), "a mempool was not lost")

    # --- faucet ------------------------------------------------------------------------------
    def _pay(self, to: bytes, value: int, data: bytes = b"", gas=21_000, price=300 * GWEI, tip=GWEI) -> str:
        tx = [CHAIN_ID, self.nonce, tip, price, gas, to, value, data, []]
        txid, raw = eth_leg.signed(tx, self.faucet.sign(eth_leg.digest(tx))[:-1], self.faucet.public)
        self.nonce += 1
        for node in self.up():
            node.rpc("eth_sendRawTransaction", "0x" + raw.hex())
        return txid

    def receipt(self, txid: str) -> dict:
        found = self.first.rpc("eth_getTransactionReceipt", txid)
        require(found is not None, f"{txid} is not mined")
        return found

    def call(self, data: bytes, value=0, gas=300_000) -> dict:
        """Contract call from the faucet, a stranger to every swap: mined, then its receipt."""
        txid = self._pay(bytes.fromhex(self.contract), value, data, gas)
        self.mine(1)
        return self.receipt(txid)

    def deploy(self) -> str:
        txid = self._pay(b"", 0, bytes.fromhex(eth_leg.artifact()["bytecode"]), 3_000_000)
        self.mine(1)
        done = self.receipt(txid)
        require(done["status"] == "0x1", "contract not deployed")
        return done["contractAddress"][2:].lower()

    def give(self, address: str, value: int) -> None:
        self._pay(bytes.fromhex(address), value)
        self.mine(1)

    def balance(self, address: str) -> int:
        return int(self.first.rpc("eth_getBalance", "0x" + address, "latest"), 16)

    def stop(self) -> None:
        for n in self.nodes:
            n.stop()
        self.faucet.destroy()


# --- Solana ------------------------------------------------------------------------------------

class Relay(SolNode):
    """One observer: a loopback HTTP relay to the validator, living in the laboratory process."""

    def __init__(self, upstream: int, version: str, digest: str):
        super().__init__({"chain": "solana", "kind": "solana-relay", "rpcPort": free_port(), "version": version,
                          "sha256": digest})
        self.upstream, self.server = upstream, None
        self.frozen: dict | None = None
        self.swallow = False  # accept transactions and lose them
        self.process = self   # lab code asks node.process.poll()

    def poll(self):
        return None if self.server else 1

    def start(self) -> "Relay":
        relay = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                raw = self.rfile.read(int(self.headers["Content-Length"]))
                try:
                    body = relay.forward(raw)
                except OSError:
                    self.send_response(502)
                    self.end_headers()
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *_):
                pass
        self.server = ThreadingHTTPServer(("127.0.0.1", self.spec["rpcPort"]), Handler)
        threading.Thread(target=self.server.serve_forever, args=(0.05,), daemon=True).start()
        return self

    def forward(self, raw: bytes) -> bytes:
        request = json.loads(raw)
        if self.swallow and request["method"] == "sendTransaction":
            return json.dumps({"jsonrpc": "2.0", "id": 1, "result": "lost"}).encode()
        key = json.dumps([request["method"], request["params"]])
        if self.frozen is not None and key in self.frozen:
            return self.frozen[key]
        import http.client  # pylint: disable=import-outside-toplevel
        c = http.client.HTTPConnection("127.0.0.1", self.upstream, timeout=30)
        try:
            c.request("POST", "/", raw, {"Content-Type": "application/json"})
            body = c.getresponse().read()
        except http.client.HTTPException as error:
            raise OSError(str(error)) from error
        finally:
            c.close()
        if self.frozen is not None:  # answers of this moment, for ever
            self.frozen[key] = body
        return body

    def capture(self, script: bytes) -> dict:
        """What this observer answers now about a swap, to be served again later as a view of the past."""
        self.frozen = {}
        try:
            self.scan(script, 0)
            return self.frozen
        finally:
            self.frozen = None

    def stop(self) -> None:
        if self.server:
            self.server.shutdown()
            self.server.server_close()
            self.server = None

    kill9 = stop


class Validator(Process):
    def __init__(self, binary: str, root: Path, mint: str, program: str):
        root.mkdir(mode=0o700, parents=True)
        self.dir, self.port = root, free_port()
        low = free_port()
        low = low if low < 60_000 else low - 6_000
        self.command = [str(binary), f"--ledger={root / 'ledger'}", f"--rpc-port={self.port}", "--bind-address=127.0.0.1",
                        f"--gossip-port={low}", f"--dynamic-port-range={low + 1}-{low + 40}",
                        f"--faucet-port={free_port()}", f"--mint={mint}", "--quiet",
                        "--limit-blockstore-size=20000", "--upgradeable-program", program, str(sol_leg.PROGRAM_FILE), "none"]
        self.rpc = JsonRpc({"rpcPort": self.port})

    def start(self) -> "Validator":
        self.launch(self.command, self.dir)

        def ready():
            require(self.rpc("getSlot", {"commitment": "finalized"}) > 0, "no finalized slot yet")
        self.wait_ready(ready, "solana-test-validator", self.dir)
        return self


class SolPair:
    p2p = False

    def __init__(self, config: list, root: Path):
        binary = config[0][1]
        self.faucet = SolanaKey(root / "faucet-solana.pem", create=True)
        program = SolanaKey(root / "program-solana.pem", create=True)  # only its address is used
        self.contract = program.public.hex()
        program.path.unlink()
        version = subprocess.run([binary, "--version"], capture_output=True, text=True, timeout=30).stdout.strip()
        self.validator = Validator(binary, root / "solana", sol_leg.b58(self.faucet.public),
                                   sol_leg.b58(program.public)).start()
        digest = sha256_file(binary)
        self.nodes = [Relay(self.validator.port, version, digest).start() for _ in range(2)]
        self.first, self.second = self.nodes
        self.frozen = _Frozen()
        self.network = self.first.genesis()

    def of(self, _party: str) -> list[Relay]:
        return self.nodes

    def link(self) -> None:
        pass

    def gossip(self) -> None:
        pass

    def sync(self) -> None:
        pass

    def restart_all(self) -> None:
        self.validator.kill9()
        self.validator.start()

    def now(self) -> int:
        return self._direct().height()

    def mine(self, n=1) -> int:
        """Nobody can push this clock: wait until its finalized value has advanced by n seconds."""
        return self.wait_until(self.now() + n)

    def _direct(self) -> SolNode:
        return SolNode({"chain": "solana", "kind": "validator", "rpcPort": self.validator.port})

    def wait_until(self, moment: int) -> int:
        node, deadline = self._direct(), time.monotonic() + 120 + 3 * max(0, moment - self._direct().height())
        while (now := node.height()) < moment:
            require(time.monotonic() < deadline, "the Solana clock is stuck")
            time.sleep(0.1)
        return now

    def submit(self, key: SolanaKey, instructions: list, *, preflight=True) -> str | None:
        """Send and wait for finality: None if it succeeded, else the error of the program."""
        node = self._direct()
        blockhash = sol_leg.unb58(node.rpc("getLatestBlockhash", {"commitment": "confirmed"})["value"]["blockhash"])
        body = sol_leg.message(key.public, instructions, blockhash)
        raw = b"\1" + key.sign(body) + body
        try:
            sig = node.rpc("sendTransaction", base64.b64encode(raw).decode(),
                           {"encoding": "base64", "preflightCommitment": "confirmed", "skipPreflight": not preflight})
        except RpcError as error:
            found = re.search(r"custom program error: 0x[0-9a-f]+", str(error))
            return found.group() if found else str(error)[:300]
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            status = node.rpc("getSignatureStatuses", [sig])["value"][0]
            if status and status["confirmationStatus"] == "finalized":
                return json.dumps(status["err"]) if status["err"] else None
            time.sleep(0.1)
        raise Fail("Solana transaction never finalized")

    def give(self, address: str, value: int) -> None:
        data = (2).to_bytes(4, "little") + value.to_bytes(8, "little")
        error = self.submit(self.faucet, [(sol_leg.SYSTEM, [(self.faucet.public, True), (bytes.fromhex(address), True)],
                                           data)])
        require(error is None, f"Solana faucet: {error}")

    def balance(self, address: str) -> int:
        return self._direct().rpc("getBalance", sol_leg.b58(bytes.fromhex(address)), {"commitment": "finalized"})["value"]

    def stop(self) -> None:
        for n in self.nodes:
            n.stop()
        self.validator.stop()
        self.faucet.path.unlink(missing_ok=True)


class _Frozen(set):
    """pair.frozen.add(node) also freezes what the relay answers."""

    def add(self, node) -> None:
        node.frozen = {}
        super().add(node)

    def clear(self) -> None:
        for node in self:
            node.frozen = None
        super().clear()


PAIRS = {"ethereum": EthPair, "solana": SolPair}
