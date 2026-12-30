from __future__ import annotations

import base64
import json
import threading
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import websocket

from gpubnb_agent import workspace_gateway_v2 as transport
from gpubnb_agent import workspace_gateway_v8 as previous
from gpubnb_agent import workspace_gateway_v9 as live

CHANNEL = "22222222-2222-4222-8222-222222222222"


class Link:
    """The site's end, as websocket-client shows it."""

    def __init__(self, *orders: object) -> None:
        self.orders, self.sent, self.connected = list(orders), [], True

    def recv_data(self) -> tuple[int, bytes]:
        if not self.orders:
            return websocket.ABNF.OPCODE_CLOSE, b""
        return websocket.ABNF.OPCODE_TEXT, json.dumps(self.orders.pop(0)).encode()

    def send_binary(self, data: bytes) -> None:
        if not self.connected:
            raise websocket.WebSocketConnectionClosedException("closed")
        self.sent.append(data)

    def close(self, timeout: float = 0) -> None:
        self.connected = False


def order(kind: str, channel: str = CHANNEL) -> dict[str, object]:
    return {"id": str(uuid.uuid4()), "kind": kind, "sessionId": "session", "channelId": channel}


def frame(raw: bytes, binary: bool = True) -> dict[str, object]:
    return {"frameId": "f", "channelId": CHANNEL, "dataBase64": base64.b64encode(raw).decode(), "binary": binary}


class LiveLinkTests(unittest.TestCase):
    def setUp(self) -> None:
        self.gateway = object.__new__(live.GatewaySupervisor)
        self.gateway.stop_event = threading.Event()
        self.gateway.channels = {}
        self.gateway._live_lock = threading.Lock()
        self.gateway._live_channels = {}
        self.errors: list[str] = []
        self.gateway._report_error = lambda error: self.errors.append(str(error))
        self.gateway._trace = lambda *args, **kwargs: None
        self.gateway._supports_ws_frame_batch = True

    def read(self, link: Link) -> list[object]:
        handled: list[object] = []
        with patch.object(previous.GatewaySupervisor, "_handle", new=lambda _self, item: handled.append(item["kind"])):
            self.gateway._live_read(link)
        return handled

    def test_frames_of_a_live_channel_leave_whole_and_without_a_request(self) -> None:
        link = Link(order("ws_open"), order("ws_send"))
        self.assertEqual(self.read(link), ["ws_open", "ws_send"])
        with patch.object(transport.GatewaySupervisor, "_post_ws_frames") as post:
            self.gateway._post_ws_frames([frame(b"\x00picture"), frame(b"words", False), {"channelId": CHANNEL, "close": True}])
        post.assert_not_called()
        channel = uuid.UUID(CHANNEL).bytes
        self.assertEqual(link.sent, [b"\x01" + channel + b"\x00picture", b"\x02" + channel + b"words", b"\x03" + channel])
        self.assertEqual(self.gateway._live_channels, {})

    def test_a_channel_opened_by_the_signed_requests_keeps_them(self) -> None:
        with patch.object(transport.GatewaySupervisor, "_post_ws_frames") as post:
            self.gateway._post_ws_frames([frame(b"picture")])
        post.assert_called_once()

    def test_a_lost_link_never_turns_into_signed_requests(self) -> None:
        link, local = Link(order("ws_open")), Link()
        self.read(link)
        self.gateway.channels[CHANNEL] = local
        self.gateway._live_end(link)
        self.assertFalse(local.connected)
        with patch.object(transport.GatewaySupervisor, "_post_ws_frames") as post:
            with self.assertRaises(websocket.WebSocketConnectionClosedException):
                self.gateway._post_ws_frames([frame(b"picture")])
            self.gateway._post_ws_frames([{"channelId": CHANNEL, "close": True}])
        post.assert_not_called()
        self.assertEqual(self.gateway._live_channels, {})

    def test_orders_the_link_must_not_carry_end_it(self) -> None:
        for bad in ([], {"kind": "http"}, order("ws_open", "not-a-channel")):
            with self.assertRaises((RuntimeError, ValueError)):
                self.read(Link(bad))

    def test_an_order_for_an_unknown_channel_is_ignored(self) -> None:
        self.assertEqual(self.read(Link(order("ws_send"))), [])

    def test_one_failing_channel_leaves_the_link_open(self) -> None:
        with patch.object(previous.GatewaySupervisor, "_handle", side_effect=RuntimeError("local")) as handle:
            self.gateway._live_read(Link(order("ws_open"), order("ws_open", str(uuid.uuid4()))))
        self.assertEqual(handle.call_count, 2)

    def test_the_site_learns_that_the_host_is_there(self) -> None:
        link = Link({"kind": "alive"}, order("ws_open"))
        self.assertEqual(self.read(link), ["ws_open"])
        self.assertEqual(link.sent, [b"\x04" + bytes(16)])

    def test_a_link_that_worked_is_opened_again_at_once(self) -> None:
        clock = iter(range(0, 10_000, 20))
        waits: list[float] = []
        def wait(delay: float) -> bool:
            waits.append(delay)
            return len(waits) == 6
        with patch.object(self.gateway, "_live_connect", side_effect=lambda: SimpleNamespace(settimeout=lambda _s: None, close=lambda timeout: None)), \
             patch.object(self.gateway, "_live_read"), patch.object(live.time, "monotonic", side_effect=lambda: next(clock)), \
             patch.object(self.gateway.stop_event, "wait", side_effect=wait):
            self.gateway._live_loop()
        self.assertEqual(waits, [1.0] * 6)

    def test_an_older_site_is_asked_again_only_later(self) -> None:
        refusal = websocket.WebSocketBadStatusException("refused %s %s", 404, "Not Found")
        with patch.object(self.gateway, "_live_connect", side_effect=refusal), \
             patch.object(self.gateway.stop_event, "wait", return_value=True) as wait:
            self.gateway._live_loop()
        wait.assert_called_once_with(live.MISSING_RETRY_SECONDS)
        self.assertEqual(self.errors, ["live_link_refused:404"])

    def test_the_connection_is_signed_for_its_own_path(self) -> None:
        self.gateway.machine_id, self.gateway.key = "machine", object()
        self.gateway.api = SimpleNamespace(api_url="https://site.example", context=object())
        with patch.object(live, "signed_headers", return_value={"x": "y"}) as sign, \
             patch.object(live.websocket, "create_connection") as connect:
            self.gateway._live_connect()
        self.assertEqual(sign.call_args.args[2:], ("GET", "/agent/workspace-gateway/machine/live"))
        self.assertEqual(connect.call_args.args[0], "wss://site.example/agent/workspace-gateway/machine/live")
        self.assertIs(connect.call_args.kwargs["sslopt"]["context"], self.gateway.api.context)


if __name__ == "__main__":
    unittest.main()
