"""How many kbit/s of picture the link can take, learned from how late each picture is shown."""
LEAST, MOST, START = 400, 16000, 4000
STEP_SECONDS = 0.5


class Flow:
    def __init__(self) -> None:
        self.kbit = START
        self.best = float("inf")  # the shortest trip seen: what the distance alone costs
        self.late = 0.0
        self.changed_at = 0.0

    def shown(self, trip: float, now: float) -> int:
        """trip: seconds from sending a picture to learning that it was shown."""
        self.best = min(self.best * 1.0005, trip)  # forgets slowly, for a link that changes
        self.late += (trip - self.best - self.late) * 0.3
        if now - self.changed_at < STEP_SECONDS:
            return self.kbit
        self.changed_at = now
        if self.late > 0.12:  # pictures wait on the link: less at once, and let it empty
            self.kbit = max(LEAST, int(self.kbit * (0.6 if self.late > 0.35 else 0.8)))
        elif self.late < 0.06:
            self.kbit = min(MOST, self.kbit + max(100, self.kbit // (6 if self.late < 0.03 else 12)))
        return self.kbit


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
