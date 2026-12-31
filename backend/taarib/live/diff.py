"""Decides whether anything new is on screen, first by picture and then by text."""

import re
from difflib import SequenceMatcher

import cv2
import numpy as np

_WIDTH = 480
_TILE = 16
_TILE_CHANGE = 6.0  # mean brightness change, of 255, that counts as new content

SETTLE_SECONDS = 0.35
GONE_SECONDS = 0.5


def fingerprint(image: np.ndarray) -> np.ndarray:
    height, width = image.shape[:2]
    scale = min(1.0, _WIDTH / width)
    size = (max(1, round(width * scale)), max(1, round(height * scale)))
    small = cv2.resize(image, size, interpolation=cv2.INTER_AREA)
    return cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)


def picture_changed(old: np.ndarray | None, new: np.ndarray) -> bool:
    """Compares small tiles, so one new word counts but film grain and compression noise do not."""
    if old is None or old.shape != new.shape:
        return True
    delta = cv2.absdiff(old, new).astype(np.float32)
    height, width = delta.shape
    tiles = (max(1, -(-width // _TILE)), max(1, -(-height // _TILE)))
    return float(cv2.resize(delta, tiles, interpolation=cv2.INTER_AREA).max()) > _TILE_CHANGE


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


class Tracker:
    """Reports each subtitle once, after it has stopped changing (many games type text out)."""

    def __init__(self):
        self.current = ""
        self._candidate = ""
        self._since = 0.0

    def feed(self, text: str, now: float) -> str | None:
        """Returns the new subtitle, "" when it disappeared, or None when nothing changed."""
        if same_text(self.current, text):
            self._candidate = self.current
            return None
        if not same_text(self._candidate, text):
            self._candidate, self._since = text, now
            return None
        if now - self._since < (SETTLE_SECONDS if text else GONE_SECONDS):
            return None
        self.current = self._candidate = text
        return text

    def accept(self, text: str) -> None:
        self.current = self._candidate = text
