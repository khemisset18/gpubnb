"""Direct link between the renter's browser and a Gaming space, without the GPUbnb relay.

The picture of a game loses most of its speed on the relay, so the browser may open one encrypted WebRTC
data link to this computer instead. The offer and the answer travel through the relay, which already knows
who the renter is: nobody else can ask. The link reaches the few local channels of that one space, nothing
else. Each side learns the other's Internet address, so the owner allows it first ("gamingDirectLink" in the
Host settings) and the renter accepts it on the page. Whenever it fails, the relay goes on.
"""
from __future__ import annotations

import asyncio
import importlib.util
import ipaddress
import json
import re
import socket
import sys
import threading
import time
import types
from typing import Any, Callable

import websocket

PATH = "/gpubnb-direct"
CHANNELS = frozenset({"ecran", "fichiers", "image", "son", "souris", "telephone"})
STUN = "stun:stun.cloudflare.com:3478"
SETTING = "gamingDirectLink"
MAX_OFFER_BYTES = 32_768
MAX_CHANNELS = 12
MAX_WAITING_BYTES = 262_144  # beyond, the space is read no more and its own flow control slows it
MESSAGE_BYTES = 60_000
ANSWER_SECONDS, CONNECT_SECONDS, TELL_AGAIN_SECONDS = 12, 25, 5
_HIDDEN_NAME = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\.local", re.IGNORECASE)


class _NoCodec(types.ModuleType):
    """aiortc imports a codec library (PyAV) that a data link never uses and that GPUbnb does not ship."""
    __path__: list[str] = []

    def __getattr__(self, name: str) -> Any:
        if name.startswith("__"):
            raise AttributeError(name)
        return type(name, (), {})


def _library() -> Any:
    if importlib.util.find_spec("aiortc") is None:
        raise RuntimeError("direct_link_not_installed")
    if "av" not in sys.modules and importlib.util.find_spec("av") is None:
        for name in ("av", "av.audio", "av.audio.codeccontext", "av.audio.frame", "av.audio.resampler", "av.codec",
                     "av.codec.context", "av.container", "av.error", "av.frame", "av.logging", "av.packet", "av.video",
                     "av.video.codeccontext", "av.video.frame"):
            sys.modules[name] = _NoCodec(name)
    import aiortc
    from aioice import ice
    if ice.get_host_addresses is not _useful_addresses:
        _every_address.append(ice.get_host_addresses)
        ice.get_host_addresses = _useful_addresses
    return aiortc


_every_address: list[Callable[[bool, bool], list[str]]] = []


def _useful_addresses(use_ipv4: bool, use_ipv6: bool) -> list[str]:
    """Every address of this computer but those of networks that lead nowhere, such as Docker and WSL.

    The library asked its question to the Internet from them too and waited 5 seconds for nothing, each time
    a link opened: also in the middle of a game, when the renter's network had changed.
    """
    every = _every_address[-1](use_ipv4, use_ipv6)
    useful = {address for address in every if ":" not in address and _leads_outside(address)}
    return [address for address in every if ":" in address or address in useful] if useful else every


def _leads_outside(address: str) -> bool:
    """Asks the system for a route from this address. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.bind((address, 0))
            probe.connect(("192.0.2.1", 9))
        except OSError:
            return False
    return True


def ready() -> bool:
    """True when the library really loads, also inside the packaged agent."""
    try:
        return hasattr(_library(), "RTCPeerConnection")
    except (ImportError, RuntimeError):
        return False


def available(config: dict[str, Any]) -> bool:
    return config.get(SETTING) is True and importlib.util.find_spec("aiortc") is not None


def own_address() -> str:
    """The address of this computer on the network that leads to the Internet. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        probe.connect(("192.0.2.1", 9))
        return str(probe.getsockname()[0])


def _keep(line: str, allowed: Callable[[str], bool]) -> bool:
    if not line.startswith("a=candidate:"):
        return True
    words = line.split()
    return len(words) >= 8 and words[2].lower() == "udp" and allowed(words[4])


def _filter(sdp: str, allowed: Callable[[str], bool]) -> str:
    return "".join(line + "\r\n" for line in sdp.splitlines() if _keep(line, allowed))


def renter_address_allowed(address: str) -> bool:
    """A renter must not make this computer knock on the owner's box or other computers.

    Browsers hide a private address behind a random .local name: that one is kept, for two computers at home.
    """
    if _HIDDEN_NAME.fullmatch(address):
        return True
    try:
        return ipaddress.ip_address(address).is_global
    except ValueError:
        return False


def clean_offer(sdp: str) -> str:
    return _filter(sdp, renter_address_allowed)


def clean_answer(sdp: str, own: str) -> str:
    """Never tells the renter about Docker, VPN or other private networks of the owner."""
    def allowed(address: str) -> bool:
        return address == own or ipaddress.ip_address(address).is_global
    lines = []
    for line in _filter(sdp, allowed).splitlines():
        # A public address also names the private one behind it.
        lines.append(re.sub(r" raddr \S+ rport \d+", " raddr 0.0.0.0 rport 0", line) if line.startswith("a=candidate:") else line)
    kept = re.sub(r"(?m)^c=IN IP4 .*$", "c=IN IP4 0.0.0.0", "\r\n".join(lines))
    return re.sub(r"(?m)^o=(\S+ \S+ \S+) IN IP4 \S+", r"o=\1 IN IP4 0.0.0.0", kept) + "\r\n"


class DirectLinks:
    def __init__(self, on_event: Callable[[str], None] = lambda _text: None, stun: str | None = STUN,
                 on_used: Callable[[str], bool] = lambda _session: True) -> None:
        self._on_event, self._stun, self._on_used = on_event, stun, on_used
        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._links: dict[str, Any] = {}

    def _running_loop(self) -> asyncio.AbstractEventLoop:
        with self._lock:
            if self._loop is None:
                self._loop = asyncio.new_event_loop()
                threading.Thread(target=self._loop.run_forever, daemon=True, name="gpubnb-direct-link").start()
            return self._loop

    def answer(self, session_id: str, port: int, body: bytes) -> bytes:
        if len(body) > MAX_OFFER_BYTES:
            raise RuntimeError("direct_link_offer_too_large")
        try:
            offer = json.loads(body)["sdp"]
        except (ValueError, KeyError, TypeError) as error:
            raise RuntimeError("direct_link_offer_invalid") from error
        if not isinstance(offer, str) or "m=application" not in offer or "m=audio" in offer or "m=video" in offer:
            raise RuntimeError("direct_link_offer_invalid")
        wait = asyncio.run_coroutine_threadsafe(self._answer(session_id, port, offer), self._running_loop())
        return json.dumps({"type": "answer", "sdp": wait.result(ANSWER_SECONDS + 3)}).encode()

    async def _answer(self, session_id: str, port: int, offer: str) -> str:
        rtc = _library()
        await self._close(session_id)
        servers = [rtc.RTCIceServer(urls=[self._stun])] if self._stun else []
        link = self._links[session_id] = rtc.RTCPeerConnection(rtc.RTCConfiguration(iceServers=servers))
        opened: list[Any] = []
        told = threading.Event()

        def used() -> None:
            """Once for each link, and again until the site has heard it: the rental starts there, not in the renter's page."""
            if told.is_set():
                return
            told.set()

            def tell() -> None:
                while self._links.get(session_id) is link and not self._on_used(session_id):
                    time.sleep(TELL_AGAIN_SECONDS)

            threading.Thread(target=tell, daemon=True, name="gpubnb-direct-used").start()

        @link.on("datachannel")
        def on_channel(channel: Any) -> None:
            opened[:] = [other for other in opened if other.readyState != "closed"]
            if channel.label not in CHANNELS or len(opened) >= MAX_CHANNELS:
                channel.close()
                return
            opened.append(channel)
            _Bridge(asyncio.get_running_loop(), channel, port, used).start()

        @link.on("connectionstatechange")
        async def on_state() -> None:
            self._on_event(f"direct_link_{link.connectionState}")
            if link.connectionState in ("failed", "closed") and self._links.get(session_id) is link:
                await self._close(session_id)

        async def give_up() -> None:
            await asyncio.sleep(CONNECT_SECONDS)
            if link.connectionState != "connected" and self._links.get(session_id) is link:
                self._on_event("direct_link_not_reached")
                await self._close(session_id)

        async def prepare() -> None:
            await link.setRemoteDescription(rtc.RTCSessionDescription(clean_offer(offer), "offer"))
            await link.setLocalDescription(await link.createAnswer())

        try:
            await asyncio.wait_for(prepare(), ANSWER_SECONDS)
        except BaseException:
            await self._close(session_id)
            raise
        link.gpubnb_watch = asyncio.create_task(give_up())
        return clean_answer(link.localDescription.sdp, own_address())

    async def _close(self, session_id: str) -> None:
        link = self._links.pop(session_id, None)
        if link is not None:
            await link.close()

    def stop(self, session_id: str) -> None:
        if self._loop is not None and session_id in self._links:
            try:
                asyncio.run_coroutine_threadsafe(self._close(session_id), self._loop).result(5)
            except Exception as error:  # the space itself is erased right after, which ends every channel
                self._on_event(f"direct_link_close:{type(error).__name__}")

    def stop_all(self) -> None:
        for session_id in list(self._links):
            self.stop(session_id)


class _Bridge:
    """One channel of the browser joined to the same local channel of the space."""

    def __init__(self, loop: asyncio.AbstractEventLoop, channel: Any, port: int, used: Callable[[], None]) -> None:
        self.loop, self.channel, self.port, self.used = loop, channel, port, used
        self.early: list[bytes | str] | None = []
        self.lock = threading.Lock()
        self.space: websocket.WebSocket | None = None
        self.room = threading.Event()
        self.room.set()
        self.closed = False
        channel.bufferedAmountLowThreshold = MAX_WAITING_BYTES // 4
        channel.on("message", self._from_browser)
        channel.on("bufferedamountlow", self.room.set)
        channel.on("close", self._stop)

    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name=f"gpubnb-direct-{self.channel.label}").start()

    def _from_browser(self, message: bytes | str) -> None:
        with self.lock:
            if self.early is not None:  # the local channel is still opening
                if len(self.early) < 64:
                    self.early.append(message)
                return
        self._to_space(message)

    def _to_space(self, message: bytes | str) -> None:
        try:
            assert self.space is not None
            self.space.send_binary(message.encode() if isinstance(message, str) else message)
        except Exception:
            self._stop()

    def _to_browser(self, data: bytes) -> None:
        if self.closed or self.channel.readyState != "open":
            return
        for start in range(0, len(data), MESSAGE_BYTES):
            self.channel.send(data[start:start + MESSAGE_BYTES])
        if self.channel.bufferedAmount > MAX_WAITING_BYTES:
            self.room.clear()

    def _stop(self) -> None:
        self.closed = True
        self.room.set()
        if self.space is not None:
            try:
                self.space.close()
            except Exception:
                pass

    def _run(self) -> None:
        try:
            address = f"127.0.0.1:{self.port}"
            self.space = websocket.create_connection(f"ws://{address}/websockify?token={self.channel.label}",
                                                     origin=f"http://{address}", timeout=10, enable_multithread=True)
            self.space.settimeout(None)
            with self.lock:
                for message in self.early or []:
                    self._to_space(message)
                self.early = None
            while not self.closed:
                kind, data = self.space.recv_data()
                if kind == websocket.ABNF.OPCODE_CLOSE:
                    break
                self.used()
                self.loop.call_soon_threadsafe(self._to_browser, bytes(data))
                while not self.closed and not self.room.wait(1):
                    pass
        except Exception:
            pass
        finally:
            self._stop()
            self.loop.call_soon_threadsafe(self.channel.close)
