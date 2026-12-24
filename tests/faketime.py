# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""A clock for tests of how long something waits. With the real one, a busy
machine that is a moment late looks like a page that has gone quiet."""
import time


class FakeTime:
    """In place of a module's ``time``: a clock that only moves when the
    module sleeps. ``jumps`` maps a poll number to extra seconds the clock
    leaps by during that sleep (the computer was asleep). A test acts as the
    page or the browser with ``on_poll``, called after each sleep, and
    ``at``, [(seconds after the start, what to do then)]."""

    def __init__(self, jumps=None, on_poll=None, at=()):
        self.start = self.now = 1000.0
        self.polls, self.jumps, self.on_poll = 0, jumps or {}, on_poll
        self.at = sorted(at, key=lambda item: item[0])

    @property
    def passed(self):
        return self.now - self.start

    def monotonic(self):
        return self.now

    def sleep(self, seconds):
        self.polls += 1
        end = self.now + seconds + self.jumps.get(self.polls, 0)
        while self.at and self.start + self.at[0][0] <= end:
            when, action = self.at.pop(0)
            self.now = self.start + when
            action()
        self.now = end
        if self.on_poll:
            self.on_poll(self)

    def __getattr__(self, name):
        return getattr(time, name)
