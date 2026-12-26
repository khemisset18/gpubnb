"""Connection of a wallet or a guardian to the hub: HTTP on this computer, TLS 1.3 to another one
(see link.mjs). Imported first: it learns the speed of the simulated clock, which lab_nodes reads once when it is imported."""
from __future__ import annotations

import hashlib
import hmac
import http.client
import json
import os
import re
import ssl
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path

LOOPBACK = ("127.0.0.1", "localhost")


def _call(config: dict, request: dict, timeout: float) -> dict:
    pin = config.get("pin")
    if pin is None and config["host"] not in LOOPBACK:  # the token and the packages would travel in clear
        raise ValueError("a link to another computer is not encrypted: refused")
    if pin is None:
        c = http.client.HTTPConnection(config["host"], config["port"], timeout=timeout)
    else:
        if not re.fullmatch(r"[0-9a-f]{64}", pin):
            raise ValueError("bad certificate number in the link")
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)  # authority and name: replaced by the exact certificate, below
        context.check_hostname, context.verify_mode, context.minimum_version = False, ssl.CERT_NONE, ssl.TLSVersion.TLSv1_3
        c = http.client.HTTPSConnection(config["host"], config["port"], timeout=timeout, context=context)
    try:
        if pin is not None:  # before the token leaves
            c.connect()
            if not hmac.compare_digest(hashlib.sha256(c.sock.getpeercert(True)).hexdigest(), pin):
                raise ValueError("this is not the computer of the link code")
        c.request("POST", "/node", json.dumps(request), {"Authorization": "Bearer " + config["token"],
                                                         "Content-Type": "application/json"})
        answer = c.getresponse()
        body = json.loads(answer.read(), parse_float=Decimal)
        if answer.status not in (200, 422):
            raise OSError(f"hub answered {answer.status}")
        return body
    finally:
        c.close()


class Hub:
    def __init__(self, path: Path):
        self.config, self.lock, self.last = json.loads(Path(path).read_text()), threading.Lock(), (0, None)
        self.sources = None
        if os.environ.get("GPUBNB_NETWORKS") == "public-test":  # the chains are read from here, not through the hub
            from sources import Sources  # pylint: disable=import-outside-toplevel
            self.sources = Sources()
        # The guardian of the hub, then others that run by themselves. Every one of them must look after a swap.
        from watching import Guard  # pylint: disable=import-outside-toplevel
        self.needed = max(1, int(self.config.get("needed", 1)))  # guardians without which nothing new starts
        self.guards = [Guard(lambda r, c=c: self._hub(r, 10, c), c.get("guardian"), f"{c['host']}:{c['port']}")
                       for c in (self.config, *self.config.get("guardians", []))]

    def node(self, request: dict, timeout=60):
        if self.sources:
            return self.sources.answer(request)
        return self._hub(request, timeout)

    def _hub(self, request: dict, timeout, config=None):
        from common import ERRORS, Fail, Unreachable  # pylint: disable=import-outside-toplevel
        try:
            reply = _call(config or self.config, request, timeout)
        except (OSError, ValueError, http.client.HTTPException) as error:
            raise Unreachable(f"PC 1 does not answer: {error}") from error
        if "error" in reply:
            raise ERRORS.get(reply.get("type"), Fail)(reply["error"])
        return reply["result"]

    def info(self) -> dict:
        with self.lock:
            if time.monotonic() - self.last[0] > 3 or self.last[1] is None:
                self.last = (time.monotonic(), self.node({"op": "info"}, timeout=15))
            return self.last[1]


def learn_speed() -> None:
    config = json.loads(Path(sys.argv[2]).read_text())
    while True:
        try:
            os.environ["LAB_SOLANA_SECONDS"] = str(int(_call(config, {"op": "info"}, 15)["result"]["speed"]))
            return
        except (OSError, ValueError, KeyError, http.client.HTTPException) as error:
            print(f"waiting for PC 1: {error}", file=sys.stderr, flush=True)
            if os.getppid() != int(os.environ.get("GPUBNB_PARENT", os.getppid())):  # see common.orphan
                raise SystemExit("started by a program that is gone") from None
            time.sleep(3)


if len(sys.argv) == 3 and Path(sys.argv[0]).name == "wallet.py" and "LAB_SOLANA_SECONDS" not in os.environ \
        and os.environ.get("GPUBNB_NETWORKS", "lab") == "lab":
    learn_speed()
