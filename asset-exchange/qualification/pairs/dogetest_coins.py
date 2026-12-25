#!/usr/bin/env python3
"""Test coins of the PUBLIC Dogecoin testnet when no faucet answers: mine blocks on this computer.

    dogetest_coins.py <directory with key.pem> <number of blocks> [processes]

Its difficulty is about 0.0004: a few minutes of processor per block, 10 000 coins without any value, spendable 240
blocks later (two to three hours). The chain is read through a public server, which must report the test genesis block;
blocks are sent to ordinary testnet peers. Nothing here can work on the main network: magic, genesis and address differ.
"""
from __future__ import annotations

import hashlib
import json
import multiprocessing as mp
import os
import random
import socket
import struct
import sys
import time
import urllib.request
from pathlib import Path

SERVER = "https://dogecoin-testnet.drpc.org"
GENESIS = "bb0a78264637406b6360aad926284d544d7049f45189db5664f3c4d07350559e"
MAGIC, PORT, SEEDS = bytes.fromhex("fcc1b7dc"), 44556, ("testseed.jrn.me.uk",)
POW_LIMIT, SPACING, REWARD = (1 << 236) - 1, 60, 10_000 * 10**8


def rpc(method, *params):
    body = json.dumps({"jsonrpc": "1.0", "id": 1, "method": method, "params": params}).encode()
    request = urllib.request.Request(SERVER, body, {"Content-Type": "application/json", "User-Agent": "rpc-client"})
    answer = json.load(urllib.request.urlopen(request, timeout=12))
    if answer.get("error"):
        raise RuntimeError(f"{method}: {answer['error']}")
    return answer["result"]


def dsha(raw: bytes) -> bytes:
    return hashlib.sha256(hashlib.sha256(raw).digest()).digest()


def target_of(bits: int) -> int:
    return (bits & 0x7FFFFF) << 8 * ((bits >> 24) - 3)


def bits_of(target: int) -> int:
    size = (target.bit_length() + 7) // 8
    head = target >> 8 * (size - 3) if size > 3 else target << 8 * (3 - size)
    return ((size + 1) << 24 | head >> 8) if head & 0x800000 else (size << 24 | head)


def next_bits(last: dict, before: dict, now: int) -> int:
    """DigiShield, as in Dogecoin Core's CalculateDogecoinNextWorkRequired, and the testnet rule for late blocks."""
    if now > last["time"] + 2 * SPACING:
        return bits_of(POW_LIMIT)
    off = last["time"] - before["time"] - SPACING
    span = SPACING + (abs(off) // 8) * (1 if off > 0 else -1)
    span = min(max(span, SPACING - SPACING // 4), SPACING + SPACING // 2)
    return bits_of(min(target_of(int(last["bits"], 16)) * span // SPACING, POW_LIMIT))


def coinbase(height: int, spk: bytes) -> bytes:
    number = height.to_bytes((height.bit_length() + 8) // 8, "little")
    script = bytes([len(number)]) + number + b"\x04" + os.urandom(4)
    return (struct.pack("<I", 1) + b"\1" + bytes(32) + b"\xff" * 4 + bytes([len(script)]) + script + b"\xff" * 4
            + b"\1" + struct.pack("<Q", REWARD) + bytes([len(spk)]) + spk + bytes(4))


def work(jobs, found) -> None:
    os.nice(19)
    job = jobs.get()
    while True:
        header, target, tag = job
        base = header[:76]
        nonce = random.getrandbits(32)
        while jobs.empty():
            for _ in range(200):
                raw = base + struct.pack("<I", nonce)
                if int.from_bytes(hashlib.scrypt(raw, salt=raw, n=1024, r=1, p=1, dklen=32), "little") <= target:
                    found.put((tag, raw))
                nonce = nonce + 1 & 0xFFFFFFFF
        job = jobs.get()


def message(command: bytes, payload: bytes) -> bytes:
    return MAGIC + command.ljust(12, b"\0") + struct.pack("<I", len(payload)) + dsha(payload)[:4] + payload


def peers() -> list[str]:
    out = {a[4][0] for s in SEEDS for a in socket.getaddrinfo(s, PORT, socket.AF_INET, socket.SOCK_STREAM)}
    return sorted(out)


def push(host: str, block: bytes) -> str:
    """Handshake, block, then a ping: the answer proves the peer has processed the block."""
    with socket.create_connection((host, PORT), timeout=6) as s:
        s.settimeout(8)
        address = struct.pack("<Q", 0) + bytes(10) + b"\xff\xff" + bytes(4) + struct.pack(">H", PORT)
        s.sendall(message(b"version", struct.pack("<iQq", 70015, 0, int(time.time())) + address * 2 + os.urandom(8)
                          + b"\x05/lab/" + struct.pack("<i", 0) + b"\0"))
        stream, sent, notes = s.makefile("rb"), False, []
        while True:
            head = stream.read(24)
            if len(head) < 24 or head[:4] != MAGIC:
                return "closed " + " ".join(notes)
            command, body = head[4:16].rstrip(b"\0"), stream.read(struct.unpack("<I", head[16:20])[0])
            if command == b"ping":
                s.sendall(message(b"pong", body))
            elif command == b"verack" and not sent:
                sent = True
                s.sendall(message(b"verack", b"") + (message(b"block", block) if block else b"")
                          + message(b"ping", b"gpulabok"))
            elif command == b"reject":
                notes.append("reject " + repr(body[:60]))
            elif command == b"pong" and body == b"gpulabok":
                return "ok " + " ".join(notes)


def main() -> None:
    from lab_nodes import FileKey
    root, wanted, cores = Path(sys.argv[1]), int(sys.argv[2]), int(sys.argv[3]) if len(sys.argv) > 3 else 3
    if rpc("getblockhash", 0) != GENESIS:
        raise SystemExit("not the Dogecoin testnet: refused")
    key = FileKey(root / "key.pem")
    spk = b"\x76\xa9\x14" + hashlib.new("ripemd160", hashlib.sha256(key.public).digest()).digest() + b"\x88\xac"
    hosts = peers()
    print("peers", {h: _try(h, b"") for h in hosts}, flush=True)
    found, queues = mp.Queue(), [mp.Queue() for _ in range(cores)]
    for q in queues:
        mp.Process(target=work, args=(q, found), daemon=True).start()
    tip, jobs, coins = None, {}, 0
    while coins < wanted:
        try:
            best = rpc("getbestblockhash")
            if best != tip:
                last = rpc("getblockheader", best)
                before = rpc("getblockheader", last["previousblockhash"])
                now = max(int(time.time()), last["mediantime"] + 1)
                tx, bits = coinbase(last["height"] + 1, spk), next_bits(last, before, now)
                header = struct.pack("<I", 0x620004) + bytes.fromhex(best)[::-1] + dsha(tx) + struct.pack("<III", now, bits, 0)
                jobs[best] = (tx, last["height"] + 1)
                tip = best
                for q in queues:
                    q.put((header, target_of(bits), best))
        except (OSError, RuntimeError, KeyError) as error:
            print("server:", str(error)[:120], flush=True)
        end = time.time() + 5
        while time.time() < end:
            try:
                tag, raw = found.get(timeout=max(0.1, end - time.time()))
            except Exception:  # queue.Empty: ask the server again
                break
            if tag != tip:
                continue
            tx, height = jobs[tag]
            block = raw + b"\1" + tx
            print("found", height, {h: _try(h, block) for h in hosts}, flush=True)
            time.sleep(4)
            if rpc("getblockhash", height) == dsha(raw)[::-1].hex():
                coins += 1
                with open(root / "mined.jsonl", "a", encoding="utf-8") as out:
                    out.write(json.dumps({"height": height, "block": dsha(raw)[::-1].hex(), "txid": dsha(tx)[::-1].hex(),
                                          "vout": 0, "value": REWARD}) + "\n")
                print("accepted", height, dsha(tx)[::-1].hex(), flush=True)
            break


def _try(host: str, block: bytes) -> str:
    try:
        return push(host, block)
    except OSError as error:
        return f"unreachable: {error}"


if __name__ == "__main__":
    main()
