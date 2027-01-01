"""Region mode: watch the subtitle box and always show the translation of the line that is on screen
now. A line that has gone is dropped wherever it is: being read, being translated or on screen."""

import asyncio
import time
from collections.abc import Awaitable, Callable

from . import diff, ocr, windows
from .context import ContextMemory
from .diff import Region
from .watch import Emit, Watch, problem_of

# translate(text, history, force) -> one result from translator.translate
Translate = Callable[[str, list[dict], bool], Awaitable[dict]]


def read_subtitle(image) -> tuple[str, Region | None]:
    lines = ocr.read(image, ocr.STRIP_SIDE)
    return ocr.subtitle(lines), ocr.bounds(lines, image)


class Session(Watch):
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
        super().__init__(window, capture, emit)
        self.region = region
        self._translate = translate
        self._memory = memory
        self._read = read
        self._clear_reading()
        self._job: asyncio.Task | None = None
        self._newest = 0  # number of the line on screen. Nothing older may be shown
        self._text_shown = ""
        self._shown: tuple | None = None  # the picture and the box of the translated line

    def _clear_reading(self) -> None:
        self._tracker = diff.Tracker()
        self._seen = None  # fingerprint of the picture that was read last
        self._text, self._box = "", None
        self._first = 0.0  # when the text being read first appeared

    async def _look(self, image, at: float, force: bool) -> bool:
        mark = await asyncio.to_thread(diff.fingerprint, image)
        moved = self._seen is None or diff.picture_changed(self._seen, mark)
        if moved or force:
            before = self._text
            text, box = await asyncio.get_running_loop().run_in_executor(ocr.WORKER, self._read, image)
            self._seen, self._text, self._box = mark, text, box
            if not diff.same_text(before, text) and not diff.continues(before, text):
                self._first = at
        if force:
            self._tracker.accept(self._text)
            if self._text:
                self._begin(self._text, self._box, force=True)
            return False
        if self.paused:
            return False

        # Reading took a moment. If the newest picture is still the same, nobody is typing.
        newest = self._capture.image
        still = newest is image or diff.settled(mark, diff.fingerprint(newest), self._box or (0, 0, 1, 1), 0.3)
        change = self._tracker.feed(self._text, time.monotonic(), still, at)
        if change:
            self._begin(change, self._box, force=False)
        elif change == "" or (self._tracker.unsure and self._left(mark)):
            self._drop()
        return self._tracker.unsure

    def _left(self, mark) -> bool:
        """The line on screen, or on its way there, is no longer what the game shows. A longer
        version of it is, and so is a misread one: its picture is still there."""
        if diff.continues(self._tracker.current, self._text):
            return False
        return self._shown is None or not diff.alike(self._shown[0], mark, self._shown[1])

    # Translating

    def _begin(self, text: str, box: Region | None, force: bool) -> None:
        if self._job:
            self._job.cancel()
        self._newest = self._memory.number()
        if not diff.continues(self._text_shown, text):
            self._emit({"type": "clear"})  # the previous line must not wait for this one's translation
        self._text_shown = text
        self._shown = (self._seen, box or (0, 0, 1, 1))
        self._job = asyncio.create_task(self._work(self._newest, text, box, force, self._first))
        self._set_busy(True)

    async def _work(self, number: int, text: str, box: Region | None, force: bool, seen: float) -> None:
        asked = time.monotonic()
        try:
            result = await self._translate(text, self._memory.before(text), force)
        except Exception as error:
            result = {"text": text, "status": "error", "error": problem_of(error)}
        if number != self._newest:
            return  # an engine that could not be interrupted
        self._job = None
        self._set_busy(False)
        if result["status"] == "skipped":  # nothing to translate, such as "100%"
            self._emit({"type": "clear"})
            return
        problem = result["error"]
        if not problem:
            self._memory.add(number, text, result["text"])
        self._emit(
            {
                "type": "line",
                "text": "" if problem else result["text"],
                "source": text,
                "box": self._in_window(box),
                "error": problem and problem["code"],
            }
        )
        self._time(seen, asked)
        self._report(problem, always=True)

    def _in_window(self, box: Region | None) -> Region:
        """From fractions of the region to fractions of the whole window."""
        x, y, w, h = self.region
        bx, by, bw, bh = box or (0, 0, 1, 1)
        return x + bx * w, y + by * h, bw * w, bh * h

    def _drop(self) -> None:
        """Takes the line off the screen and stops its translation."""
        self._tracker.current = ""
        if self._job:
            self._job.cancel()
            self._job = None
        if self._newest:
            self._newest = 0
            self._emit({"type": "clear"})
        self._shown, self._text_shown = None, ""
        self._set_busy(False)

    def _reset(self) -> None:
        self._drop()
        self._clear_reading()
