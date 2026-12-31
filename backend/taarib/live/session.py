"""One live run: watch a region, read it when it changes, translate it when the text changes."""

import asyncio
import time
from collections.abc import Awaitable, Callable

from . import diff, ocr, windows
from .capture import Region
from .context import ContextMemory

TICK_SECONDS = 0.15
NO_PICTURE_SECONDS = 4.0
MAX_WAITING = 3  # replies awaited at once. Beyond that the oldest line is no longer worth showing

# translate(text, history, force) -> one result from translator.translate
Translate = Callable[[str, list[dict], bool], Awaitable[dict]]
Emit = Callable[[dict], None]


def read_subtitle(image) -> tuple[str, Region | None]:
    lines = ocr.read(image)
    return ocr.subtitle(lines), ocr.bounds(lines, image)


def reading_time(text: str) -> float:
    """How long a translation stays up at least, even if the original has already gone."""
    return min(7.0, max(2.0, 1.2 + 0.06 * len(text)))


class Session:
    def __init__(
        self,
        window: windows.Window,
        region: Region,
        capture,
        translate: Translate,
        memory: ContextMemory,
        emit: Emit,
        read=read_subtitle,
    ):
        self.window = window
        self.region = region
        self.paused = False
        self.problem: dict | None = None
        self._capture = capture
        self._translate = translate
        self._memory = memory
        self._emit = emit
        self._read = read
        self._tracker = diff.Tracker()
        self._force = False
        self._jobs: dict[int, asyncio.Task] = {}
        self._newest = 0  # number of the latest subtitle
        self._shown = 0  # number of the one on screen
        self._shown_until = 0.0
        self._gone = True  # the original of the shown line has left the screen
        self.place: dict | None = None

    # Controls

    def set_paused(self, paused: bool) -> None:
        self.paused = paused
        self._tracker = diff.Tracker()
        if paused:
            self._cancel()
            self._hide()

    def force(self) -> None:
        self._force = True

    # Loop

    async def run(self) -> None:
        """Returns when the window closes."""
        loop = asyncio.get_running_loop()
        started = time.monotonic()
        seen = text = box = None
        try:
            while windows.exists(self.window.hwnd) and not self._capture.closed:
                tick = time.monotonic()
                self._follow_window()
                image = self._capture.image
                if image is None:
                    waiting = tick - started > NO_PICTURE_SECONDS
                    if waiting:
                        self._report({"code": "no_picture", "message": ""})
                elif self._force or not self.paused:
                    if self.problem and self.problem["code"] == "no_picture":
                        self._report(None)
                    force, self._force = self._force, False
                    mark = await asyncio.to_thread(diff.fingerprint, image)
                    if force or text is None or diff.picture_changed(seen, mark):
                        text, box = await loop.run_in_executor(ocr.WORKER, self._read, image)
                        seen = mark
                    now = time.monotonic()
                    if force:
                        self._tracker.accept(text)
                        if text:
                            self._begin(text, box, force=True)
                    elif not self.paused:
                        self._advance(self._tracker.feed(text, now), box)
                if self._shown and self._gone and time.monotonic() >= self._shown_until:
                    self._hide()
                # Rests at least as long as it worked, so the game keeps its processor time.
                spent = time.monotonic() - tick
                await asyncio.sleep(max(TICK_SECONDS - spent, spent, 0.02))
        finally:
            self._cancel()
            self._capture.stop()

    def _advance(self, change: str | None, box: Region | None) -> None:
        if change is None:
            return
        self._gone = True
        if change:
            self._begin(change, box, force=False)

    def _follow_window(self) -> None:
        hwnd = self.window.hwnd
        visible = windows.on_screen(hwnd)
        rect = windows.client_rect(hwnd) if visible else (self.place or {}).get("rect")
        place = {"type": "place", "rect": rect, "visible": visible}
        if place != self.place:
            self.place = place
            self._emit(place)

    # Translating

    def _begin(self, text: str, box: Region | None, force: bool) -> None:
        self._newest = self._memory.number()
        while len(self._jobs) >= MAX_WAITING:
            self._jobs.pop(min(self._jobs)).cancel()
        number = self._newest
        self._jobs[number] = asyncio.create_task(self._job(number, text, box, force))
        self._emit({"type": "busy", "on": True})

    async def _job(self, number: int, text: str, box: Region | None, force: bool) -> None:
        try:
            result = await self._translate(text, self._memory.before(text), force)
        except asyncio.CancelledError:
            raise
        except Exception as error:
            code = getattr(error, "code", "unknown")
            result = {"text": text, "status": "error", "error": {"code": code, "message": str(error)}}
        self._jobs.pop(number, None)
        if not self._jobs:
            self._emit({"type": "busy", "on": False})
        if result["status"] == "skipped":  # nothing to translate, such as "100%"
            return
        problem = result["error"]
        if not problem:
            self._memory.add(number, text, result["text"])
        self._report(problem, always=True)
        if number < self._shown:
            return
        self._shown = number
        self._shown_until = time.monotonic() + reading_time(result["text"])
        self._gone = number != self._newest or not diff.same_text(self._tracker.current, text)
        self._emit(
            {
                "type": "line",
                "text": "" if problem else result["text"],
                "source": text,
                "box": self._in_window(box),
                "error": problem and problem["code"],
            }
        )

    def _in_window(self, box: Region | None) -> Region:
        """From fractions of the region to fractions of the whole window."""
        x, y, w, h = self.region
        bx, by, bw, bh = box or (0, 0, 1, 1)
        return x + bx * w, y + by * h, bw * w, bh * h

    def _report(self, problem: dict | None, always: bool = False) -> None:
        if always or problem != self.problem:
            self.problem = problem
            self._emit({"type": "changed"})

    def _hide(self) -> None:
        self._shown = 0
        self._emit({"type": "clear"})

    def _cancel(self) -> None:
        for job in self._jobs.values():
            job.cancel()
        self._jobs.clear()
        self._emit({"type": "busy", "on": False})
