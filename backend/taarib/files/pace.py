"""How long a batch will take. Strings differ too much in length to be counted, so letters are."""

import time
from collections import deque

WINDOW = 25  # strings
ENOUGH = 5  # fewer say nothing about the speed


class Pace:
    def __init__(self, letters: int, clock=time.monotonic):
        """`letters` is everything the engine still has to translate."""
        self._left = letters
        self._clock = clock
        self._before = clock()  # when the string before the first one in `_last` was done
        self._last: deque[tuple[float, int]] = deque()

    def add(self, letters: int) -> None:
        """One more string was answered."""
        self._left = max(0, self._left - letters)
        self._last.append((self._clock(), letters))
        if len(self._last) > WINDOW:
            self._before = self._last.popleft()[0]

    def seconds_left(self) -> int | None:
        """From the speed of the last strings. None until there are enough of them."""
        if not self._left:
            return 0
        # Strings of one request are done at the same moment. Those that came with the one before the
        # window took their time before it, so they say nothing about the time in it.
        done = sum(n for at, n in self._last if at > self._before + 0.05)
        spent = self._clock() - self._before
        if len(self._last) < ENOUGH or not done or spent <= 0:
            return None
        return round(self._left / (done / spent))
