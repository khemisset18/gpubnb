"""The two public Pearl services in miniature for real_lab.py: the answers that pearl_node.py reads, from private nodes."""
import time

from lab_nodes import Node, Rpc, RpcError
from pearl_node import BYTES, address
from light_lab import SEEN

NODES, INDEXES = {}, {}  # url -> spec of the private node


def spk_of(text: str) -> bytes:
    from destination import segwit
    return segwit(text, "prl", (1,))


def shape(rpc, txid: str, height: int, tip: int, full: bool) -> dict:
    raw = rpc("getrawtransaction", txid, 1)
    tx = {"txid": txid, "blockHeight": height or -1, "confirmations": tip - height + 1 if height else 0,
          "vin": [{k: v[k] for k in ("txid", "vout") if v.get(k)} for v in raw["vin"]],
          "vout": [{"n": o["n"], "value": str(round(float(o["value"]) * 10**8)), "hex": o["scriptPubKey"]["hex"]} for o in raw["vout"]]}
    return tx | ({"hex": raw["hex"]} if full else {})


def ask(self, path: str, body: str | None = None):
    from real_lab import Index
    url, full = self.spec["url"], self.spec["url"] == BYTES
    spec = NODES[url]
    rpc, index = Rpc(spec["rpcPort"], spec["cookie"]), INDEXES.setdefault(url, Index(Node(spec)))
    tip, parts = rpc("getblockcount"), path.split("?")[0].strip("/").split("/")[1:]
    if body is not None:
        return {"result": rpc("sendrawtransaction", body)}
    if parts == ["v2"]:
        name = rpc("getblockhash", tip)
        seen = SEEN.setdefault(name, int(time.time()))
        return {"blockbook": {"bestHeight": tip, "inSync": True, "lastBlockTime": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(seen))},
                "backend": {"blocks": tip, "bestBlockHash": name}}
    kind, what = parts[1], parts[-1]
    if kind == "block-index" and full:
        return {"blockHash": rpc("getblockhash", int(what))}
    if kind == "block":
        return {"time": SEEN.setdefault(what, int(time.time()))} if full else {"hash": rpc("getblockhash", int(what))}
    if kind == "estimatefee":
        return {"result": "0.00010079"}
    if kind == "tx":
        try:
            found = rpc("getrawtransaction", what, 1)
        except RpcError:
            raise RpcError("Transaction not found") from None
        deep = found.get("confirmations") or 0
        return shape(rpc, what, tip - deep + 1 if deep else 0, tip, full)
    spk = spk_of(what)
    assert address(spk) == what
    txs = [shape(rpc, h["tx_hash"], max(0, h["height"]), tip, full) for h in index.of(index.key(spk.hex()))]
    if kind == "address":
        return {"totalPages": 1, "txs": len(txs), "transactions": txs}
    spent = {(v.get("txid"), v.get("vout", 0)) for t in txs for v in t["vin"]}
    return [{"txid": t["txid"], "vout": o["n"], "value": o["value"], "confirmations": t["confirmations"]}
            for t in txs for o in t["vout"] if o["hex"] == spk.hex() and (t["txid"], o["n"]) not in spent]
