#!/usr/bin/env python3
"""The only door between a workspace without Internet and the applications.

It relays packages from the official Nix cache, and only those listed in the catalogue.
The workspace checks the publisher's signature itself; this door limits what can be asked,
from where, and how much. It never takes an address, a header or a body from the renter.
"""
from __future__ import annotations

import http.client
import json
import os
import re
import sys
import threading
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

CACHE = "https://cache.nixos.org"
NARINFO = re.compile(r"/([0-9a-z]{32})\.narinfo")
PACKAGE = re.compile(r"/(nar/[0-9a-z]{52}\.nar(?:\.xz|\.zst)?)")
CACHE_INFO = b"StoreDir: /nix/store\nWantMassQuery: 1\nPriority: 40\n"
MAX_NARINFO = 256 * 1024


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *_args):
        return None


class Depot:
    def __init__(self, approved: set[str], quota: int, cache: str = CACHE) -> None:
        self.approved, self.left, self.cache = approved, quota, cache
        self.packages: dict[str, int] = {}
        self.lock = threading.Lock()
        self.open = urllib.request.build_opener(NoRedirect).open

    def narinfo(self, name: str) -> bytes | None:
        if name not in self.approved:
            return None
        with self.open(f"{self.cache}/{name}.narinfo", timeout=30) as reply:
            body = reply.read(MAX_NARINFO + 1)
        fields = dict(line.split(": ", 1) for line in body.decode().splitlines() if ": " in line)
        if len(body) > MAX_NARINFO or not PACKAGE.fullmatch("/" + fields["URL"]) or fields["StorePath"][11:43] != name:
            raise ValueError("unexpected_description")
        with self.lock:
            self.packages[fields["URL"]] = int(fields["FileSize"])
        return body

    def reserve(self, package: str) -> int | None:
        """Size of a package already described here, once it is taken from the session's allowance."""
        with self.lock:
            size = self.packages.get(package)
            if size is None or size > self.left:
                return None
            self.left -= size
            return size


def handler(depot: Depot) -> type[BaseHTTPRequestHandler]:
    class Handler(BaseHTTPRequestHandler):
        protocol_version, timeout = "HTTP/1.1", 60

        def reply(self, status: int, body: bytes = b"") -> None:
            self.send_response(status)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            try:
                if self.path == "/nix-cache-info":
                    return self.reply(200, CACHE_INFO)
                if match := NARINFO.fullmatch(self.path):
                    body = depot.narinfo(match[1])
                    return self.reply(200, body) if body else self.reply(404)
                match = PACKAGE.fullmatch(self.path)
                size = depot.reserve(match[1]) if match else None
                if size is None:
                    return self.reply(404)
                with depot.open(f"{depot.cache}/{match[1]}", timeout=30) as source:
                    self.send_response(200)
                    self.send_header("Content-Length", str(size))
                    self.end_headers()
                    while size and (part := source.read(min(size, 1 << 18))):
                        self.wfile.write(part)
                        size -= len(part)
                self.close_connection = size > 0
            except (OSError, ValueError, KeyError, http.client.HTTPException) as error:
                self.close_connection = True
                print(json.dumps({"event": "depot_error", "type": type(error).__name__}), file=sys.stderr, flush=True)
                if not self.wfile.closed:
                    try:
                        self.reply(502)
                    except OSError:
                        pass

        def log_message(self, *_args) -> None:
            pass

    return Handler


def approved_names(catalogue: dict) -> set[str]:
    return {path[:32] for app in catalogue["apps"] if app["status"] == "installable" for path in app["packages"]}


if __name__ == "__main__":
    with open(sys.argv[1], encoding="utf-8") as source:
        names = approved_names(json.load(source))
    quota = int(os.environ.get("GPUBNB_DEPOT_QUOTA_MIB", "8192")) << 20
    ThreadingHTTPServer(("0.0.0.0", 8080), handler(Depot(names, quota))).serve_forever()
