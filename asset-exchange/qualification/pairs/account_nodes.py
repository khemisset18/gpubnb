"""Ethereum and Solana observers with the interface of lab_nodes.Node, so that the swap engine stays the same.

What differs from a UTXO chain:
  * the lock is a contract call and `script` a description of it (account_terms.py);
  * ETHEREUM  time-locks are block numbers. A block below the chain's own `finalized` mark cannot come back; above
    it, a deposit never counts for more than one confirmation, however deep it is;
  * SOLANA    only the finalized state is read, and time-locks are unix times: `tip` is the clock of the cluster, in
    seconds. A signed transaction dies after 150 blocks: a deposit that never landed is signed again. The program
    accepts one deposit per swap, so signing again can never pay twice.
  * whoever claims or refunds pays the network fee from the same account: it needs a little ETH or SOL beforehand.
"""
from __future__ import annotations

import base64
import http.client
import json
import ssl
import struct
from pathlib import Path
from urllib.parse import urlsplit

import eth_leg
import sol_leg
from account_terms import parse

ALREADY = ("custom program error: 0x3", "custom program error: 0x4", "already been processed", "nonce too low")


def _errors():
    from lab_nodes import Fail, RpcError, Unreachable  # pylint: disable=import-outside-toplevel
    return Fail, RpcError, Unreachable


class JsonRpc:
    """JSON-RPC 2.0 on loopback, or on a public test server given by its https URL."""

    def __init__(self, spec: dict):
        self.url = urlsplit(spec["url"]) if "url" in spec else None
        self.port = spec.get("rpcPort")

    def __call__(self, method: str, *params, timeout=60, headers=None):
        _, RpcError, Unreachable = _errors()
        try:
            if self.url:
                c = http.client.HTTPSConnection(self.url.netloc, timeout=timeout, context=ssl.create_default_context())
            else:
                c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=timeout)
            c.request("POST", (self.url.path or "/") if self.url else "/",
                      json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}),
                      {"Content-Type": "application/json", "User-Agent": "exchange-lab"} | (headers or {}))
            reply = c.getresponse()
            body = reply.read()
            c.close()
        except (OSError, http.client.HTTPException) as error:
            raise Unreachable(f"{method}: node unreachable ({error})") from error
        if reply.status in (429, 502, 503, 504):
            raise Unreachable(f"{method}: server busy ({reply.status})")
        try:
            answer = json.loads(body)
        except ValueError:
            raise RpcError(f"{method}: {body[:200]!r}") from None
        if answer.get("error"):
            raise RpcError(f"{method}: {json.dumps(answer['error'])[:600]}")
        if "result" not in answer:
            raise RpcError(f"{method}: no result")
        return answer["result"]


class AccountNode:
    def __init__(self, spec: dict):
        from lab_nodes import CHAINS  # pylint: disable=import-outside-toplevel
        self.spec, self.chain, self.kind = spec, spec["chain"], spec["kind"]
        self.rpc, self.cfg = JsonRpc(spec), CHAINS[spec["chain"]]
        self.verified: set[bytes] = set()

    def lock_spk(self, script: bytes) -> bytes:
        return script

    def verify_contract(self, script: bytes) -> None:
        """Right network, and exactly the contract of this repository at that address."""
        lock = parse(script)
        key = (lock["network"] + lock["contract"]).encode()
        if key not in self.verified:
            self._verify(lock)
            self.verified.add(key)

    def _require(self, ok: bool, text: str) -> None:
        if not ok:
            raise _errors()[0](f"{self.chain}: {text}")


class EthNode(AccountNode):
    LOGS = 1400  # blocks in one question: free servers refuse more than 1500

    def block(self, tag) -> dict | None:
        return self.rpc("eth_getBlockByNumber", tag if isinstance(tag, str) else hex(tag), False)

    def height(self) -> int:
        return int(self.rpc("eth_blockNumber"), 16)

    def tip_time(self) -> int:
        """When the newest block that this server knows was made, in unix time."""
        return int(self.block("latest")["timestamp"], 16)

    def block_hash(self, height: int) -> str:
        block = self.block(height)
        self._require(block is not None, f"no block {height}")
        return block["hash"]

    def tx(self, txid: str) -> dict:
        found = self.rpc("eth_getTransactionByHash", txid)
        self._require(found is not None, f"unknown transaction {txid}")
        return found

    def _verify(self, lock: dict) -> None:
        self._require(int(self.rpc("eth_chainId"), 16) == int(lock["network"]), "node is on another network")
        code = bytes.fromhex(self.rpc("eth_getCode", "0x" + lock["contract"], "latest")[2:])
        self._require(eth_leg.runtime_matches(code), "the contract at this address is not the reviewed one")

    def scan(self, script: bytes, since: int) -> dict:
        _, RpcError, _ = _errors()
        lock = parse(script)
        for _ in range(5):  # several calls: start again if the chain moved under them
            head, final = self.block("latest"), self.block("finalized")
            tip = int(head["number"], 16)
            logs = []
            for first in range(min(since, tip), tip + 1, self.LOGS):
                logs += self.rpc("eth_getLogs", {
                    "fromBlock": hex(first), "toBlock": hex(min(tip, first + self.LOGS - 1)), "address": "0x" + lock["contract"],
                    "topics": [["0x" + x for x in (eth_leg.LOCKUP_EVENT, eth_leg.CLAIM_EVENT, eth_leg.REFUND_EVENT)],
                               "0x" + lock["hash"]]})
            called = {h: self.rpc("eth_getTransactionByHash", h) for h in {x["transactionHash"] for x in logs}}
            still = int(self.rpc("eth_call", {"to": "0x" + lock["contract"],
                                              "data": "0xeb84e7f2" + eth_leg.swap_id(lock).hex()}, hex(tip)), 16) \
                if logs else 0
            again = self.block(tip)
            if again and again["hash"] == head["hash"] and all(called.values()) \
                    and all(int(x["blockNumber"], 16) <= tip for x in logs):
                break
        else:
            raise RpcError("ethereum: the chain keeps moving, no consistent view")
        outputs, spends = eth_leg.read_events(script, logs, lambda h: (called[h]["to"], called[h]["input"]), bool(still))
        return {"tip": tip, "tipHash": head["hash"], "final": int(final["number"], 16) if final else 0,
                "outputs": outputs, "spends": spends}

    def _signed(self, script, action, signer, price, preimage=b"") -> tuple[str, bytes]:
        lock = parse(script)
        own = lock["claimer" if action == "claim" else "refunder"]
        # The next unmined nonce: a better-paid version replaces the pending one instead of queueing behind it.
        nonce = int(self.rpc("eth_getTransactionCount", "0x" + own, "latest"), 16)
        der = signer.sign_account(chain="ethereum", lock=script, action=action, nonce=nonce, price=price,
                                  preimage=preimage)
        return eth_leg.signed(eth_leg.fields(script, action, nonce, price, preimage), der, signer.public)

    def funding(self, script: bytes, amount: int, signer) -> tuple[str, bytes]:
        self._require(parse(script)["amount"] == amount, "amount differs from the lock")
        return self._signed(script, "lock", signer, self.cfg["fees"][0])

    def spend(self, script, _point, _value, _dest, signer, *, branch, preimage=b"", fee=None, **_) -> bytes:
        return self._signed(script, branch, signer, self.cfg["fees"][-1] if fee is None else fee, preimage)[1]

    def expired(self, _raw: bytes) -> bool:
        return False

    def send(self, raw: bytes) -> str:
        _, RpcError, _ = _errors()
        try:
            return self.rpc("eth_sendRawTransaction", "0x" + raw.hex())
        except RpcError as error:
            if any(x in str(error).lower() for x in ALREADY):
                raise RpcError(f"already done: {error}") from None
            raise

    def mempool(self) -> list[str]:
        pool = self.rpc("txpool_content")
        return [t["hash"] for part in pool.values() for account in part.values() for t in account.values()]


class SolNode(AccountNode):
    COMMITMENT = {"commitment": "finalized"}

    def _read(self, *accounts: bytes) -> list:
        reply = self.rpc("getMultipleAccounts", [sol_leg.b58(a) for a in accounts],
                         {"encoding": "base64", **self.COMMITMENT})
        return [a and (base64.b64decode(a["data"][0]), a["owner"]) for a in reply["value"]]

    @staticmethod
    def _time(clock) -> int:
        return struct.unpack("<QqQQq", clock[0])[4]

    def height(self) -> int:
        return self._time(self._read(sol_leg.CLOCK)[0])

    def tip_time(self) -> int:
        return self.height()

    def genesis(self) -> str:
        return self.rpc("getGenesisHash")

    def _verify(self, lock: dict) -> None:
        self._require(self.genesis() == lock["network"], "node is on another cluster")
        program, = self._read(bytes.fromhex(lock["contract"]))
        loader = sol_leg.b58(sol_leg.LOADER)
        self._require(program is not None and program[1] == loader and program[0][:4] == b"\2\0\0\0", "no such program")
        data, = self._read(program[0][4:36])
        code = sol_leg.PROGRAM_FILE.read_bytes()
        self._require(data is not None and data[1] == loader and data[0][:4] == b"\3\0\0\0", "no code for this program")
        # No authority, or the null address (what the test validator writes for "none"), which nobody can sign for.
        self._require(data[0][12] == 0 or data[0][13:45] == bytes(32),
                      f"somebody can still replace this program: {data[0][13:45].hex()}")
        self._require(data[0][45:45 + len(code)] == code and not any(data[0][45 + len(code):]),
                      "the program at this address is not the reviewed one")

    def scan(self, script: bytes, _since: int) -> dict:
        """One atomic read of the clock and of the swap account, in the finalized state only."""
        lock = parse(script)
        account = sol_leg.swap_account(lock)
        clock, found = self._read(sol_leg.CLOCK, account)
        outputs, spends, point = {}, {}, (account.hex(), 0)
        if found and found[1] == sol_leg.b58(bytes.fromhex(lock["contract"])):
            state = sol_leg.read_state(script, found[0])
            outputs[point] = {"value": lock["amount"], "height": state["lockedAt"]}
            if state["status"] != sol_leg.LOCKED:
                claimed = state["status"] == sol_leg.CLAIMED
                spends[point] = {"txid": f"{sol_leg.b58(account)} {'claimed' if claimed else 'refunded'}",
                                 "height": state["closedAt"], "pushes": [state["preimage"]] if claimed else []}
        # A finalized state has no rival: two observers can only differ by their delay (cfg["slack"]).
        return {"tip": self._time(clock), "tipHash": lock["network"], "outputs": outputs, "spends": spends}

    def _signed(self, script, action, signer, price, preimage=b"") -> tuple[str, bytes]:
        lock = parse(script)
        payer = bytes.fromhex(lock["claimer" if action == "claim" else "refunder"])
        blockhash = sol_leg.unb58(self.rpc("getLatestBlockhash", {"commitment": "confirmed"})["value"]["blockhash"])
        sig = signer.sign_account(chain="solana", lock=script, action=action, blockhash=blockhash.hex(), price=price,
                                  preimage=preimage)
        return sol_leg.b58(sig), b"\1" + sig + sol_leg.build(script, action, payer, blockhash, price, preimage)

    def funding(self, script: bytes, amount: int, signer) -> tuple[str, bytes]:
        self._require(parse(script)["amount"] == amount, "amount differs from the lock")
        return self._signed(script, "lock", signer, self.cfg["fees"][0])

    def spend(self, script, _point, _value, _dest, signer, *, branch, preimage=b"", fee=None, **_) -> bytes:
        return self._signed(script, branch, signer, self.cfg["fees"][-1] if fee is None else fee, preimage)[1]

    def expired(self, raw: bytes) -> bool:
        """The deposit can no longer land. A wrong yes is harmless: the program takes one deposit per swap."""
        at = 65 + 3  # one signature, then the header of the message
        count = raw[at]
        blockhash = raw[at + 1 + 32 * count:at + 33 + 32 * count]
        return not self.rpc("isBlockhashValid", sol_leg.b58(blockhash), {"commitment": "processed"})["value"]

    def send(self, raw: bytes) -> str:
        _, RpcError, _ = _errors()
        try:
            return self.rpc("sendTransaction", base64.b64encode(raw).decode(),
                            {"encoding": "base64", "preflightCommitment": "confirmed", "maxRetries": 5})
        except RpcError as error:
            if any(x in str(error).lower() for x in ALREADY):
                raise RpcError(f"already done: {error}") from None
            raise


CLASSES = {"ethereum": EthNode, "solana": SolNode}
