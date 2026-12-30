"""One permanent connection to the site for live pictures, sound, keys and mouse.

A signed request per picture batch had to be answered before the next one left: about one second each
on a busy site. Channels opened by this connection stay on it until they end; every other channel, and
every channel when the connection is missing, keeps the signed requests of v2.
"""
from __future__ import annotations

import base64
import json
import threading
import time
import uuid
from typing import Any

import websocket

from . import workspace_gateway as legacy
from . import workspace_gateway_v8 as vm_scoped
from .client import signed_headers

BINARY, TEXT, CLOSE, ALIVE = 1, 2, 3, 4
CONNECT_TIMEOUT_SECONDS = 12.0
SILENCE_SECONDS = 45.0  # the site asks `alive` every 10 seconds
STABLE_SECONDS = 10.0  # a link that lasted this long is opened again at once
RETRY_SECONDS = (1.0, 2.0, 5.0, 10.0, 30.0)
MISSING_RETRY_SECONDS = 300.0  # a site without this connection yet
KINDS = {"ws_open", "ws_send", "ws_close"}


class GatewaySupervisor(vm_scoped.GatewaySupervisor):
    """v8 supervisor whose live channels do not wait for an answer to each frame."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._live_lock = threading.Lock()
        self._live_channels: dict[str, websocket.WebSocket] = {}

    def _live_connect(self) -> websocket.WebSocket:
        path = f"/agent/workspace-gateway/{self.machine_id}/live"
        return websocket.create_connection(
            "ws" + self.api.api_url[len("http"):] + path,
            header={**signed_headers(self.key, self.machine_id, "GET", path), "x-gpubnb-live-alive": "1"},
            timeout=CONNECT_TIMEOUT_SECONDS,
            enable_multithread=True,
            sslopt={"context": self.api.context},
            suppress_origin=True,
        )

    def _live_loop(self) -> None:
        failures = 0
        while not self.stop_event.is_set():
            link, opened_at = None, time.monotonic()
            delay = None
            try:
                link = self._live_connect()
                link.settimeout(SILENCE_SECONDS)
                self._trace("live_link_opened")
                self._live_read(link)
            except websocket.WebSocketBadStatusException as exc:
                if exc.status_code == 404:
                    delay = MISSING_RETRY_SECONDS
                self._report_error(RuntimeError(f"live_link_refused:{exc.status_code}"))
            except Exception as exc:
                self._report_error(RuntimeError(f"live_link_lost:{type(exc).__name__}:{str(exc)[:160]}"))
            finally:
                if link is not None:
                    self._live_end(link)
            failures = 0 if link is not None and time.monotonic() - opened_at > STABLE_SECONDS else failures + 1
            if self.stop_event.wait(delay or RETRY_SECONDS[min(failures, len(RETRY_SECONDS) - 1)]):
                return

    def _live_read(self, link: websocket.WebSocket) -> None:
        while not self.stop_event.is_set():
            opcode, data = link.recv_data()
            if opcode == websocket.ABNF.OPCODE_CLOSE:
                return
            item = json.loads(data)
            if item == {"kind": "alive"}:
                link.send_binary(bytes([ALIVE]) + bytes(16))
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
