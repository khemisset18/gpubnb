"""A lightwalletd in miniature for real_lab.py: the answers that zcash_node.py reads, made from a private node."""
import time

from lab_nodes import Node, Rpc
from lightwalletd import ALPHABET, field, fields

NODES, INDEXES = {}, {}
SEEN = {}  # blocks of a private Zebra are dated from its first one, years ago: the hour they were first seen instead


def script_of(address: str) -> bytes:
    n = 0
    for c in address:
        n = n * 58 + ALPHABET.index(c)
    raw = n.to_bytes(26, "big")
    return b"\xa9\x14" + raw[2:22] + b"\x87" if raw[:2] == b"\x1c\xbd" else b"\x76\xa9\x14" + raw[2:22] + b"\x88\xac"


def call(self, method: str, message: bytes = b"") -> list[bytes]:
    from real_lab import Index
    spec = NODES[self.spec["server"]]
    node = INDEXES.setdefault(self.spec["server"], Index(Node(spec)))
    rpc, r = Rpc(spec["rpcPort"], spec["cookie"]), fields(message)
    if method == "GetLightdInfo":
        return [field(4, "main") + field(6, rpc("getblockchaininfo")["consensus"]["nextblock"])]
    if method == "GetLatestBlock":
        return [field(1, rpc("getblockcount"))]
    if method == "GetBlock":
        name = rpc("getblockhash", r[1][0])
        return [field(2, r[1][0]) + field(3, bytes.fromhex(name)[::-1]) + field(5, SEEN.setdefault(name, int(time.time())))]
    if method == "GetTaddressTxids":
        span = fields(r[2][0])
        first, last = (fields(span[i][0])[1][0] for i in (1, 2))
        seen = node.of(node.key(script_of(r[1][0].decode()).hex()))
        return [field(1, bytes.fromhex(rpc("getrawtransaction", h["tx_hash"], 0))) + field(2, h["height"])
                for h in seen if first <= h["height"] <= last]
    if method == "GetTransaction":
        found = rpc("getrawtransaction", r[3][0][::-1].hex(), 1)
        height = found.get("height") or 0
        return [field(1, bytes.fromhex(found["hex"])) + field(2, max(0, height))]
    if method == "SendTransaction":
        return [field(2, rpc("sendrawtransaction", r[1][0].hex()))]
    if method == "GetAddressUtxos":
        spk = script_of(r[1][0].decode())
        txs = [(rpc("getrawtransaction", h["tx_hash"], 1), h["height"]) for h in node.of(node.key(spk.hex()))]
        spent = {(v.get("txid"), v.get("vout")) for tx, _ in txs for v in tx["vin"]}
        out = b""
        for tx, height in txs:
            for o in tx["vout"]:
                if o["scriptPubKey"]["hex"] == spk.hex() and (tx["txid"], o["n"]) not in spent and height:
                    out += field(1, field(1, bytes.fromhex(tx["txid"])[::-1]) + field(2, o["n"]) + field(3, spk)
                                 + field(4, round(float(o["value"]) * 10**8)) + field(5, height))
        return [out]
    raise ValueError(method)
