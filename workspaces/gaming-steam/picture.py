#!/usr/bin/env python3
"""The picture of the Gaming space as VP8 video, a royalty-free format (local port only).

Out: four bytes of length, one byte (1 = complete picture), four bytes of picture number, VP8 data.
In:  "a NUMBER" the page has shown this picture, "b KBIT" the wanted flow, 0 to follow the link.
"""
import asyncio
import os
import time

import gi

gi.require_version("Gst", "1.0")
gi.require_version("GstApp", "1.0")
from gi.repository import Gst, GstApp  # noqa: E402,F401  GstApp adds try_pull_sample

from gpubnb_flow import START, Flow  # noqa: E402

FPS = int(os.environ.get("GPUBNB_FPS", "60"))
CALM_FPS, SMOOTH_KBIT = 30, 2500  # a narrow link shows fewer, cleaner pictures
MIN_KBIT, MAX_KBIT = 300, 15000
MAX_WAITING = 24  # pictures sent but not shown yet: beyond, older screens are skipped, never queued


class Viewer:
    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader, self.writer = reader, writer
        self.sent = self.shown = 0
        self.free = asyncio.Event()
        self.flow, self.automatic, self.kbit = Flow(), True, START
        self.sent_at: dict[int, float] = {}
        # The queue before the encoder keeps only the newest screen, so a slow link loses pictures, not time.
        self.pipeline = Gst.parse_launch(
            f"ximagesrc use-damage=false show-pointer=true ! video/x-raw,framerate={FPS}/1 ! videorate name=pace drop-only=true max-rate={CALM_FPS} ! queue leaky=downstream max-size-buffers=1 "
            f"! videoconvert n-threads=2 ! video/x-raw,format=I420 ! vp8enc name=coder deadline=1 cpu-used=16 threads=2 end-usage=cbr "
            f"target-bitrate={START * 1000} lag-in-frames=0 keyframe-max-dist=900 min-quantizer=4 max-quantizer=60 "
            "buffer-size=400 buffer-initial-size=200 buffer-optimal-size=300 static-threshold=100 "
            "! appsink name=out sync=false max-buffers=1 drop=false")
        self.coder, self.out = self.pipeline.get_by_name("coder"), self.pipeline.get_by_name("out")
        self.pace = self.pipeline.get_by_name("pace")

    def set_flow(self, kbit: int) -> None:
        kbit = max(MIN_KBIT, min(MAX_KBIT, kbit))
        if kbit != self.kbit:
            self.kbit = kbit
            self.coder.set_property("target-bitrate", kbit * 1000)
            self.pace.set_property("max-rate", FPS if kbit >= SMOOTH_KBIT else min(FPS, CALM_FPS))

    async def listen(self) -> None:
        while line := await self.reader.readline():
            kind, _, value = line.strip().partition(b" ")
            if not value.isdigit() or len(value) > 10:
                continue
            if kind == b"a":
                self.shown = max(self.shown, min(int(value), self.sent))
                now, sent_at = time.monotonic(), self.sent_at.pop(int(value), None)
                if sent_at is not None:
                    kbit = self.flow.shown(now - sent_at, now)
                    if self.automatic:
                        self.set_flow(kbit)
                for old in [number for number in self.sent_at if number < self.shown]:
                    del self.sent_at[old]
                self.free.set()
            elif kind == b"b":
                self.automatic = int(value) == 0
                self.set_flow(int(value) or self.flow.kbit)

    async def send(self) -> None:
        self.pipeline.set_state(Gst.State.PLAYING)
        while True:
            while self.sent - self.shown >= MAX_WAITING:
                self.free.clear()
                await self.free.wait()
            sample = await asyncio.to_thread(self.out.try_pull_sample, Gst.SECOND)
            if sample is None:
                if self.out.is_eos() or self.pipeline.get_state(0)[1] != Gst.State.PLAYING:
                    raise RuntimeError("picture_stopped")
                continue
            data = sample.get_buffer()
            whole = not data.has_flags(Gst.BufferFlags.DELTA_UNIT)
            body = data.extract_dup(0, data.get_size())
            self.sent += 1
            self.sent_at[self.sent] = time.monotonic()
            self.writer.write((len(body) + 5).to_bytes(4, "big") + bytes([whole]) + self.sent.to_bytes(4, "big") + body)
            await self.writer.drain()


async def view(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    viewer = Viewer(reader, writer)
    tasks = [asyncio.create_task(viewer.listen()), asyncio.create_task(viewer.send())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        viewer.pipeline.set_state(Gst.State.NULL)
        writer.close()


async def main() -> None:
    Gst.init(None)
    async with await asyncio.start_server(view, "127.0.0.1", 5904, limit=1024) as server:
        await server.serve_forever()


asyncio.run(main())
