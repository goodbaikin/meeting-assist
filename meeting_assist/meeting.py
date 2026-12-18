"""Transcript of the current meeting and how much of it Hermes has received."""
import threading
import time


class Meeting:
    """A silence of `gap_s` or more starts a new meeting (and so a new Hermes session).

    Nothing counts as sent until `delivered()` confirms it, so a failed request
    resends the same lines, including the first-turn instructions.
    """

    def __init__(self, gap_s, clock=time.monotonic):
        self.gap_s = gap_s
        self.clock = clock
        self.lock = threading.Lock()
        self.gen = 0
        self.lines = []
        self.sent = 0
        self.primed = False
        self.last = None

    def add(self, line):
        """Append a line; returns True when it opened a new meeting."""
        with self.lock:
            now = self.clock()
            rotated = bool(self.lines) and now - self.last >= self.gap_s
            if rotated:
                self.gen += 1
                self.lines, self.sent, self.primed = [], 0, False
            self.lines.append(line)
            self.last = now
            return rotated

    def recent(self, n):
        with self.lock:
            return self.lines[-n:]

    def resend_all(self):
        """Hermes connection changed: the next request opens a new session with everything so far."""
        with self.lock:
            self.gen += 1
            self.sent, self.primed = 0, False

    def unsent(self):
        """(generation, end index, lines not yet delivered, whether this is the first turn)."""
        with self.lock:
            end = len(self.lines)
            return self.gen, end, self.lines[self.sent:end], not self.primed

    def delivered(self, gen, end):
        with self.lock:
            if gen == self.gen:  # a new meeting began meanwhile: its lines are still unsent
                self.sent, self.primed = end, True
