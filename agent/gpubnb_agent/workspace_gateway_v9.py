"""One permanent connection to the site for live pictures, sound, keys and mouse.

A signed request per picture batch had to be answered before the next one left: about one second each
on a busy site. Channels opened by this connection stay on it until they end; every other channel, and
every channel when the connection is missing, keeps the signed requests of v2.
"""
from __future__ import annotations

import base64
import json
import selectors
import socket
import ssl
import threading
import time
import uuid
from collections.abc import Callable
from typing import Any

import websocket

from . import workspace_gateway as legacy
from . import workspace_gateway_v8 as vm_scoped
from .client import signed_headers
from .site_signal import SITE

BINARY, TEXT, CLOSE, ALIVE = 1, 2, 3, 4
CONNECT_TIMEOUT_SECONDS = 12.0
SILENCE_SECONDS = 45.0  # the site asks `alive` every 10 seconds
STABLE_SECONDS = 10.0  # a link that lasted this long is opened again at once
RETRY_SECONDS = (1.0, 2.0, 5.0, 10.0, 30.0)
PING_SECONDS, NO_ANSWER_SECONDS = 1.0, 4.0  # after a network cut, Windows alone needs over 20 seconds to notice
# A link that worked less than five minutes ago is asked again quickly: the network has just gone.
AT_ONCE_SECONDS, RECENT_SECONDS, RECENT_RETRY_SECONDS, RECENT_CONNECT_SECONDS = 0.1, 300.0, 1.0, 3.0
MISSING_RETRY_SECONDS = 300.0  # a site without this connection yet
KINDS = {"ws_open", "ws_send", "ws_close"}


class OneAtATime:
    """A TLS socket that one thread reads while others write.

    Before Python 3.13 nothing keeps the two apart: a read that finds nothing while a picture leaves can
    be told that the connection has ended (seen on Windows as SSLEOFError, on a healthy connection).
    The lock is never held while waiting for the network.
    """

    def __init__(self, sock: ssl.SSLSocket) -> None:
        self._sock, self._lock, self._timeout = sock, threading.Lock(), sock.gettimeout()
        self._ended = False
        self.moved = time.monotonic()  # when the network last took something
        sock.setblocking(False)

    def _do(self, action: Callable[[], Any]) -> Any:
        deadline = None if self._timeout is None else time.monotonic() + self._timeout
        while True:
            if self._ended:
                raise OSError("the connection was ended here")
            with self._lock:
                try:
                    return action()
                except ssl.SSLWantReadError:
                    event = selectors.EVENT_READ
                except ssl.SSLWantWriteError:
                    event = selectors.EVENT_WRITE
            left = None if deadline is None else deadline - time.monotonic()
            if left is not None and left <= 0:
                raise TimeoutError("timed out")
            try:
                with selectors.DefaultSelector() as ready:
                    ready.register(self._sock, event)
                    # Windows does not wake this wait when this side ends the connection: look twice a second.
                    ready.select(0.5 if left is None else min(left, 0.5))
            except ValueError as exc:  # closed meanwhile by the other side of the gateway
                raise OSError("the connection was closed") from exc

    def recv(self, size: int) -> bytes:
        return self._do(lambda: self._sock.recv(size))

    def send(self, data: bytes) -> int:
        size = self._do(lambda: self._sock.send(data))
        self.moved = time.monotonic()
        return size

    def gettimeout(self) -> float | None:
        return self._timeout

    def settimeout(self, seconds: float | None) -> None:
        self._timeout = seconds

    def shutdown(self, how: int) -> None:
        self._ended = True
        with self._lock:
            self._sock.shutdown(how)

    def close(self) -> None:
        with self._lock:
            self._sock.close()

    def fileno(self) -> int:
        return self._sock.fileno()


class GatewaySupervisor(vm_scoped.GatewaySupervisor):
    """v8 supervisor whose live channels do not wait for an answer to each frame."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.site = SITE
        self._live_lock = threading.Lock()
        self._live_channels: dict[str, websocket.WebSocket] = {}

    def _live_connect(self, timeout: float = CONNECT_TIMEOUT_SECONDS) -> websocket.WebSocket:
        path = f"/agent/workspace-gateway/{self.machine_id}/live"
        link = websocket.create_connection(
            "ws" + self.api.api_url[len("http"):] + path,
            header={**signed_headers(self.key, self.machine_id, "GET", path), "x-gpubnb-live-alive": "1", "x-gpubnb-live-wake": "1"},
            timeout=timeout,
            enable_multithread=True,
            sslopt={"context": self.api.context},
            suppress_origin=True,
        )
        if isinstance(link.sock, ssl.SSLSocket):
            link.sock = OneAtATime(link.sock)
        return link

    def _live_watch(self, link: websocket.WebSocket, ended: threading.Event) -> None:
        """Ends a link whose other end no longer answers. The site's WebSocket answers a ping by itself."""
        asked: float | None = None
        while not ended.wait(PING_SECONDS):
            now = time.monotonic()
            if asked is not None and link.gpubnb_heard >= asked:
                asked = None
            sending = not link.lock.acquire(blocking=False)
            stuck = sending and now - getattr(link.sock, "moved", now) > NO_ANSWER_SECONDS
            if stuck or (asked is not None and now - asked > NO_ANSWER_SECONDS):
                if not sending:
                    link.lock.release()
                self._report_error(RuntimeError("live_link_silent"))
                try:
                    link.sock.shutdown(socket.SHUT_RDWR)  # wakes the reader, which ends the link
                except Exception:
                    pass
                return
            if sending:
                continue  # a frame is leaving: a slow line is not a dead one
            try:
                # Not link.ping(): it takes this same lock, and would wait for itself for ever.
                ping = websocket.ABNF.create_frame(b"", websocket.ABNF.OPCODE_PING).format()
                while ping:
                    ping = ping[link._send(ping):]
                asked = now if asked is None else asked
            except Exception:
                return
            finally:
                link.lock.release()

    def _live_loop(self) -> None:
        failures, worked_at = 0, float("-inf")
        while not self.stop_event.is_set():
            link, opened_at, ended = None, time.monotonic(), threading.Event()
            recent = opened_at - worked_at < RECENT_SECONDS
            delay = None
            try:
                link = self._live_connect(RECENT_CONNECT_SECONDS if recent else CONNECT_TIMEOUT_SECONDS)
                link.settimeout(SILENCE_SECONDS)
                link.gpubnb_heard = time.monotonic()
                self._trace("live_link_opened")
                threading.Thread(target=self._live_watch, args=(link, ended), daemon=True, name="gpubnb-live-watch").start()
                self._live_read(link)
            except websocket.WebSocketBadStatusException as exc:
                if exc.status_code == 404:
                    delay = MISSING_RETRY_SECONDS
                self._report_error(RuntimeError(f"live_link_refused:{exc.status_code}"))
            except Exception as exc:
                self._report_error(RuntimeError(f"live_link_lost:{type(exc).__name__}:{str(exc)[:160]}"))
            finally:
                ended.set()
                self.site.lost()
                if link is not None:
                    self._live_end(link)
            now = time.monotonic()
            if link is not None and now - opened_at > STABLE_SECONDS:
                failures, worked_at = 0, now
            else:
                failures += 1
            usual = RETRY_SECONDS[min(failures, len(RETRY_SECONDS) - 1)]
            if now - worked_at < RECENT_SECONDS:
                usual = RECENT_RETRY_SECONDS if failures else AT_ONCE_SECONDS  # a renter may be waiting
            if self.stop_event.wait(delay or usual):
                return

    def _live_read(self, link: websocket.WebSocket) -> None:
        while not self.stop_event.is_set():
            opcode, data = link.recv_data(control_frame=True)
            link.gpubnb_heard = time.monotonic()
            if opcode == websocket.ABNF.OPCODE_CLOSE:
                return
            if opcode in (websocket.ABNF.OPCODE_PING, websocket.ABNF.OPCODE_PONG):
                continue
            item = json.loads(data)
            if item == {"kind": "alive"}:
                link.send_binary(bytes([ALIVE]) + bytes(16))
                continue
            if isinstance(item, dict) and item.get("kind") == "wake":
                self.site.called(item.get("active") is True)
                continue
            if not isinstance(item, dict) or item.get("kind") not in KINDS:
                raise RuntimeError("live_link_order_invalid")
            channel_id = str(uuid.UUID(str(item.get("channelId"))))
            with self._live_lock:
                if item["kind"] == "ws_open":
                    self._live_channels[channel_id] = link
                elif self._live_channels.get(channel_id) is not link:
                    continue  # this channel has already ended here
            try:
                self._handle(item)
            except Exception as exc:  # one channel must not take the others down
                self._report_error(exc)

    def _live_end(self, link: websocket.WebSocket) -> None:
        try:
            link.close(timeout=1)
        except Exception:
            pass
        # The channels stay marked: their reader must not go on through the signed requests.
        with self._live_lock:
            lost = [channel_id for channel_id, owner in self._live_channels.items() if owner is link]
        for channel_id in lost:
            ws = self.channels.get(channel_id)
            if ws is None:
                self._live_forget(channel_id)
                continue
            try:
                ws.close(timeout=1)
            except Exception:
                pass

    def _live_forget(self, channel_id: str) -> None:
        with self._live_lock:
            self._live_channels.pop(channel_id, None)

    def _coalesce_seconds(self, channel_id: str) -> float:
        # Nothing to share on the permanent connection, and Windows turns this 4 ms wait into about 16.
        with self._live_lock:
            live = channel_id in self._live_channels
        return 0.0 if live else super()._coalesce_seconds(channel_id)

    def _post_ws_frames(self, frames: list[dict[str, Any]]) -> None:
        channel_id = str(frames[0].get("channelId") or "") if frames else ""
        with self._live_lock:
            link = self._live_channels.get(channel_id)
        if link is None:
            return super()._post_ws_frames(frames)
        channel = uuid.UUID(channel_id).bytes
        for frame in frames:
            if frame.get("close") is True:
                self._live_forget(channel_id)
                if link.connected:
                    link.send_binary(bytes([CLOSE]) + channel)
                continue
            kind = BINARY if frame.get("binary") is True else TEXT
            link.send_binary(bytes([kind]) + channel + base64.b64decode(frame["dataBase64"]))

    def run(self) -> None:
        # Behind a system proxy, only urllib knows the way.
        if getattr(self.api, "can_keep", False) is True:
            threading.Thread(target=self._live_loop, daemon=True, name="gpubnb-live-link").start()
        super().run()


def install() -> None:
    """Install the permanent connection after the qualified v8 supervisor."""
    legacy.GatewaySupervisor = GatewaySupervisor
