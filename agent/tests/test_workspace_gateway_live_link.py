from __future__ import annotations

import base64
import datetime
import json
import os
import socket
import ssl
import tempfile
import threading
import time
import unittest
import uuid
from types import SimpleNamespace
from unittest.mock import patch

import websocket

from gpubnb_agent.site_signal import SiteSignal

from gpubnb_agent import workspace_gateway_v2 as transport
from gpubnb_agent import workspace_gateway_v8 as previous
from gpubnb_agent import workspace_gateway_v9 as live

CHANNEL = "22222222-2222-4222-8222-222222222222"


class Link:
    """The site's end, as websocket-client shows it."""

    def __init__(self, *orders: object) -> None:
        self.orders, self.sent, self.connected = list(orders), [], True

    def recv_data(self, control_frame: bool = False) -> tuple[int, bytes]:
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
        self.gateway.site, self.gateway.runtimes, self.gateway.ends_at = SiteSignal(), {}, {}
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

    def test_a_picture_waits_for_no_other_on_the_link_only(self) -> None:
        self.assertGreater(self.gateway._coalesce_seconds(CHANNEL), 0)
        self.gateway._live_channels[CHANNEL] = Link()
        self.assertEqual(self.gateway._coalesce_seconds(CHANNEL), 0)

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

    def test_the_host_stops_asking_only_while_the_site_calls_it(self) -> None:
        site = self.gateway.site
        try:
            self.assertEqual(self.gateway._reconcile_interval(), 10.0)
            for one in (site.rentals, site.requests, site.compute):
                one.clear()
            self.read(Link({"kind": "wake", "active": True}))
            self.assertTrue(site.active and site.rentals.is_set() and site.requests.is_set() and site.compute.is_set())
            self.assertEqual(self.gateway._reconcile_interval(), 60.0)
            self.assertFalse(site.freed.is_set())
            site.called(False)
            self.assertTrue(site.freed.is_set(), 'the end of a rental is reported at once')
            self.gateway.runtimes["sess-1"] = object()
            self.assertEqual(self.gateway._reconcile_interval(), 10.0)
        finally:
            self.gateway.runtimes.clear()
            site.lost()
        self.assertEqual(self.gateway._reconcile_interval(), 10.0)

    def test_a_link_that_worked_is_opened_again_at_once(self) -> None:
        clock = iter(range(0, 10_000, 20))
        waits: list[float] = []
        def wait(delay: float) -> bool:
            waits.append(delay)
            return len(waits) == 6
        with patch.object(self.gateway, "_live_connect", side_effect=lambda _timeout: SimpleNamespace(settimeout=lambda _s: None, close=lambda timeout: None)), \
             patch.object(self.gateway, "_live_read"), patch.object(self.gateway, "_live_watch"), patch.object(live.time, "monotonic", side_effect=lambda: next(clock)), \
             patch.object(self.gateway.stop_event, "wait", side_effect=wait):
            self.gateway._live_loop()
        self.assertEqual(waits, [0.1] * 6)

    def test_a_link_that_has_just_worked_is_asked_quickly_for_five_minutes(self) -> None:
        now, waits, timeouts = [0.0], [], []
        def connect(timeout: float) -> object:
            timeouts.append(timeout)
            if len(timeouts) > 1:
                raise OSError("no network")
            return SimpleNamespace(settimeout=lambda _s: None, close=lambda timeout: None)
        def read(_link: object) -> None:
            now[0] += 60
        def wait(delay: float) -> bool:
            waits.append(delay)
            now[0] += 20
            return len(waits) == 22
        with patch.object(self.gateway, "_live_connect", side_effect=connect), patch.object(self.gateway, "_live_read", side_effect=read), \
             patch.object(self.gateway, "_live_watch"), patch.object(live.time, "monotonic", side_effect=lambda: now[0]), \
             patch.object(self.gateway.stop_event, "wait", side_effect=wait):
            self.gateway._live_loop()
        self.assertEqual(waits[:15], [0.1] + [1.0] * 14)
        self.assertEqual(waits[-1], 30.0)
        self.assertEqual((timeouts[0], timeouts[1], timeouts[-1]), (12.0, 3.0, 12.0))

    def watch(self, answers: bool, busy: bool = False, moves: bool = True) -> SimpleNamespace:
        """Runs the watch for 20 pings on a clock of its own."""
        now, turns, ended = [100.0], [0], threading.Event()
        link = SimpleNamespace(gpubnb_heard=100.0, lock=threading.Lock(), pings=0, stopped=0)
        def send(data: bytes) -> int:
            link.pings += 1
            if answers:
                link.gpubnb_heard = now[0] + 0.1
            return len(data)
        link._send = send
        link.sock = SimpleNamespace(shutdown=lambda _how: setattr(link, "stopped", link.stopped + 1))
        link.sock.moved = now[0]
        def wait(delay: float) -> bool:
            now[0] += delay
            turns[0] += 1
            if moves:
                link.sock.moved = now[0]
            return turns[0] > 20
        if busy:
            link.lock.acquire()
        with patch.object(live.time, "monotonic", side_effect=lambda: now[0]), patch.object(ended, "wait", side_effect=wait):
            self.gateway._live_watch(link, ended)
        link.seconds = now[0] - 100
        return link

    def test_a_dead_link_is_ended_in_seconds_and_a_live_or_busy_one_is_kept(self) -> None:
        dead = self.watch(answers=False)
        self.assertEqual(dead.stopped, 1)
        self.assertLessEqual(dead.seconds, 10)
        stuck = self.watch(answers=False, busy=True, moves=False)
        self.assertEqual(stuck.stopped, 1)
        self.assertLessEqual(stuck.seconds, 10)
        self.assertEqual((self.watch(answers=True).stopped, self.watch(answers=False, busy=True).stopped), (0, 0))

    def test_the_watch_never_blocks_the_pictures_of_a_real_link(self) -> None:
        ours, site = socket.socketpair()
        link, ended = websocket.WebSocket(enable_multithread=True), threading.Event()
        link.sock, link.connected, link.gpubnb_heard = ours, True, float("inf")
        site.settimeout(5)
        with patch.object(live, "PING_SECONDS", 0.01):
            watch = threading.Thread(target=self.gateway._live_watch, args=(link, ended), daemon=True)
            watch.start()
            self.assertEqual(site.recv(1), b"\x89")  # a ping has left
            picture = threading.Thread(target=link.send_binary, args=(b"picture",), daemon=True)
            picture.start()
            picture.join(3)
            self.assertFalse(picture.is_alive(), "the watch keeps the lock")
            ended.set()
            watch.join(3)
            self.assertFalse(watch.is_alive())
        ours.close()
        site.close()

    def test_a_silent_site_wakes_a_reader_that_waits_on_a_real_encrypted_link(self) -> None:
        # Windows does not wake a waiting select() when its own side shuts the connection down.
        with tempfile.TemporaryDirectory() as folder:
            cert, key = os.path.join(folder, "c.pem"), os.path.join(folder, "k.pem")
            self.certificate(cert, key)
            server = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            server.load_cert_chain(cert, key)
        client = ssl.create_default_context()
        client.check_hostname, client.verify_mode = False, ssl.CERT_NONE  # this test only
        left, right = socket.socketpair()
        ends: list[ssl.SSLSocket] = []
        shake = threading.Thread(target=lambda: ends.append(server.wrap_socket(right, server_side=True)))
        shake.start()
        ours = client.wrap_socket(left)
        shake.join(5)
        ours.settimeout(30)
        link = websocket.WebSocket(enable_multithread=True)
        link.sock, link.connected, link.gpubnb_heard = live.OneAtATime(ours), True, time.monotonic()
        failed: list[Exception] = []
        def read() -> None:
            try:
                self.gateway._live_read(link)
            except Exception as error:
                failed.append(error)
        reader = threading.Thread(target=read, daemon=True)
        reader.start()
        with patch.object(live, "PING_SECONDS", 0.05), patch.object(live, "NO_ANSWER_SECONDS", 0.2):
            self.gateway._live_watch(link, threading.Event())
        reader.join(3)
        self.assertFalse(reader.is_alive(), "the reader still waits")
        self.assertEqual(len(failed), 1)
        ours.close()
        ends[0].close()

    @staticmethod
    def certificate(cert: str, key: str) -> None:
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        secret, name = ec.generate_private_key(ec.SECP256R1()), x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
        now = datetime.datetime.now(datetime.timezone.utc)
        made = x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(secret.public_key()).serial_number(1) \
            .not_valid_before(now - datetime.timedelta(days=1)).not_valid_after(now + datetime.timedelta(days=1)).sign(secret, hashes.SHA256())
        with open(cert, "wb") as file:
            file.write(made.public_bytes(serialization.Encoding.PEM))
        with open(key, "wb") as file:
            file.write(secret.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    def test_an_answer_to_a_ping_is_not_an_order(self) -> None:
        link = Link(order("ws_open"))
        first = [(websocket.ABNF.OPCODE_PONG, b"")]
        usual = link.recv_data
        link.recv_data = lambda control_frame=False: first.pop() if first else usual()
        self.assertEqual(self.read(link), ["ws_open"])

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


class Tls:
    """An SSL socket that has nothing to read yet and notices two threads inside it."""

    def __init__(self, sock: socket.socket) -> None:
        self.sock, self.inside, self.mixed = sock, 0, False

    def __getattr__(self, name: str) -> object:
        return getattr(self.sock, name)

    def _alone(self, action):
        self.inside += 1
        self.mixed |= self.inside > 1
        time.sleep(0.001)
        try:
            return action()
        except BlockingIOError:
            raise ssl.SSLWantReadError() from None
        finally:
            self.inside -= 1

    def recv(self, size: int) -> bytes:
        return self._alone(lambda: self.sock.recv(size))

    def send(self, data: bytes) -> int:
        return self._alone(lambda: self.sock.send(data))


class OneAtATimeTests(unittest.TestCase):
    def setUp(self) -> None:
        near, self.far = socket.socketpair()
        near.settimeout(5)
        self.tls = Tls(near)
        self.sock = live.OneAtATime(self.tls)
        self.addCleanup(self.far.close)
        self.addCleanup(near.close)

    def test_a_waiting_read_does_not_hold_back_the_pictures_nor_mix_with_them(self) -> None:
        got: list[bytes] = []
        reader = threading.Thread(target=lambda: got.extend(self.sock.recv(1) for _ in range(30)))
        reader.start()
        for _ in range(30):
            self.assertEqual(self.sock.send(b"p"), 1)
            self.far.send(b"m")
        reader.join(5)
        self.assertEqual(b"".join(got), b"m" * 30)
        self.assertFalse(self.tls.mixed)

    def test_silence_ends_in_a_timeout_and_a_real_end_is_still_seen(self) -> None:
        self.assertEqual(self.sock.gettimeout(), 5)
        self.sock.settimeout(0.05)
        with self.assertRaises(TimeoutError):
            self.sock.recv(1)
        self.far.close()
        self.assertEqual(self.sock.recv(1), b"")

    def test_a_closed_connection_is_an_error_not_a_wait(self) -> None:
        self.sock.close()
        with self.assertRaises(OSError):
            self.sock.recv(1)


if __name__ == "__main__":
    unittest.main()
