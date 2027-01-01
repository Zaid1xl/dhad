"""What both live modes share: following a window, looking at it often, and reading it only when it
changed."""

import asyncio
import time
from collections import deque
from collections.abc import Callable

from . import windows

NO_PICTURE_SECONDS = 4.0
SOON_SECONDS = 0.04  # the next look, while a new text is not certain yet

Emit = Callable[[dict], None]


class Watch:
    poll = 0.15  # seconds between two looks
    rest = 1 / 2  # of the time it worked, so the game keeps its processor time

    def __init__(self, window: windows.Window, capture, emit: Emit):
        self.window = window
        self.paused = False
        self.problem: dict | None = None
        self.place: dict | None = None
        self.timings: deque[dict] = deque(maxlen=100)  # milliseconds, newest last
        self._capture = capture
        self._emit = emit
        self._force = False
        self._busy = False

    # Each mode fills these in

    async def _look(self, image, at: float, force: bool) -> bool:
        """`at` is when the picture arrived. Returns True to look again soon."""
        raise NotImplementedError

    def _reset(self) -> None:
        """Drops everything on screen or on its way there."""
        raise NotImplementedError

    # Controls

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self._reset()

    def force(self) -> None:
        self._force = True

    def settings_changed(self) -> None:
        """Another engine, game or glossary may answer from now on."""

    # Loop

    async def run(self) -> None:
        """Returns when the window closes."""
        started = time.monotonic()
        try:
            while windows.exists(self.window.hwnd) and not self._capture.closed:
                tick, soon = time.monotonic(), False
                self._follow_window()
                image, at = self._capture.image, self._capture.at
                if image is None:
                    if tick - started > NO_PICTURE_SECONDS:
                        self._report({"code": "no_picture", "message": ""})
                elif self._force or not self.paused:
                    if self.problem and self.problem["code"] == "no_picture":
                        self._report(None)
                    force, self._force = self._force, False
                    soon = await self._look(image, at, force)
                spent = time.monotonic() - tick
                await asyncio.sleep(max((SOON_SECONDS if soon else self.poll) - spent, spent * self.rest, 0.01))
        finally:
            self._reset()
            self._capture.stop()

    def _follow_window(self) -> None:
        hwnd = self.window.hwnd
        visible = windows.on_screen(hwnd)
        rect = windows.client_rect(hwnd) if visible else (self.place or {}).get("rect")
        place = {"type": "place", "rect": rect, "visible": visible}
        if place != self.place:
            self.place = place
            self._emit(place)

    def _set_busy(self, busy: bool) -> None:
        if busy != self._busy:
            self._busy = busy
            self._emit({"type": "busy", "on": busy})

    def _report(self, problem: dict | None, always: bool = False) -> None:
        if always or problem != self.problem:
            self.problem = problem
            self._emit({"type": "changed"})

    def _time(self, seen: float, asked: float) -> None:
        """seen: when the picture with this text arrived. asked: when its translation began."""
        now = time.monotonic()
        self.timings.append(
            {
                "read": round((asked - seen) * 1000),
                "translate": round((now - asked) * 1000),
                "total": round((now - seen) * 1000),
            }
        )


def problem_of(error: Exception) -> dict:
    return {"code": getattr(error, "code", "unknown"), "message": str(error)}
