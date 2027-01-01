"""How many kbit/s of picture the link can take, learned from how late each picture is shown."""
import time
from collections import deque

LEAST, MOST, START = 400, 12000, 1500
STEP_SECONDS = 0.25
# Keys and mouse share the link with the pictures: every picture in line makes them wait too.
LATE, ON_TIME, VERY_LATE = 0.03, 0.015, 0.3
LONGEST_LINE = 0.1  # the video coder takes a second to obey a lower flow: until then, screens are skipped
# A phone gives its pictures in bunches, every 100 to 200 ms: most come late although the link is far from full.
# A full link delays them all, so the quickest picture of this last moment tells the two apart.
BUNCH_SECONDS = 0.25
SETTLE_SECONDS = 0.6  # a lower flow needs this long to show in the trips


class Flow:
    def __init__(self) -> None:
        self.kbit, self.most = START, MOST
        self.best = float("inf")  # the shortest trip seen: what the distance alone costs
        self.late = 0.0
        self.trips: deque[tuple[float, float]] = deque()
        self.changed_at = self.lowered_at = float("-inf")
        self.full = float("inf")  # the flow that filled the link last time: approached slowly

    def shown(self, trip: float, now: float) -> int:
        """trip: seconds from sending a picture to learning that it was shown."""
        self.best = min(self.best * 1.0005, trip)  # forgets slowly, for a link that changes
        self.trips.append((now, trip))
        while now - self.trips[0][0] > BUNCH_SECONDS:
            self.trips.popleft()
        self.late += (min(one for _, one in self.trips) - self.best - self.late) * 0.3
        if now - self.changed_at < STEP_SECONDS:
            return self.kbit
        self.changed_at = now
        if self.late > VERY_LATE:  # a blockage says nothing about what the link carries: come back fast
            self.full, self.lowered_at = float("inf"), now
            self.kbit = max(LEAST, int(self.kbit * 0.6))
        elif self.late > LATE:
            if now - self.lowered_at > SETTLE_SECONDS:
                self.full, self.lowered_at = self.kbit, now
                self.kbit = max(LEAST, int(self.kbit * 0.9))
        elif self.late < ON_TIME:
            growth = 0.12 if self.full == float("inf") else 0.05
            if self.kbit > self.full * 0.88:  # slowly near the last limit, then faster: it may have moved
                growth = min(0.05, 0.006 * (1 + ((now - self.lowered_at) / 4) ** 2))
            self.kbit = min(self.most, int(self.kbit + max(20 if growth < 0.02 else 60, self.kbit * growth)))
        return self.kbit

    def choose(self, kbit: int) -> int:
        """The renter's own choice is the most to send, never a flow to force into a full link. 0: no choice."""
        self.most = max(LEAST, kbit or MOST)
        self.kbit = min(self.kbit, self.most)
        return self.kbit

    def crowded(self, waited: float) -> bool:
        """waited: seconds since the oldest picture not shown yet has left."""
        return waited > self.best + LONGEST_LINE


class Still:
    """Which screens are worth sending: a new one at once; one that stays gets sharper for two seconds, then rests."""

    def __init__(self) -> None:
        self.changed_at = self.sent_at = float("-inf")

    def send(self, changed: bool, now: float) -> bool:
        if changed:
            self.changed_at = now
        still = now - self.changed_at
        if changed or (still > 0.1 and now - self.sent_at >= (0.06 if still < 2 else 1)):
            self.sent_at = now
            return True
        return False


class Effort:
    """Whether VP9 costs this processor too much: a busy computer then shows more pictures with VP8."""
    HEAVY, SECONDS, REST = 0.022, 5, 120  # a picture above 22 ms for five seconds; VP9 is tried again after two minutes

    def __init__(self) -> None:
        self.mean, self.heavy_since, self.until = 0.0, None, float("-inf")

    def took(self, seconds: float, now: float) -> None:
        self.mean += (seconds - self.mean) * 0.05
        if self.mean < self.HEAVY:
            self.heavy_since = None
        elif self.heavy_since is None:
            self.heavy_since = now
        elif now - self.heavy_since > self.SECONDS:
            self.mean, self.heavy_since, self.until = 0.0, None, now + self.REST

    @property
    def too_much(self) -> bool:
        return time.monotonic() < self.until
