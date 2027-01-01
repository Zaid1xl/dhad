"""Decides whether anything new is on screen, first by picture and then by text."""

import re
from difflib import SequenceMatcher

import cv2
import numpy as np

Region = tuple[float, float, float, float]  # x, y, width, height as fractions of a picture

_WIDTH = 480
_TILE = 16
_TILE_CHANGE = 6.0  # mean brightness change, of 255, that counts as new content

# How long text must hold still before it is worth translating. A game that types text out changes
# faster than this. A sentence that has its full stop needs less proof than one that may go on.
SETTLE_SECONDS = 0.08
UNFINISHED_SECONDS = 0.2
GONE_SECONDS = 0.1
_ALIKE = 0.55  # correlation. The same words over a moving scene stay well above, other words below
_STROKE_CHANGE = 15.0  # like _TILE_CHANGE, for sharp edges only


def fingerprint(image: np.ndarray, width: int = _WIDTH) -> np.ndarray:
    """A small grey copy, cheap enough to make several times a second."""
    height, full = image.shape[:2]
    scale = min(1.0, width / full)
    size = (max(1, round(full * scale)), max(1, round(height * scale)))
    small = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def _tiles(old: np.ndarray, new: np.ndarray, least: float = _TILE_CHANGE) -> np.ndarray:
    delta = cv2.absdiff(old, new).astype(np.float32)
    height, width = delta.shape
    count = (max(1, -(-width // _TILE)), max(1, -(-height // _TILE)))
    return cv2.resize(delta, count, interpolation=cv2.INTER_AREA) > least


def picture_changed(old: np.ndarray | None, new: np.ndarray) -> bool:
    """Compares small tiles, so one new word counts but film grain and compression noise do not."""
    return old is None or old.shape != new.shape or bool(_tiles(old, new).any())


def changed_area(old: np.ndarray | None, new: np.ndarray) -> Region | None:
    """The part of the picture that is different, as fractions. None when nothing is."""
    if old is None or old.shape != new.shape:
        return 0.0, 0.0, 1.0, 1.0
    tiles = _tiles(old, new)
    if not tiles.any():
        return None
    rows, columns = np.flatnonzero(tiles.any(axis=1)), np.flatnonzero(tiles.any(axis=0))
    height, width = tiles.shape
    x, y = columns[0] / width, rows[0] / height
    return x, y, (columns[-1] + 1) / width - x, (rows[-1] + 1) / height - y


def cut(mark: np.ndarray, box: Region) -> np.ndarray:
    """The part of a fingerprint under a box given in fractions."""
    height, width = mark.shape
    x, y, w, h = box
    x0, y0 = min(int(x * width), width - 1), min(int(y * height), height - 1)
    return mark[y0 : max(y0 + 1, round((y + h) * height)), x0 : max(x0 + 1, round((x + w) * width))]


def alike(old: np.ndarray, new: np.ndarray, box: Region) -> bool:
    """Whether the text in this box still looks the same, even over a moving scene. Answers in
    microseconds, long before the text could be read again."""
    a, b = cut(old, box), cut(new, box)
    if a.shape != b.shape:
        return False
    if not picture_changed(a, b):
        return True
    return float(cv2.matchTemplate(b, a, cv2.TM_CCOEFF_NORMED)[0, 0]) >= _ALIKE


def settled(old: np.ndarray, new: np.ndarray, box: Region, line_height: float) -> bool:
    """Whether a text has stopped changing. Looks around it too, where a typed text would go on."""
    x, y, w, h = box
    side = 1.5 * line_height * old.shape[0] / old.shape[1]
    x0, y0 = max(0.0, x - side), max(0.0, y)
    around = (x0, y0, min(1.0, x + w + side) - x0, min(1.0, y + h + line_height) - y0)
    a, b = cut(old, around), cut(new, around)
    if a.shape != b.shape:
        return False
    # Letters have sharp edges. The light of a scene moving behind them does not.
    return not picture_changed(a, b) or not _tiles(_edges(a), _edges(b), _STROKE_CHANGE).any()


def _edges(mark: np.ndarray) -> np.ndarray:
    return cv2.convertScaleAbs(cv2.Laplacian(mark, cv2.CV_16S))


def _words(text: str) -> list[str]:
    # Letters that OCR swaps from one frame to the next count as equal.
    text = re.sub(r"[il|!]", "1", text.casefold()).replace("o", "0")
    return [w for w in (re.sub(r"[\W_]", "", word) for word in text.split()) if w]


def same_text(old: str, new: str) -> bool:
    """True when two readings differ only by OCR noise. "he" and "she", or 5 and 6, are different."""
    a, b = _words(old), _words(new)
    joined_a, joined_b = "".join(a), "".join(b)
    if joined_a == joined_b:
        return True
    if not a or not b or len(a) != len(b):
        return False
    if joined_b.startswith(joined_a):  # still being typed out
        return False
    pairs = [(x, y) for x, y in zip(a, b) if x != y]
    return len(pairs) * 4 <= len(a) and all(
        min(len(x), len(y)) >= 4
        and not any(re.search(r"[2-9]|^[01]+$", word) for word in (x, y))
        and SequenceMatcher(None, x, y).ratio() >= 0.75
        for x, y in pairs
    )


def continues(old: str, new: str) -> bool:
    """True when `new` is `old` with more words: the game is still typing the line out."""
    a, b = "".join(_words(old)), "".join(_words(new))
    return bool(a) and len(b) > len(a) and b.startswith(a)


def patience(text: str) -> float:
    """How long a reading must hold before it counts."""
    if not text:
        return GONE_SECONDS
    return SETTLE_SECONDS if text.rstrip("\"'”’)")[-1:] in tuple(".!?…") else UNFINISHED_SECONDS


class Tracker:
    """Decides from successive readings which subtitle is on screen."""

    def __init__(self):
        self.current = ""  # the subtitle that was reported last
        self._candidate = ""
        self._since = 0.0

    @property
    def unsure(self) -> bool:
        """Something was read that is not reported yet, so look again soon."""
        return not same_text(self.current, self._candidate)

    def feed(self, text: str, now: float, still: bool = False, since: float | None = None) -> str | None:
        """Returns the new subtitle, "" when it disappeared, or None when nothing is certain yet.

        still: the picture has not changed since `since`, when it was taken. Then one reading is
        enough, and the time it took to read counts as waiting.
        """
        if same_text(self.current, text):
            self._candidate = self.current
            return None
        if not same_text(self._candidate, text):
            typing = continues(self._candidate, text)
            self._candidate = text
            self._since = since if still and not typing and since is not None else now
        if now - self._since < patience(text):
            return None
        self.current = self._candidate = text
        return text

    def accept(self, text: str) -> None:
        self.current = self._candidate = text
