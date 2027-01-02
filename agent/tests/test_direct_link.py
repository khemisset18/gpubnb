import asyncio
import importlib.util
import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from gpubnb_agent import direct_link
from gpubnb_agent.workspace_gateway import GatewaySupervisor, Runtime

HIDDEN = "0f0e0d0c-1a2b-3c4d-5e6f-0123456789ab.local"


def candidate(address: str, kind: str = "host", more: str = "") -> str:
    return f"a=candidate:1 1 udp 2113937151 {address} 50000 typ {kind}{more}"


def supervisor(allowed: object) -> GatewaySupervisor:
    one = GatewaySupervisor(SimpleNamespace(), object(), "m", {
        direct_link.SETTING: allowed, "workspaceImages": {"gaming": "ghcr.io/khemisset18/gpubnb-gaming@sha256:" + "7" * 64}})
    one.direct_links = SimpleNamespace(answer=lambda session, port, body: json.dumps([session, port, body.decode()]).encode())
    return one


class DirectLinkTest(unittest.TestCase):
    def test_a_renter_cannot_make_the_host_knock_on_the_owner_network(self) -> None:
        refused = ["192.168.1.1", "10.0.0.2", "127.0.0.1", "169.254.169.254", "172.17.0.1", "::1", "fd00::1", "printer.local", "box"]
        sdp = "\r\n".join(["v=0", *(candidate(address) for address in [*refused, HIDDEN, "8.8.8.8"]),
                           "a=candidate:1 1 tcp 1 8.8.8.8 9 typ host", "a=end-of-candidates"])
        kept = direct_link.clean_offer(sdp)
        assert [line.split()[4] for line in kept.splitlines() if "candidate:" in line] == [HIDDEN, "8.8.8.8"]
        assert kept.startswith("v=0\r\n") and kept.endswith("a=end-of-candidates\r\n")

    def test_the_answer_hides_docker_and_vpn_addresses(self) -> None:
        sdp = "\r\n".join(["v=0", "o=- 1 1 IN IP4 172.20.0.1", "c=IN IP4 172.20.0.1", candidate("172.20.0.1"), candidate("192.168.1.20"),
                           candidate("8.8.4.4", "srflx", " raddr 172.20.0.1 rport 50000")])
        answer = direct_link.clean_answer(sdp, "192.168.1.20")
        assert "172.20" not in answer
        assert "192.168.1.20" in answer and "8.8.4.4" in answer

    def test_networks_that_lead_nowhere_are_not_asked(self) -> None:
        every = ["169.254.1.1", "192.168.1.20", "172.20.0.1", "10.8.0.2", "fd00::1"]
        with mock.patch.object(direct_link, "_every_address", [lambda _four, _six: list(every)]):
            with mock.patch.object(direct_link, "_leads_outside", lambda address: address in ("192.168.1.20", "10.8.0.2")):
                assert direct_link._useful_addresses(True, True) == ["192.168.1.20", "10.8.0.2", "fd00::1"]
            with mock.patch.object(direct_link, "_leads_outside", lambda _address: False):
                assert direct_link._useful_addresses(True, False) == every  # never worse than before
        assert not direct_link._leads_outside("203.0.113.7")  # not an address of this computer

    def test_a_wrong_offer_is_refused(self) -> None:
        for body in (b"no", b"{}", b"[]", b'{"sdp":1}', b'{"sdp":"m=video 9"}', b'{"sdp":"m=application\\nm=audio"}',
                     b"x" * (direct_link.MAX_OFFER_BYTES + 1)):
            with self.subTest(body[:40]), self.assertRaisesRegex(RuntimeError, "direct_link_offer"):
                direct_link.DirectLinks().answer("s", 1, body)

    @mock.patch.object(direct_link.importlib.util, "find_spec", lambda _name: object())
    def test_only_a_gaming_space_of_an_owner_who_allowed_it(self) -> None:
        game = Runtime("s", "c", "p", "v", "n", 4000, "gaming")
        for refused in (False, None, "true", 1):
            assert supervisor(refused)._direct_link(game, "GET", b"") is None
        allowed = supervisor(True)
        assert allowed._direct_link(Runtime("s", "c", "p", "v", "n", 4000, "api"), "POST", b"x") is None
        assert allowed._direct_link(game, "GET", b"")[2] == b'{"offered":true,"files":true}'
        phone = allowed._direct_link(Runtime("s", "c", "p", "v", "n", 4000, "mobile"), "GET", b"")[2]
        assert json.loads(phone)["phone"] is True
        assert allowed._direct_link(game, "POST", b"x")[2] == b'["s", 4000, "x"]'

    @unittest.skipIf(importlib.util.find_spec("aiortc") is None, "agent/requirements-direct.txt is not installed")
    def test_a_real_link_carries_a_channel_and_ends_with_the_session(self) -> None:
        rtc = direct_link._library()
        sent: list[bytes] = []

        class Space:
            """The local channel of the space: gives back what it receives."""
            def __init__(self) -> None:
                self.waiting: list[bytes] = []
                self.ready, self.ended = threading.Event(), False

            def settimeout(self, _value: object) -> None: ...

            def send_binary(self, data: bytes) -> None:
                sent.append(data)
                self.waiting.append(data * 3)
                self.ready.set()

            def recv_data(self) -> tuple[int, bytes]:
                self.ready.wait(20)
                if self.ended or not self.waiting:
                    raise ConnectionError
                data = self.waiting.pop(0)
                if not self.waiting:
                    self.ready.clear()
                return 2, data

            def close(self) -> None:
                self.ended = True
                self.ready.set()

        def replace(place: object, name: str, value: object) -> None:
            patch = mock.patch.object(place, name, value)
            patch.start()
            self.addCleanup(patch.stop)

        space, addresses = Space(), []
        replace(direct_link.websocket, "create_connection", lambda url, **_: addresses.append(url) or space)
        replace(direct_link, "renter_address_allowed", lambda _address: True)
        tries: list[str] = []
        replace(direct_link, "TELL_AGAIN_SECONDS", 0.05)
        # The site is told once the space has really answered, and again when it did not hear.
        links = direct_link.DirectLinks(stun=None, on_used=lambda session: (tries.append(session), len(tries) > 1)[1])

        async def browser() -> None:
            peer = rtc.RTCPeerConnection(rtc.RTCConfiguration(iceServers=[]))
            game, other, back, refused = peer.createDataChannel("image"), peer.createDataChannel("ssh"), [], asyncio.Event()
            game.on("open", lambda: game.send(b"a" * 50_000))
            game.on("message", back.append)
            other.on("close", refused.set)
            await peer.setLocalDescription(await peer.createOffer())
            body = json.dumps({"sdp": peer.localDescription.sdp}).encode()
            answer = json.loads(await asyncio.to_thread(links.answer, "s", 4000, body))
            await peer.setRemoteDescription(rtc.RTCSessionDescription(answer["sdp"], "answer"))
            await asyncio.wait_for(refused.wait(), 10)
            limit = time.monotonic() + 10
            while sum(map(len, back)) < 150_000 and time.monotonic() < limit:
                await asyncio.sleep(0.02)
            assert b"".join(back) == b"a" * 150_000
            while len(tries) < 2 and time.monotonic() < limit:
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.2)
            assert tries == ["s", "s"]
            await asyncio.to_thread(links.stop, "s")
            assert space.ended and not links._links
            await peer.close()

        asyncio.run(browser())
        assert sent == [b"a" * 50_000]
        assert addresses == ["ws://127.0.0.1:4000/websockify?token=image"]


if __name__ == "__main__":
    unittest.main()
