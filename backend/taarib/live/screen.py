"""Full screen mode: keep an Arabic label on every English text in the window, and take each one away
as soon as its text goes."""

import asyncio
import re
import time
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import partial
from itertools import count

from . import diff, ocr, windows
from .diff import Region
from .ocr import Text
from .watch import Emit, Watch, problem_of

# translate(texts, force, cached_only) -> one result per text, or None where nothing is saved yet
TranslateAll = Callable[[list[str], bool, bool], Awaitable[list[dict | None]]]

FINGERPRINT_WIDTH = 960  # finer than for a strip: a word is small on a whole screen
MAX_BLOCKS = 80
PARALLEL = 3
REST_SECONDS = 5.0  # after an engine error that would hit every text
REMEMBERED = 3000
_LINE_ERRORS = ("tags", "foreign", "no_reply", "bad_output", "refusal", "truncated", "gibberish")
_NUMBER = re.compile(r"\d+(?:[.,:]\d+)*")


@dataclass
class Label:
    """One text on screen."""

    id: int
    text: str
    box: Region
    line_height: float
    seen: float  # when the picture it first appeared in arrived
    mark: object  # fingerprint of the picture it was last read in
    sure: bool = False
    missed: bool = False
    asked: float = 0.0
    arabic: str | None = None  # "" when there is nothing to show
    task: asyncio.Task | None = field(default=None, repr=False)


class ScreenSession(Watch):
    poll = 0.25
    rest = 1 / 3

    def __init__(
        self,
        window: windows.Window,
        capture,
        translate: TranslateAll,
        chunk_size: Callable[[], int],
        emit: Emit,
        read=ocr.read,
        reread=ocr.reread,
    ):
        super().__init__(window, capture, emit)
        self._translate = translate
        self._chunk_size = chunk_size
        self._read, self._reread = read, reread
        self._ids = count(1)
        self._memory: OrderedDict[str, str] = OrderedDict()  # English -> Arabic, shown in no time
        self._shapes: set[str] = set()  # texts with their numbers left out
        self._gate = asyncio.Semaphore(PARALLEL)
        self._rest_until = 0.0
        self._sent: list[dict] = []
        self._clear_reading()

    def _clear_reading(self) -> None:
        self._seen = None
        self._lines: list[Text] = []
        self._labels: list[Label] = []

    def settings_changed(self) -> None:
        self._memory.clear()
        self._rest_until = 0.0

    async def _look(self, image, at: float, force: bool) -> bool:
        mark = await asyncio.to_thread(diff.fingerprint, image, FINGERPRINT_WIDTH)
        area = diff.changed_area(self._seen, mark) or _around(n.box for n in self._labels if n.missed)
        if area:
            # Before anything is read: what clearly left the screen takes its label along.
            self._remove([n for n in self._labels if not diff.alike(n.mark, mark, n.box)])
            if self._seen is None:
                work = (self._read, image, ocr.SCREEN_SIDE)
            else:
                work = (self._reread, image, self._lines, area, partial(self._same, self._seen, mark, image.shape))
            self._lines = await asyncio.get_running_loop().run_in_executor(ocr.WORKER, *work)
            self._seen = mark
            self._match(image, mark, at)
        if self.paused and not force:
            return False

        newest = self._capture.image
        now_mark = mark if newest is image else diff.fingerprint(newest, FINGERPRINT_WIDTH)
        for label in self._labels:
            if not label.sure and time.monotonic() - label.seen >= diff.patience(label.text):
                label.sure = diff.settled(mark, now_mark, label.box, label.line_height)
        await self._fill(force)
        return any(not n.sure or n.missed for n in self._labels)

    @staticmethod
    def _same(old, new, shape, line: Text) -> bool:
        height, width = shape[:2]
        box = (line.x0 / width, line.y0 / height, (line.x1 - line.x0) / width, (line.y1 - line.y0) / height)
        return diff.settled(old, new, box, 0)

    # What is on screen

    def _match(self, image, mark, at: float) -> None:
        """Pairs what was read now with the labels there are, so that a text keeps its label."""
        height, width = image.shape[:2]
        old, now, gone = list(self._labels), [], []
        for block in ocr.blocks(self._lines)[:MAX_BLOCKS]:
            if sum(ch.isascii() and ch.isalpha() for ch in block.text) < 2:
                continue  # numbers, and button prompts such as "E"
            box = (block.x0 / width, block.y0 / height, (block.x1 - block.x0) / width, (block.y1 - block.y0) / height)  # fmt: skip
            label = next((n for n in old if _near(n.box, box) and diff.same_text(n.text, block.text)), None)
            if label:
                old.remove(label)
                label.sure = True  # read twice
                label.missed = False
                label.mark = mark
                if not _same_box(label.box, box):
                    label.box, label.line_height = box, block.height / height
            else:
                label = Label(next(self._ids), block.text, box, block.height / height, at, mark)
            now.append(label)
        # One missed reading is not the end of a text whose picture is still there, unless another
        # text now has its place.
        for label in old:
            replaced = any(_overlap(label.box, n.box) for n in now)
            # (sure: a half typed line is not worth keeping)
            if label.sure and not label.missed and not replaced and diff.alike(label.mark, mark, label.box):
                label.missed = True
                now.append(label)
            else:
                gone.append(label)
        self._labels = now
        self._let_go(gone)
        self._show()

    def _remove(self, gone: list[Label]) -> None:
        if gone:
            self._labels = [n for n in self._labels if n not in gone]
            self._let_go(gone)
            self._show()

    def _let_go(self, gone: list[Label]) -> None:
        """Stops translations that nothing on screen waits for any more."""
        for task in {n.task for n in gone if n.task} - {n.task for n in self._labels}:
            task.cancel()
        self._update_busy()

    # Translating

    async def _fill(self, force: bool) -> None:
        """Shows what is known at once, and asks the engine only for texts it has never seen."""
        if force:
            old = self._labels
            self._labels = []
            self._let_go(old)
            self._labels = old
            for label in old:
                label.task = label.arabic = None
            self._rest_until = 0.0
        waiting = [n for n in self._labels if n.sure and n.arabic is None and not n.task]
        if not waiting or time.monotonic() < self._rest_until:
            return
        for label in waiting:
            label.asked = time.monotonic()
        if not force:
            waiting = self._recall(waiting)
            texts = list(dict.fromkeys(self._wanted(n.text) for n in waiting))
            if texts:
                for text, saved in zip(texts, await self._translate(texts, False, True)):
                    if saved:
                        self._remember(text, saved)
                waiting = self._recall(waiting)
            self._show()

        wanted: dict[str, list[Label]] = {}
        for label in waiting:
            wanted.setdefault(self._wanted(label.text), []).append(label)
        for label in waiting:
            self._shapes.add(_shape(label.text))
        size, texts = self._chunk_size(), list(wanted)
        for at in range(0, len(texts), size):
            part = texts[at : at + size]
            labels = [n for text in part for n in wanted[text]]
            task = asyncio.create_task(self._work(part, force))
            for label in labels:
                label.task = task
        self._update_busy()

    async def _work(self, texts: list[str], force: bool) -> None:
        task = asyncio.current_task()
        try:
            async with self._gate:
                if not any(n.task is task for n in self._labels):
                    return
                results = await self._translate(texts, force, False)
        except Exception as error:
            results = [{"text": t, "status": "error", "error": problem_of(error)} for t in texts]
        problem = next((r["error"] for r in results if r["error"]), None)
        if problem and problem["code"] not in _LINE_ERRORS:
            self._rest_until = time.monotonic() + REST_SECONDS
        for text, result in zip(texts, results):
            if not result["error"]:
                self._remember(text, result)
        mine = [n for n in self._labels if n.task is task]
        for label in self._recall(mine):
            # A text the engine cannot do keeps its English. After a wider error it is asked again.
            label.arabic = "" if time.monotonic() >= self._rest_until else None
        for label in mine:
            label.task = None
        self._update_busy()
        self._show(problem and problem["code"])
        self._report(problem)

    def _wanted(self, text: str) -> str:
        """A counter such as "Ammo 12" would need the engine for every number. Once the same words
        came with other numbers, the numbers are left out and put back into the Arabic."""
        shape = _shape(text)
        return shape if shape != text and shape in self._shapes else text

    def _remember(self, text: str, result: dict) -> None:
        self._memory[text] = "" if result["status"] == "skipped" else result["text"]
        while len(self._memory) > REMEMBERED:
            self._memory.popitem(last=False)

    def _recall(self, labels: list[Label]) -> list[Label]:
        """Fills in what is known. Returns the labels that are not."""
        unknown = []
        for label in labels:
            shape = _shape(label.text)
            for key in (label.text, shape):
                if (arabic := self._memory.get(key)) is not None:
                    self._memory.move_to_end(key)
                    numbers = _NUMBER.findall(label.text) if key == shape != label.text else []
                    label.arabic = _with_numbers(arabic, numbers)
                    label.task = None
                    if arabic:
                        self._time(label.seen, label.asked)
                    break
            else:
                unknown.append(label)
        return unknown

    # Telling the overlay

    def _show(self, error: str | None = None) -> None:
        labels = [
            {"id": n.id, "text": n.arabic, "source": n.text, "box": n.box, "line_height": n.line_height}
            for n in self._labels
            if n.arabic
        ]
        if labels != self._sent or error:
            self._sent = labels
            self._emit({"type": "labels", "labels": labels, "error": error})

    def _update_busy(self) -> None:
        tasks = {n.task for n in self._labels if n.task}
        self._set_busy(bool(tasks))

    def _reset(self) -> None:
        gone = self._labels
        self._clear_reading()
        self._let_go(gone)
        self._show()


def _shape(text: str) -> str:
    numbers = count()
    return _NUMBER.sub(lambda _: f"{{{next(numbers)}}}", text) if "{" not in text else text


def _with_numbers(arabic: str, numbers: list[str]) -> str:
    return re.sub(r"\{(\d+)\}", lambda m: numbers[int(m[1])], arabic) if numbers else arabic


def _around(boxes) -> Region | None:
    """One box around several."""
    boxes = list(boxes)
    if not boxes:
        return None
    x, y = min(b[0] for b in boxes), min(b[1] for b in boxes)
    return x, y, max(b[0] + b[2] for b in boxes) - x, max(b[1] + b[3] for b in boxes) - y


def _near(a: Region, b: Region) -> bool:
    """The same place, give or take a scrolling list."""
    return abs(a[0] - b[0]) < 0.04 and abs(a[1] - b[1]) < 0.06


def _same_box(a: Region, b: Region) -> bool:
    """Readings differ by a pixel or two, which would make a label tremble."""
    return all(abs(p - q) < 0.006 for p, q in zip(a, b))


def _overlap(a: Region, b: Region) -> bool:
    return a[0] < b[0] + b[2] and b[0] < a[0] + a[2] and a[1] < b[1] + b[3] and b[1] < a[1] + a[3]
