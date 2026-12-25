"""Connection of a wallet to the hub: over HTTP with a token, or on the local socket. Imported first: it learns the
speed of the simulated clock, which lab_nodes reads once when it is imported."""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import time
from decimal import Decimal
from pathlib import Path


def _call(config: dict, request: dict, timeout: float) -> dict:
    c = http.client.HTTPConnection(config["host"], config["port"], timeout=timeout)
    try:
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

    def node(self, request: dict, timeout=60):
        from common import ERRORS, Fail, Unreachable  # pylint: disable=import-outside-toplevel
        try:
            reply = _call(self.config, request, timeout)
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
            time.sleep(3)


if len(sys.argv) == 3 and Path(sys.argv[0]).name == "wallet.py" and "LAB_SOLANA_SECONDS" not in os.environ:
    learn_speed()
